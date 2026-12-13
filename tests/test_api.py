import http.client
import json
import threading
import unittest
from datetime import datetime, timedelta, timezone
from http.server import ThreadingHTTPServer
from types import SimpleNamespace

from backend.models import HiringRequest, Preferences
from backend.server import handler_for
from backend.storage import RunStore
from backend.usage import RequestLedger, RequestLimits
from tests.support import temporary_workspace
from tests.test_analytics import fixture_report


class ApiTests(unittest.TestCase):
    def setUp(self):
        path = temporary_workspace(self)
        ledger = RequestLedger(path / 'ledger.sqlite3', 'test-account', RequestLimits(total=2, reserve=1))
        self.runner = SimpleNamespace(store=RunStore(path / 'api.sqlite3'), settings=SimpleNamespace(origin=''), ledger=ledger,
                                      enqueue=lambda identity: None, blockers=lambda: [])
        self.addCleanup(self.runner.store.close)
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), handler_for(self.runner, path))
        worker = threading.Thread(target=self.server.serve_forever, daemon=True)
        worker.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.cookie = ''

    def request(self, method, path, body=None, *, raw=False, **headers):
        connection = http.client.HTTPConnection('127.0.0.1', self.server.server_port, timeout=3)
        options = {} if not self.cookie else {'Cookie': self.cookie}
        options.update(headers)
        if body is not None:
            options['Content-Type'] = 'application/json'
            body = json.dumps(body)
        try:
            connection.request(method, path, body=body, headers=options)
            response = connection.getresponse()
            cookie = response.getheader('Set-Cookie')
            if cookie:
                self.cookie = cookie.split(';')[0]
            data = response.read()
            return response.status, data.decode() if raw else json.loads(data)
        finally:
            connection.close()

    def create(self):
        self.assertEqual(self.request('GET', '/api/session')[0], 200)
        status, run = self.request('POST', '/api/runs', {'role': 'Data Analyst', 'location': 'Bangalore'})
        self.assertEqual(status, 202)
        return run['id']

    def test_session_and_history_are_isolated(self):
        identity = self.create()
        self.assertEqual(self.request('GET', '/api/runs')[1][0]['id'], identity)
        self.cookie = ''
        self.assertEqual(self.request('GET', f'/api/runs/{identity}')[0], 401)
        self.assertEqual(self.request('GET', '/api/session')[1]['history'], [])
        self.assertEqual(self.request('GET', f'/api/runs/{identity}')[0], 404)

    def test_duplicate_start_reopens_active_run(self):
        identity = self.create()
        duplicate = self.create()
        self.assertEqual(identity, duplicate)
        self.assertEqual(len(self.request('GET', '/api/runs')[1]), 1)

    def test_resume_rejects_missing_answers_and_stale_interrupt(self):
        identity = self.create()
        self.runner.store.finish(identity, 'waiting', pending={'id': 'checkpoint-1', 'kind': 'clarification', 'questions': ['Type?', 'Level?']})
        url = f'/api/runs/{identity}/resume'
        self.assertEqual(self.request('POST', url, {'interrupt_id': 'checkpoint-1', 'response': {'answers': ['Mechanical']}})[0], 422)
        self.assertEqual(self.request('POST', url, {'interrupt_id': 'old', 'response': {'answers': ['Mechanical', 'Senior']}})[0], 409)
        payload = {'interrupt_id': 'checkpoint-1', 'response': {'answers': ['Mechanical', 'Senior']}}
        self.assertEqual(self.request('POST', url, payload)[0], 202)
        self.assertEqual(self.runner.store.get(identity)['resume'], payload)
        self.assertEqual(self.request('POST', url, payload)[0], 409)

    def test_model_retry_respects_cooldown_and_reuses_the_existing_run(self):
        identity = self.create()
        url = f'/api/runs/{identity}'
        until = (datetime.now(timezone.utc) + timedelta(seconds=120)).isoformat()
        pending = {'kind': 'model_retry', 'node': 'draft_plan', 'count': 0, 'available_at': until}
        self.runner.store.finish(identity, 'failed', pending=pending, error='Gemini fixture rate limit.')
        self.assertEqual(self.request('GET', url)[1]['retry']['available_at'], until)
        status, payload = self.request('POST', url + '/retry')
        self.assertEqual((status, payload['error']['code']), (429, 'retry_cooldown'))
        error = 'Search planning failed. Google Gemini is temporarily unavailable. Try again shortly.'
        self.runner.store.finish(identity, 'failed', error=error)
        self.assertEqual(self.request('GET', url)[1]['retry']['node'], 'draft_plan')
        status, run = self.request('POST', url + '/retry')
        self.assertEqual((status, run['id'], run['status']), (202, identity, 'queued'))
        self.assertEqual(self.request('POST', url + '/retry')[0], 409)
        self.assertEqual(self.runner.ledger.snapshot()['local_requests_reserved'], 0)

    def test_preferences_are_persisted_for_future_runs(self):
        self.request('GET', '/api/session')
        updated = {'require_approval': False, 'default_target': 250, 'default_lookback': 45}
        self.assertEqual(self.request('PUT', '/api/preferences', updated)[1], updated)
        identity = self.create()
        self.assertEqual(self.runner.store.get(identity)['preferences'], updated)

    def test_readiness_error_and_origin_protection(self):
        self.runner.blockers = lambda: ['Missing test provider configuration.']
        self.request('GET', '/api/session')
        payload = {'role': 'Data Analyst', 'location': 'Bangalore'}
        self.assertEqual(self.request('POST', '/api/runs', payload, Origin='https://foreign.invalid')[0], 403)
        status, error = self.request('POST', '/api/runs', payload)
        self.assertEqual(status, 503)
        self.assertEqual(error['error']['code'], 'research_unavailable')
        self.assertEqual(self.request('GET', '/api/runs')[1], [])

    def test_session_rechecks_readiness_before_starting_research(self):
        blockers = ['Backend dependencies unavailable for the test.']
        self.runner.blockers = lambda: blockers.copy()
        self.assertEqual(self.request('GET', '/api/session')[1]['blockers'], blockers)
        self.assertFalse(self.request('GET', '/api/health')[1]['research_ready'])
        blockers.clear()
        self.assertEqual(self.request('GET', '/api/session')[1]['blockers'], [])
        self.assertTrue(self.request('GET', '/api/health')[1]['research_ready'])
        self.create()
        self.assertEqual(self.runner.ledger.snapshot()['local_requests_reserved'], 0)

    def test_exhausted_budget_rejects_new_runs_and_keeps_history(self):
        identity = self.create()
        self.runner.ledger.claim(identity, 'fixture-query')
        status, payload = self.request('POST', '/api/runs', {'role': 'Engineer', 'location': 'Texas'})
        self.assertEqual((status, payload['error']['code']), (429, 'budget_exhausted'))
        self.assertEqual(self.request('GET', '/api/session')[1]['api_usage']['local_remaining'], 0)
        self.assertEqual(self.request('GET', f'/api/runs/{identity}')[0], 200)

    def test_recover_pending_run_and_single_claim(self):
        identity = self.runner.store.create('fixture-owner', HiringRequest(role='Data Analyst', location='Bangalore'), Preferences())
        self.assertIsNotNone(self.runner.store.claim(identity))
        self.assertIsNone(self.runner.store.claim(identity))
        self.assertEqual(self.runner.store.interrupted_runs(), [identity])
        self.assertIsNotNone(self.runner.store.claim(identity))

    def test_partial_run_with_unassessed_postings_offers_resume_analysis(self):
        identity = self.create()
        self.runner.store.progress(identity, 'analyse_batch', attempts=1, retrieved=120, assessed=40)
        report = fixture_report(identity)
        self.runner.store.finish(identity, 'partial', report=report.model_dump(mode='json'))
        retry = self.request('GET', f'/api/runs/{identity}')[1]['retry']
        self.assertEqual(retry, {'kind': 'model_retry', 'node': 'reassess', 'count': 0, 'available_at': None})
        status, run = self.request('POST', f'/api/runs/{identity}/retry')
        self.assertEqual((status, run['id'], run['status']), (202, identity, 'queued'))
        self.assertEqual(self.runner.store.get(identity)['resume'], {'retry_node': 'reassess', 'retry_count': 1})
        # A fully assessed run no longer offers a resume action.
        self.runner.store.progress(identity, 'brief', attempts=1, retrieved=120, assessed=120)
        self.runner.store.finish(identity, 'completed', report=report.model_dump(mode='json'))
        self.assertIsNone(self.request('GET', f'/api/runs/{identity}')[1]['retry'])

    def test_both_exports_use_the_same_validated_report(self):
        identity = self.create()
        route = f'/api/runs/{identity}/report'
        self.assertEqual(self.request('GET', route + '.json')[0], 409)
        report = fixture_report(identity)
        self.runner.store.finish(identity, 'partial', report=report.model_dump(mode='json'))
        self.assertEqual(self.request('GET', route + '.json'), (200, report.model_dump(mode='json')))
        status, output = self.request('GET', route + '.md', raw=True)
        self.assertEqual(status, 200)
        self.assertIn('Verified relevant postings: **1**', output)
        self.assertIn('API-reported total 42', output)
        self.assertIn(report.evidence[0].url, output)
