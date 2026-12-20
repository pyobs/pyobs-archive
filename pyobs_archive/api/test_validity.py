import io
import json
import os
import tempfile
import zipfile

from django.contrib.auth.models import User
from django.test import TestCase, override_settings

from .models import Frame, Project
from .tests import _make_frame


class ValidFilterTests(TestCase):
    def setUp(self):
        self.client.force_login(User.objects.create_user('user', password='pw'))
        _make_frame('good', FILTER='g')
        _make_frame('bad', FILTER='r', valid=False, invalid_reason='open wheel')

    def names(self, **params):
        response = self.client.get('/frames/', params)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['count'], len(response.json()['results']))
        return sorted(f['basename'] for f in response.json()['results'])

    def test_list_hides_invalid_by_default(self):
        self.assertEqual(self.names(), ['good'])
        self.assertEqual(self.names(valid='true'), ['good'])
        self.assertEqual(self.names(valid='false'), ['bad'])
        self.assertEqual(self.names(valid='all'), ['bad', 'good'])
        self.assertEqual(self.client.get('/frames/', {'valid': 'yes'}).status_code, 400)

    def test_list_returns_flag_and_reason(self):
        frame = self.client.get('/frames/', {'valid': 'false'}).json()['results'][0]
        self.assertEqual((frame['valid'], frame['invalid_reason']), (False, 'open wheel'))

    def test_aggregate_hides_invalid_by_default(self):
        self.assertEqual(self.client.get('/frames/aggregate/').json()['filters'], ['g'])
        self.assertEqual(self.client.get('/frames/aggregate/', {'valid': 'all'}).json()['filters'], ['g', 'r'])

    def test_by_id_access_is_not_filtered(self):
        bad = Frame.objects.get(basename='bad')
        self.assertEqual(self.client.get('/frames/%d/' % bad.id).status_code, 200)

    def test_zip_by_filter_hides_invalid(self):
        with tempfile.TemporaryDirectory() as root, self.settings(ARCHIVE_ROOT=root):
            os.makedirs(os.path.join(root, 'p'))
            for name in ('good', 'bad'):
                with open(os.path.join(root, 'p', name + '.fits.fz'), 'wb') as f:
                    f.write(b'data')
            response = self.client.get('/frames/zip/')
            with zipfile.ZipFile(io.BytesIO(b''.join(response.streaming_content))) as zf:
                self.assertEqual([os.path.basename(n) for n in zf.namelist()], ['good.fits.fz'])


class ValidityEndpointTests(TestCase):
    def setUp(self):
        self.client.force_login(User.objects.create_user('staff', password='pw', is_staff=True))
        self.frame = _make_frame('a')

    def post(self, **body):
        response = self.client.post('/frames/validity/', json.dumps(body), content_type='application/json')
        self.frame.refresh_from_db()
        return response

    def test_invalidate_and_validate_keeps_reason(self):
        response = self.post(ids=[self.frame.id], valid=False, reason=' open wheel ')
        self.assertEqual(response.json(), {'changed': 1})
        self.assertEqual((self.frame.valid, self.frame.invalid_reason), (False, 'open wheel'))
        self.post(ids=[self.frame.id], valid=True)
        self.assertEqual((self.frame.valid, self.frame.invalid_reason), (True, 'open wheel'))
        self.post(ids=[self.frame.id], valid=True, reason='accepted')
        self.assertEqual(self.frame.invalid_reason, 'accepted')

    def test_bad_requests_change_nothing(self):
        ids = [self.frame.id]
        for body in (dict(ids=ids, valid=False), dict(ids=ids, valid=False, reason=' '),
                     dict(ids=ids, valid=False, reason='x' * 101), dict(ids=ids, valid='false', reason='x'),
                     dict(ids=[], valid=False, reason='x'), dict(ids=['1'], valid=False, reason='x'),
                     dict(ids=ids, valid=False, reason=5)):
            self.assertEqual(self.post(**body).status_code, 400, body)
            self.assertTrue(self.frame.valid)

    def test_unknown_id_changes_nothing(self):
        response = self.post(ids=[self.frame.id, self.frame.id + 100], valid=False, reason='x')
        self.assertEqual(response.status_code, 404)
        self.assertTrue(self.frame.valid)

    def test_needs_staff(self):
        self.client.force_login(User.objects.create_user('user', password='pw'))
        self.assertEqual(self.post(ids=[self.frame.id], valid=False, reason='x').status_code, 403)
        self.assertTrue(self.frame.valid)


class UsedInTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('user', password='pw')
        self.client.force_login(self.user)
        Project.objects.create(code='pub', public=True)
        self.raw = _make_frame('raw', PROJECT='pub')
        _make_frame('master', PROJECT='pub').related.set([self.raw])
        _make_frame('private').related.set([self.raw])

    def used_in(self):
        return [f['basename'] for f in self.client.get('/frames/%d/used_in/' % self.raw.id).json()]

    @override_settings(PROJECT_ACCESS_CONTROL=False)
    def test_lists_products(self):
        self.assertEqual(self.used_in(), ['master', 'private'])

    @override_settings(PROJECT_ACCESS_CONTROL=True)
    def test_respects_project_access(self):
        self.assertEqual(self.used_in(), ['master'])
