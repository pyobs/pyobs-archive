"""pyobs-auth USER_RESOLVER for archive.

Keycloak's `sub` claim is the join key (see pyobs-core's shared-auth design doc), stored on
Profile.keycloak_sub. On first Keycloak login for an existing observation-portal-era account
(matched by email, falling back to username), the two get linked rather than minting a second,
disconnected User. Staff, superusers and accounts without a password are only matched by email: a
login that merely has their username is refused. Newly-minted accounts are active by default:
authorization is now the PYOBS_AUTH['REQUIRED_GROUPS'] claims gate (Keycloak group membership), not
local activation - see pyobs-core's specs/design/shared-authz-keycloak.md. is_staff/is_superuser follow the Keycloak
client role `django-admin` (see pyobs_auth.roles): it opens /admin/ and, through
pyobs_archive.api.permissions, all frames. Local accounts without a Keycloak login keep their flags.
"""

from __future__ import annotations

import logging
from typing import Any

from django.contrib.auth.models import User
from pyobs_auth.roles import sync_django_admin

from pyobs_archive.authentication.models import Profile

_logger = logging.getLogger(__name__)


def _is_protected(user: User) -> bool:
    """Whether `user` must not be linked just because a Keycloak username matches.

    True for staff, superusers and accounts without a password, e.g. those of other services, which
    only use an API token. Whoever gets that username in Keycloak would take over the account, and
    the role sync would strip its rights.
    """
    return user.is_staff or user.is_superuser or not user.password or not user.has_usable_password()


def resolve_user(claims: dict[str, Any]) -> User | None:
    user = _find_or_create_user(claims)
    if user is not None:
        sync_django_admin(user, claims)
    return user


def _find_or_create_user(claims: dict[str, Any]) -> User | None:
    sub = claims["sub"]

    try:
        return Profile.objects.get(keycloak_sub=sub).user
    except Profile.DoesNotExist:
        pass

    email = claims.get("email")
    username = claims.get("preferred_username") or sub

    user = User.objects.filter(email=email).first() if email else None
    if user is None:
        # Falls back to username since email matching alone misses accounts that predate
        # requiring an email address (e.g. an old observation-portal-era User with no email set)
        # - without this, User.objects.create() below hits a UNIQUE constraint on username
        # instead of linking the existing account.
        user = User.objects.filter(username=username).first()
        if user is not None and _is_protected(user):
            _logger.warning(
                "Keycloak login refused: the username %r belongs to a local account that is staff, superuser or "
                "has no password. To link it, set its email address to the one in Keycloak.",
                username,
            )
            return None
    if user is None:
        user = User.objects.create(
            username=username, email=email or "", is_active=True
        )

    Profile.objects.update_or_create(user=user, defaults={"keycloak_sub": sub})
    return user
