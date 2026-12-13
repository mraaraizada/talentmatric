import unittest
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import patch

from backend.models import Market
from backend.runner import RESEARCH_IMPORTS, Settings, dependency_issues
from backend.sources import Adzuna
from backend.usage import RequestLedger, RequestLimits
from tests.support import temporary_workspace


def fake_response(status, payload=None, headers=None):
    return SimpleNamespace(status_code=status, is_success=200 <= status < 300,
                           headers=headers or {}, json=lambda: payload)


class FixtureHttp:
    def __init__(self, *responses):
        self.responses = iter(responses)
        self.calls = 0

    def get(self, url, **options):
        assert url.startswith('https://api.adzuna.com/')
        assert options['params']['results_per_page'] == 50
        self.calls += 1
        response = next(self.responses)
        if isinstance(response, Exception):
            raise response
        return response


class UsageTests(unittest.TestCase):
    def setUp(self):
        self.db = temporary_workspace(self) / 'requests.sqlite3'
        self.market = Market(country='in', location='Bangalore')

    def ledger(self, limits=None, **options):
        return RequestLedger(self.db, 'synthetic-test-account', limits or RequestLimits(), **options)

    def search(self, ledger, client, thread='run-1', page=1):
        return Adzuna('fixture-id', 'fixture-key', ledger=ledger, client=client, sleep=lambda seconds: None).search(
            'Data Analyst', self.market, 30, page, thread_id=thread)

    def test_reserve_and_usage_persist_across_restarts(self):
        limits = RequestLimits(total=6, elsewhere=1, reserve=3, per_run=1)
        one = self.ledger(limits)
        self.assertIsNotNone(one.claim('one', 'query-1')[0])
        two = self.ledger(limits)
        self.assertEqual(two.claim('one', 'query-2')[1], 'budget_exhausted')
        self.assertIsNotNone(two.claim('two', 'query-2')[0])
        self.assertEqual(two.claim('three', 'query-3')[1], 'budget_exhausted')
        self.assertEqual(two.snapshot('one')['run_requests_reserved'], 1)
        self.assertEqual(two.snapshot()['interview_reserve'], 3)
        self.assertEqual(self.ledger(RequestLimits(6, 1, 3, 1, interview=True)).snapshot()['local_remaining'], 3)

    def test_simultaneous_reservations_obey_global_budget(self):
        ledger = self.ledger(RequestLimits(total=2, reserve=0))
        with ThreadPoolExecutor(max_workers=5) as pool:
            attempts = list(pool.map(lambda index: ledger.claim(f'run-{index}', f'query-{index}'), range(8)))
        self.assertEqual(sum(claim[0] is not None for claim in attempts), 2)
        self.assertEqual(ledger.snapshot()['local_remaining'], 0)

    def test_duplicate_requests_and_inflight_queries_are_blocked(self):
        ledger = self.ledger()
        self.assertIsNotNone(ledger.claim('run-1', 'query')[0])
        self.assertEqual(ledger.claim('run-1', 'query')[1], 'duplicate_query')
        self.assertEqual(ledger.claim('run-2', 'query')[1], 'query_in_progress')
        self.assertEqual(ledger.snapshot()['local_requests_reserved'], 1)

    def test_reuses_opt_in_cached_data_with_timestamp(self):
        source = self.ledger(cache_seconds=30)
        client = FixtureHttp(fake_response(200, {'count': 40, 'results': [{'id': 'fixture-record'}]}))
        first, rows = self.search(source, client)
        second, reused = self.search(self.ledger(cache_seconds=30), client, thread='run-2')
        self.assertEqual(rows, reused)
        self.assertEqual((first.api_total, first.raw_count, first.http_attempts, second.http_attempts), (40, 1, 1, 0))
        self.assertTrue(second.cached)
        self.assertIsNotNone(second.fetched_at)
        self.assertEqual(client.calls, 1)
        self.ledger(cache_seconds=0)
        with self.ledger(cache_seconds=30).connection() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM adzuna_cache').fetchone()[0], 0)

    def test_expired_cache_forces_a_new_budgeted_request(self):
        with patch('backend.usage.time.time', return_value=100):
            ledger = self.ledger(cache_seconds=10)
            client = FixtureHttp(fake_response(200, {'results': [], 'count': 0}), fake_response(200, {'results': [], 'count': 0}))
            self.search(ledger, client)
        with patch('backend.usage.time.time', return_value=111):
            result, _ = self.search(ledger, client, thread='run-2')
        self.assertFalse(result.cached)
        self.assertEqual(client.calls, 2)

    def test_transient_retries_use_two_reservations_and_stop_at_cap(self):
        ledger = self.ledger(RequestLimits(total=5, reserve=0, per_run=2))
        client = FixtureHttp(fake_response(503), fake_response(200, {'results': [], 'count': 0}))
        result, rows = self.search(ledger, client)
        self.assertEqual((result.http_attempts, result.api_total, rows), (2, 0, []))
        self.assertIsNone(result.error)
        unavailable, _ = self.search(ledger, client, page=2)
        self.assertEqual(unavailable.error_code, 'budget_exhausted')
        self.assertEqual(client.calls, 2)

    def test_local_cap_after_a_transient_failure_preserves_the_provider_error(self):
        ledger = self.ledger(RequestLimits(total=5, reserve=0, per_run=1))
        client = FixtureHttp(fake_response(503))
        result, _ = self.search(ledger, client)
        self.assertEqual((client.calls, result.http_attempts, result.error_code), (1, 1, 'transient'))
        self.assertIn('HTTP 503', result.error)
        self.assertIn('local request budget blocked the retry', result.error)

    def test_provider_limits_and_connection_failures_are_not_retried(self):
        client = FixtureHttp(fake_response(429), ConnectionRefusedError('synthetic'))
        ledger = self.ledger()
        limited, _ = self.search(ledger, client)
        failed, _ = self.search(ledger, client, page=2)
        self.assertEqual((limited.error_code, failed.error_code), ('provider_limit', 'connection'))
        self.assertEqual(client.calls, 2)

    def test_gemini_configuration_prefers_new_names_and_keeps_credentials_private(self):
        with patch('backend.runner.environment', return_value={'GEMINI_API_KEY': 'fixture-gemini'}):
            gemini = Settings.load()
            self.assertEqual((gemini.llm_provider, gemini.model), ('gemini', 'gemini-3.5-flash-lite'))
            self.assertNotIn('fixture-gemini', repr(gemini))
        values = {'GOOGLE_API_KEY': 'fixture-google', 'GEMINI_API_KEY': 'legacy', 'OPENAI_API_KEY': 'unused',
                  'LLM_PROVIDER': 'gemini', 'LLM_MODEL': 'gemini-3.5-flash-lite', 'TALENTMETRIC_MODEL': 'legacy-model',
                  'LLM_MAX_CONCURRENCY': '1'}
        with patch('backend.runner.environment', return_value=values):
            gemini = Settings.load()
            self.assertEqual((gemini.api_key, gemini.model, gemini.llm_max_concurrency), ('fixture-google', 'gemini-3.5-flash-lite', 1))

    def test_dependency_check_verifies_both_sqlite_classes(self):
        modules = {name: SimpleNamespace(**dict.fromkeys(symbols, object())) for name, symbols in RESEARCH_IMPORTS}
        with patch('backend.runner.import_module', side_effect=modules.__getitem__):
            self.assertEqual(dependency_issues(), [])
            del modules['langgraph.store.sqlite'].SqliteStore
            self.assertEqual(dependency_issues(), ['langgraph.store.sqlite.SqliteStore unavailable in the installed version'])
