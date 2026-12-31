from django.conf import settings
from pyobs_auth import password_login_enabled


def keycloak(request):
    """Whether Keycloak login is configured - see PYOBS_AUTH in settings.py.

    Templates shouldn't show a login button for it unless it's actually set up, nor a password form
    while passwords are refused.
    """
    pyobs_auth = getattr(settings, "PYOBS_AUTH", {})
    return {
        "password_login": password_login_enabled(),
        "keycloak_login_enabled": bool(pyobs_auth.get("SERVER_URL")),
        # IdP hint/label for the one-click IdP login button - see PYOBS_AUTH in settings.py.
        # The template additionally gates on keycloak_login_enabled, so IDP_HINT without
        # SERVER_URL (Keycloak disabled) degrades to no buttons rather than dead links.
        "keycloak_idp_hint": pyobs_auth.get("IDP_HINT", ""),
        "keycloak_idp_label": pyobs_auth.get("IDP_LABEL", ""),
    }
