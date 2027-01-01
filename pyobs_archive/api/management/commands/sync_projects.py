import logging

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from pyobs_archive.api.portal import PortalClient, PortalUnavailable, configured_portals
from pyobs_archive.api.models import Project

log = logging.getLogger(__name__)


class Command(BaseCommand):
    help = (
        'Mirror projects and their members/public flag from pyobs-portal, either one portal per '
        'site (PORTALS) or one for all (PORTAL_URL/PORTAL_TOKEN). Run periodically (cron/systemd '
        'timer, e.g. every 5-10 min) and whenever projects change on a portal - see '
        'specs/plans/2026-08-20-archive-project-access-control.md, section 3.'
    )

    def handle(self, *args, **options):
        portals = configured_portals()
        if not portals:
            raise CommandError(
                'PORTALS or PORTAL_URL and PORTAL_TOKEN must be configured to sync projects.'
            )

        # Projects of a site without a portal (any more) would never be updated again. That includes
        # those for all sites, once there is a portal per site.
        _, gone = Project.objects.exclude(site__in=portals).delete()
        if gone.get(Project._meta.label):
            self._say('Deleted %d project(s) of sites without a portal.' % gone[Project._meta.label])

        # a portal that fails keeps its projects as they are and doesn't hold up the others
        errors = []
        for site, (url, token) in portals.items():
            try:
                self._sync(site, url, token)
            except CommandError as e:
                errors.append('%s: %s' % (site, e) if site else str(e))
        if errors:
            raise CommandError(' '.join(errors))

    def _say(self, text):
        log.info(text)
        self.stdout.write(text)

    def _sync(self, site, url, token):
        client = PortalClient(url, token, timeout=settings.PORTAL_TIMEOUT)
        try:
            projects = client.get_projects()
        except PortalUnavailable as e:
            raise CommandError('Could not sync projects: %s' % e) from e

        mirror = Project.objects.filter(site=site)

        # An empty response almost certainly means something's wrong on the portal side (e.g.
        # a misconfigured service account, or a transient empty page) rather than "all projects
        # were deleted" - treat it as a failure rather than wiping the local mirror. A stale
        # mirror is safer than an empty one, since PROJECT=None frames are superuser-only (D5).
        if not projects and mirror.exists():
            raise CommandError(
                'Portal returned zero projects while the local mirror is non-empty - refusing '
                'to wipe it. Aborting without making any changes.'
            )

        User = get_user_model()

        created, updated, unchanged = 0, 0, 0
        seen_codes = set()
        members_added, members_removed, unknown_usernames = 0, 0, set()

        with transaction.atomic():
            for payload in projects:
                code = payload['code']
                seen_codes.add(code)
                name = payload.get('name', '')
                public = bool(payload.get('public', False))
                usernames = payload.get('users', []) or []

                project, was_created = Project.objects.get_or_create(
                    site=site, code=code, defaults={'name': name, 'public': public}
                )
                if was_created:
                    created += 1
                elif project.name != name or project.public != public:
                    project.name = name
                    project.public = public
                    project.save(update_fields=['name', 'public'])
                    updated += 1
                else:
                    unchanged += 1

                # reconcile members by username - only existing local users can be members;
                # this command doesn't create Django user accounts
                users = list(User.objects.filter(username__in=usernames))
                found_usernames = {u.username for u in users}
                unknown_usernames.update(set(usernames) - found_usernames)

                current_member_ids = set(project.users.values_list('pk', flat=True))
                new_member_ids = {u.pk for u in users}
                members_added += len(new_member_ids - current_member_ids)
                members_removed += len(current_member_ids - new_member_ids)

                project.users.set(users)

            # delete projects that no longer exist on the portal
            _, deleted = mirror.exclude(code__in=seen_codes).delete()

        where = ' of %s' % site if site else ''
        self._say(
            'Synced projects%s: %d created, %d updated, %d unchanged, %d deleted; '
            '%d memberships added, %d removed.'
            % (where, created, updated, unchanged, deleted.get(Project._meta.label, 0), members_added, members_removed)
        )
        if unknown_usernames:
            log.warning(
                'Portal%s reported %d project member(s) with no matching local user: %s',
                where, len(unknown_usernames), ', '.join(sorted(unknown_usernames))
            )
            self.stdout.write(
                self.style.WARNING(
                    'Skipped %d unknown username(s)%s (no matching local user): %s'
                    % (len(unknown_usernames), where, ', '.join(sorted(unknown_usernames)))
                )
            )
