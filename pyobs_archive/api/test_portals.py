"""One portal per site: the same project code at two sites means two projects."""

import io
import os
from unittest import mock

from django.contrib.auth.models import User
from django.core.exceptions import ImproperlyConfigured
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings

import pyobs_archive.settings as archive_settings
from pyobs_archive.api import models
from pyobs_archive.api.models import Frame, Project
from pyobs_archive.api.permissions import can_access_frame, filter_accessible_frames, frame_access_q
from pyobs_archive.api.portal import PortalUnavailable

NORTH, SOUTH = 'https://north.example.org', 'https://south.example.org'
PORTALS = {'north': {'url': NORTH, 'token': 'n'}, 'south': {'url': SOUTH, 'token': 's'}}


def make_frame(basename, site, project, **kwargs):
    return Frame.objects.create(
        basename=basename, path='p', SITEID=site, TELID='t', INSTRUME='i', IMAGETYP='object',
        DATE_OBS='2026-12-20T22:00:00Z', night='2026-12-20', EXPTIME=1, XBINNING=1, YBINNING=1,
        width=1, height=1, PROJECT=project, **kwargs,
    )


def clients(**answers):
    """Stands in for PortalClient: url -> projects, tasks or an exception."""
    by_url = {NORTH: answers.get('north'), SOUTH: answers.get('south')}

    def make(url, token, timeout=5):
        answer = by_url[url]
        failing = {'side_effect': answer} if isinstance(answer, Exception) else {'return_value': answer}
        return mock.Mock(get_projects=mock.Mock(**failing), get_tasks=mock.Mock(**failing))

    return mock.Mock(side_effect=make)


def project(code, users=(), public=False):
    return {'code': code, 'name': code, 'public': public, 'users': list(users)}


class AccessPerSiteTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('alice')
        Project.objects.create(site='north', code='pceb').users.add(self.user)
        Project.objects.create(site='south', code='pceb')
        Project.objects.create(site='south', code='calibs', public=True)
        self.frames = [
            make_frame(f'{site}-{code}', site, code)
            for site in ('north', 'south', 'other') for code in ('pceb', 'calibs', None)
        ]

    def test_all_three_checks_agree(self):
        expected = {'north-pceb', 'south-calibs'}
        self.assertEqual({f.basename for f in self.frames if can_access_frame(self.user, f)}, expected)
        self.assertEqual({f.basename for f in filter_accessible_frames(self.user, self.frames)}, expected)
        self.assertEqual(set(Frame.objects.filter(frame_access_q(self.user)).values_list('basename', flat=True)), expected)

    def test_nothing_without_any_project(self):
        Project.objects.all().delete()
        self.assertFalse(Frame.objects.filter(frame_access_q(self.user)).exists())

    def test_endpoints(self):
        self.client.force_login(self.user)
        with self.settings(PROJECT_ACCESS_CONTROL=True):
            names = {f['basename'] for f in self.client.get('/frames/').json()['results']}
            other = Frame.objects.get(basename='south-pceb')
            self.assertEqual(self.client.get(f'/frames/{other.pk}/').status_code, 404)
        self.assertEqual(names, {'north-pceb', 'south-calibs'})


@override_settings(PORTALS=PORTALS, PORTAL_URL='', PORTAL_TOKEN='')
class SyncPerSiteTests(TestCase):
    def setUp(self):
        self.alice = User.objects.create_user('alice')
        self.bob = User.objects.create_user('bob')

    def sync(self, **answers):
        out = io.StringIO()
        with mock.patch('pyobs_archive.api.management.commands.sync_projects.PortalClient', clients(**answers)):
            call_command('sync_projects', stdout=out)
        return out.getvalue()

    def projects(self):
        return {(p.site, p.code): set(p.users.values_list('username', flat=True)) for p in Project.objects.all()}

    def test_same_code_at_two_sites(self):
        self.sync(north=[project('pceb', ['alice'])], south=[project('pceb', ['bob']), project('agn')])
        self.assertEqual(
            self.projects(), {('north', 'pceb'): {'alice'}, ('south', 'pceb'): {'bob'}, ('south', 'agn'): set()}
        )

    def test_deletes_only_at_the_site_where_it_is_gone(self):
        self.sync(north=[project('pceb'), project('agn')], south=[project('agn')])
        self.sync(north=[project('pceb')], south=[project('agn')])
        self.assertEqual(set(self.projects()), {('north', 'pceb'), ('south', 'agn')})

    def test_failing_portal_keeps_its_projects_and_the_others_go_on(self):
        self.sync(north=[project('pceb', ['alice'])], south=[project('pceb')])
        for broken in (PortalUnavailable('down'), []):
            with self.assertRaisesRegex(CommandError, 'north'):
                self.sync(north=broken, south=[project('pceb', ['bob'])])
            self.assertEqual(self.projects(), {('north', 'pceb'): {'alice'}, ('south', 'pceb'): {'bob'}})
            self.sync(north=[project('pceb', ['alice'])], south=[project('pceb')])

    def test_projects_for_all_sites_are_removed(self):
        # from when there was a single portal: they would open the frames of every site
        Project.objects.create(code='pceb', public=True)
        self.sync(north=[project('pceb')], south=[project('agn')])
        self.assertEqual(set(self.projects()), {('north', 'pceb'), ('south', 'agn')})


@override_settings(PORTALS=PORTALS, PORTAL_URL='', PORTAL_TOKEN='')
class ResolvePerSiteTests(TestCase):
    def setUp(self):
        models._reset_task_map_cache()
        self.addCleanup(models._reset_task_map_cache)

    def test_asks_the_portal_of_the_site(self):
        answers = clients(north=[{'id': 'T1', 'project': 'pceb'}], south=[{'id': 'T1', 'project': 'agn'}])
        with mock.patch('pyobs_archive.api.models.PortalClient', answers):
            found = {}
            for site in ('north', 'south', 'other', 'north'):
                frame = Frame(SITEID=site, REQNUM='T1')
                frame.resolve_project_from_reqnum()
                found[site] = frame.PROJECT
        self.assertEqual(found, {'north': 'pceb', 'south': 'agn', 'other': None})
        self.assertEqual(answers.call_count, 2)


class PortalsSettingTests(TestCase):
    def read(self, **env):
        with mock.patch.dict(os.environ, env):
            return archive_settings._portals_from_env()

    def test_reads_sites(self):
        env = {
            'PORTALS': 'north, far-south',
            'PORTAL_NORTH_URL': NORTH, 'PORTAL_NORTH_TOKEN': 'n',
            'PORTAL_FAR_SOUTH_URL': SOUTH, 'PORTAL_FAR_SOUTH_TOKEN': 's',
        }
        self.assertEqual(
            self.read(**env), {'north': {'url': NORTH, 'token': 'n'}, 'far-south': {'url': SOUTH, 'token': 's'}}
        )

    def test_missing_token_is_an_error(self):
        with self.assertRaisesRegex(ImproperlyConfigured, 'PORTAL_NORTH_TOKEN'):
            self.read(PORTALS='north', PORTAL_NORTH_URL=NORTH)
