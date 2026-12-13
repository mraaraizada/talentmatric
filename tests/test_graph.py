import importlib.util
import json
import sqlite3
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from backend.models import BatchJudgments, Clarification, HiringRequest, Narrative, Preferences, QueryResult, ResumeRequest, SearchBroaden, SearchPlan
from backend.runner import ResearchRunner, Settings
from backend.storage import model_retry_for
from tests.test_analytics import AS_OF, fixture_row
from tests.support import temporary_workspace


def has_graph():
    try:
        return bool(importlib.util.find_spec('langgraph.checkpoint.sqlite') and importlib.util.find_spec('langchain_core'))
    except ModuleNotFoundError:
        return False


class FixtureModel:
    def __init__(self):
        self.assessed = []
        self.max_batch = 0
        self.structured_methods = []
        self.tool_choice = None

    def with_structured_output(self, schema, **options):
        self.structured_methods.append(options['method'])
        return SimpleNamespace(invoke=lambda messages: self.reply(schema, json.loads(messages[-1].content)))

    def reply(self, schema, data):
        if schema is Clarification:
            ambiguous = data['request']['role'] == 'Engineer' and not data['clarification']
            return {'questions': ['What type of engineer should the search cover?'] if ambiguous else []}
        if schema is SearchPlan:
            data_analyst = data['request']['role'] == 'Data Analyst'
            return {'titles': ['Data Analyst', 'Analytics Specialist'] if data_analyst else ['Mechanical Engineer'],
                    'locations': [{'country': 'in' if data_analyst else 'us', 'location': data['request']['location']}],
                    'lookback_days': 30, 'target_postings': data['defaults']['default_target']}
        if schema is BatchJudgments:
            self.max_batch = max(self.max_batch, len(data['postings']))
            self.assessed.extend(row['id'] for row in data['postings'])
            return {'items': [{'posting_id': row['id'], 'relevant': True, 'relevance_quote': row['title'],
                               'skills': [{'name': 'SQL', 'kind': 'Technical', 'quote': 'Use SQL'}]} for row in data['postings']]}
        if schema is SearchBroaden:
            return {'titles': data['scope']['titles'], 'lookback_days': min(90, data['scope']['lookback_days'] + 20), 'reason': 'Extended the fixture date window.'}
        if schema is Narrative:
            return {'executive_summary': 'The observed listings show active recruitment.', 'recommendations': ['Review the recurring role titles.']}
        raise AssertionError(schema)

    def bind_tools(self, tools, **options):
        self.tool_choice = options['tool_choice']
        def select(messages):
            item = json.loads(messages[-1].content)['available'][0]
            return SimpleNamespace(tool_calls=[{'name': tools[0].name, 'args': {'query_index': float(item['index'])}}])
        return SimpleNamespace(invoke=select)


class FixtureJobs:
    def __init__(self, count):
        self.count = count
        self.calls = []

    def search(self, title, market, days, page, *, thread_id):
        self.calls.append((title, market.location, days, page))
        rows = [fixture_row(str(index), title=title, location={'display_name': market.location})
                for index in range((page - 1) * 50, min(page * 50, self.count))]
        return QueryResult(title=title, location=market, page=page, raw_count=len(rows), api_total=self.count), rows


class MalformedBatchModel(FixtureModel):
    def reply(self, schema, data):
        if schema is BatchJudgments and len(data['postings']) > 6:
            return {'items': []}
        return super().reply(schema, data)


class DeniedGeminiModel(FixtureModel):
    def reply(self, schema, data):
        error = RuntimeError('synthetic provider access error')
        error.code = 403
        raise error


class QuotaJobs:
    def search(self, title, market, days, page, *, thread_id):
        return QueryResult(title=title, location=market, page=page, error='Fixture quota exhausted', error_code='provider_limit'), []


def initial(identity, role='Data Analyst', location='Bangalore', target=220, approval=True):
    return {'thread_id': identity, 'as_of': AS_OF.isoformat(), 'request': {'role': role, 'location': location},
            'preferences': {'require_approval': approval, 'default_target': target}}


@unittest.skipUnless(has_graph(), 'Install LangGraph and its SQLite checkpointer to run the graph integration tests')
class GraphTests(unittest.TestCase):
    def setUp(self):
        from langgraph.checkpoint.sqlite import SqliteSaver
        from backend.agent import build_graph

        self.path = temporary_workspace(self) / 'graph.sqlite3'
        self.build_graph, self.saver = build_graph, SqliteSaver

    def open_graph(self, model, jobs):
        connection = sqlite3.connect(self.path, check_same_thread=False)
        return connection, self.build_graph(model, jobs, self.saver(connection))

    def test_clear_run_and_parallel_assessment_of_more_than_200(self):
        from langgraph.types import Command

        model, jobs = FixtureModel(), FixtureJobs(260)
        connection, graph = self.open_graph(model, jobs)
        self.addCleanup(connection.close)
        config = {'configurable': {'thread_id': 'clear'}, 'max_concurrency': 4}
        graph.invoke(initial('clear'), config, interrupt_before=['draft_plan'])
        assessed = graph.get_state(config)
        self.assertEqual(assessed.next, ('draft_plan',))
        self.assertEqual(assessed.values['questions'], [])
        self.assertNotIn('plan', assessed.values)
        graph.invoke(None, config)
        pause, = graph.get_state(config).interrupts
        self.assertEqual(pause.value['kind'], 'plan')
        self.assertFalse(jobs.calls)
        result = graph.invoke(Command(resume={pause.id: {'plan': None}}), config)
        report = result['report']
        self.assertEqual(report['demand']['relevant'], 260)
        self.assertEqual(len(model.assessed), len(set(model.assessed)))
        self.assertLessEqual(model.max_batch, 20)
        self.assertEqual(report['clarification'], [])
        self.assertEqual(report['status'], 'completed')
        self.assertEqual(set(model.structured_methods), {'json_schema'})
        self.assertEqual(model.tool_choice, 'any')

    def test_gemini_access_denial_stops_before_search(self):
        model, jobs = DeniedGeminiModel(), FixtureJobs(0)
        connection, graph = self.open_graph(model, jobs)
        self.addCleanup(connection.close)
        config = {'configurable': {'thread_id': 'provider-denied'}}
        result = graph.invoke(initial('provider-denied'), config)
        self.assertIn('Gemini denied this project access', result['error'])
        self.assertIn('HTTP 403', result['error'])
        self.assertEqual(model.structured_methods, ['json_schema'])
        self.assertEqual(jobs.calls, [])

    def test_failed_plan_retries_on_the_original_thread_and_requires_approval(self):
        class RecoveringModel(FixtureModel):
            assessments = 0
            plans = 0

            def reply(self, schema, data):
                if schema is Clarification:
                    self.assessments += 1
                if schema is SearchPlan:
                    self.plans += 1
                    if self.plans <= 3:
                        error = RuntimeError('synthetic Gemini capacity error')
                        error.code = 503
                        raise error
                return super().reply(schema, data)

        model, jobs = RecoveringModel(), FixtureJobs(18)
        connection, graph = self.open_graph(model, jobs)
        self.addCleanup(connection.close)
        runner = ResearchRunner(Settings(self.path.parent), graph=graph)
        self.addCleanup(runner.close)
        store = runner.store
        identity = store.create('fixture', HiringRequest(role='Data Analyst', location='Bangalore'),
                                Preferences(require_approval=False, default_target=10))
        with store.connection() as db:
            db.execute('UPDATE runs SET created_at = ? WHERE id = ?', (AS_OF.isoformat(), identity))
        with patch('backend.gemini.sleep'), self.assertLogs('backend.gemini', 'WARNING') as logs:
            runner.execute(identity)
        self.assertEqual(len(logs.output), 3)
        failed = store.get(identity)
        self.assertEqual((failed['status'], failed['pending']['node']), ('failed', 'draft_plan'))
        self.assertEqual((model.assessments, model.plans, jobs.calls), (1, 3, []))
        self.assertEqual(store.queue_model_retry(identity, 'fixture'), 'queued')
        self.assertEqual(store.queue_model_retry(identity, 'fixture'), 'unavailable')
        runner.execute(identity)
        waiting = store.get(identity)
        self.assertEqual((waiting['id'], waiting['status'], waiting['pending']['kind']), (identity, 'waiting', 'plan'))
        self.assertEqual((model.assessments, model.plans, jobs.calls), (1, 4, []))
        self.assertNotIn('search', [event['stage'] for event in waiting['events']])
        self.assertIn('resuming', [event['stage'] for event in waiting['events']])
        resume = ResumeRequest.model_validate({'interrupt_id': waiting['pending']['id'], 'response': {'plan': None}})
        self.assertTrue(store.queue_resume(identity, 'fixture', resume))
        runner.execute(identity)
        report = store.get(identity)['report']
        self.assertEqual((report['thread_id'], report['status'], report['demand']['relevant']), (identity, 'completed', 18))
        stages = [event['stage'] for event in store.get(identity)['events']]
        self.assertLess(stages.index('plan'), stages.index('search'))
        self.assertLess(stages.index('assess_coverage'), stages.index('brief'))
        self.assertTrue(jobs.calls)
        self.assertEqual(runner.ledger.snapshot()['local_requests_reserved'], 0)

    def test_resume_analysis_recovers_a_partial_run_without_a_new_search(self):
        class RecoverableQuotaModel(FixtureModel):
            blocked = True

            def reply(self, schema, data):
                if schema is BatchJudgments and self.blocked:
                    first_id = min(int(row['id'].rsplit(':', 1)[-1]) for row in data['postings'])
                    if first_id >= 20:
                        error = RuntimeError('synthetic provider rate limit')
                        error.code = 429
                        error.headers = {'Retry-After': '1'}
                        raise error
                return super().reply(schema, data)

        model, jobs = RecoverableQuotaModel(), FixtureJobs(60)
        connection, graph = self.open_graph(model, jobs)
        self.addCleanup(connection.close)
        runner = ResearchRunner(Settings(self.path.parent), graph=graph)
        self.addCleanup(runner.close)
        store = runner.store
        identity = store.create('fixture', HiringRequest(role='Data Analyst', location='Bangalore'),
                                Preferences(require_approval=False, default_target=60))
        with store.connection() as db:
            db.execute('UPDATE runs SET created_at = ? WHERE id = ?', (AS_OF.isoformat(), identity))
        with patch('backend.gemini.sleep'):
            runner.execute(identity)
        partial = store.get(identity)
        self.assertEqual((partial['status'], partial['report']['demand']['assessed']), ('partial', 20))
        self.assertEqual(model_retry_for(partial), {'kind': 'model_retry', 'node': 'reassess', 'count': 0, 'available_at': None})
        searches = len(jobs.calls)

        model.blocked = False
        self.assertEqual(store.queue_model_retry(identity, 'fixture'), 'queued')
        with patch('backend.gemini.sleep'):
            runner.execute(identity)
        recovered = store.get(identity)
        self.assertEqual((recovered['status'], recovered['report']['demand']['assessed']), ('completed', 60))
        self.assertEqual(recovered['report']['demand']['relevant'], 60)
        self.assertIsNone(model_retry_for(recovered))
        self.assertEqual(len(jobs.calls), searches)

    def test_broadening_uses_an_unsearched_title_before_repeating_a_widened_query(self):
        class BroaderFixtureModel(FixtureModel):
            def reply(self, schema, data):
                if schema is SearchBroaden:
                    return {'titles': [*data['scope']['titles'], 'Reporting Analyst'],
                            'lookback_days': 60, 'reason': 'Added a new role title for the fixture.'}
                return super().reply(schema, data)

        jobs = FixtureJobs(0)
        connection, graph = self.open_graph(BroaderFixtureModel(), jobs)
        self.addCleanup(connection.close)
        config = {'configurable': {'thread_id': 'broaden-fresh'}}
        report = graph.invoke(initial('broaden-fresh', target=10, approval=False), config)['report']
        initial_attempt, broadened, *_ = report['search_attempts']
        self.assertEqual(initial_attempt['queries'][0]['title'], 'Data Analyst')
        self.assertEqual(broadened['queries'][0]['title'], 'Reporting Analyst')

    def test_exhausted_local_cap_stops_before_an_extra_tool_or_http_attempt(self):
        jobs = FixtureJobs(18)
        jobs.ledger = SimpleNamespace(snapshot=lambda _: {
            'local_requests_reserved': len(jobs.calls), 'run_requests_reserved': len(jobs.calls), 'run_limit': 1,
            'local_limit': 10, 'local_remaining': 10 - len(jobs.calls), 'interview_reserve': 0,
        })
        connection, graph = self.open_graph(FixtureModel(), jobs)
        self.addCleanup(connection.close)
        config = {'configurable': {'thread_id': 'local-cap'}}
        report = graph.invoke(initial('local-cap', target=80, approval=False), config)['report']
        self.assertEqual((len(jobs.calls), len(report['search_attempts']), report['status']), (1, 1, 'partial'))
        self.assertIn('The run reached the local Adzuna request limit of 1.', report['limitations'])
        self.assertTrue(all(query['error'] is None for query in report['search_attempts'][0]['queries']))

    def test_ambiguity_survives_reopen_and_can_edit_plan(self):
        from langgraph.types import Command

        model, jobs = FixtureModel(), FixtureJobs(18)
        connection, graph = self.open_graph(model, jobs)
        config = {'configurable': {'thread_id': 'ambiguous'}}
        graph.invoke(initial('ambiguous', 'Engineer', 'Texas', 10), config)
        pending, = graph.get_state(config).interrupts
        self.assertEqual(pending.value['kind'], 'clarification')
        connection.close()
        connection, graph = self.open_graph(model, jobs)
        self.addCleanup(connection.close)
        self.assertEqual(graph.get_state(config).interrupts[0].id, pending.id)
        graph.invoke(Command(resume={pending.id: {'answers': ['Mechanical engineering']}}), config)
        plan, = graph.get_state(config).interrupts
        edited = plan.value['plan'] | {'titles': ['Mechanical Design Engineer']}
        result = graph.invoke(Command(resume={plan.id: {'plan': edited}}), config)
        report = result['report']
        self.assertEqual(report['thread_id'], 'ambiguous')
        self.assertEqual(report['clarification'][0]['answer'], 'Mechanical engineering')
        self.assertEqual(jobs.calls[0][0], 'Mechanical Design Engineer')

    def test_empty_scope_stops_after_two_broadenings(self):
        connection, graph = self.open_graph(FixtureModel(), FixtureJobs(0))
        self.addCleanup(connection.close)
        config = {'configurable': {'thread_id': 'empty'}}
        result = graph.invoke(initial('empty', target=10, approval=False), config)
        report = result['report']
        self.assertEqual(report['status'], 'partial')
        self.assertEqual(len(report['search_attempts']), 3)
        self.assertEqual(report['evidence'], [])

    def test_malformed_batch_is_split_and_recovers_verified_postings(self):
        connection, graph = self.open_graph(MalformedBatchModel(), FixtureJobs(12))
        self.addCleanup(connection.close)
        config = {'configurable': {'thread_id': 'split'}}
        report = graph.invoke(initial('split', target=10, approval=False), config)['report']
        self.assertEqual((report['demand']['assessed'], report['demand']['relevant']), (12, 12))

    def test_provider_quota_returns_partial_without_broadening(self):
        connection, graph = self.open_graph(FixtureModel(), QuotaJobs())
        self.addCleanup(connection.close)
        config = {'configurable': {'thread_id': 'quota'}}
        report = graph.invoke(initial('quota', target=10, approval=False), config)['report']
        self.assertEqual(report['status'], 'partial')
        self.assertEqual(len(report['search_attempts']), 1)
        self.assertEqual(report['search_attempts'][0]['queries'][0]['error_code'], 'provider_limit')

    def test_rate_limited_batches_are_recovered_by_reassessment_without_extra_searches(self):
        class PartiallyLimitedModel(FixtureModel):
            def __init__(self):
                super().__init__()
                self.retried = set()

            def reply(self, schema, data):
                if schema is BatchJudgments:
                    ids = frozenset(row['id'] for row in data['postings'])
                    first_id = min(int(row['id'].rsplit(':', 1)[-1]) for row in data['postings'])
                    if first_id >= 20 and ids not in self.retried:
                        self.retried.add(ids)
                        error = RuntimeError('synthetic Groq rate limit')
                        error.code = 429
                        error.headers = {'Retry-After': '1'}
                        raise error
                return super().reply(schema, data)

        model, jobs = PartiallyLimitedModel(), FixtureJobs(60)
        connection, graph = self.open_graph(model, jobs)
        self.addCleanup(connection.close)
        config = {'configurable': {'thread_id': 'rate-limited-reassess'}}
        report = graph.invoke(initial('rate-limited-reassess', target=60, approval=False), config)['report']
        self.assertGreater(len(model.retried), 0)
        # The first pass only assessed the unthrottled batch (8 of 60); bounded reassessment
        # recovers the large majority of the rest without any extra Adzuna searches.
        self.assertGreater(report['demand']['assessed'], 40)
        self.assertEqual(report['demand']['assessed'], report['demand']['relevant'])
        self.assertEqual(len(report['search_attempts']), 1)

    def test_147_postings_with_intermittent_batch_failures_all_recovered(self):
        # Reproduces the reported production scenario: 147 valid postings, several batches
        # hitting a transient 429 on their first attempt. With in-call retries (attempts=3)
        # plus bounded reassessment as a backstop, every posting must end up assessed.
        class IntermittentModel(FixtureModel):
            def __init__(self):
                super().__init__()
                self.first_attempt = set()

            def reply(self, schema, data):
                if schema is BatchJudgments:
                    ids = frozenset(row['id'] for row in data['postings'])
                    first_id = min(int(row['id'].rsplit(':', 1)[-1]) for row in data['postings'])
                    if first_id % 40 < 20 and ids not in self.first_attempt:
                        self.first_attempt.add(ids)
                        error = RuntimeError('synthetic provider rate limit')
                        error.code = 429
                        error.headers = {'Retry-After': '1'}
                        raise error
                return super().reply(schema, data)

        model, jobs = IntermittentModel(), FixtureJobs(147)
        connection, graph = self.open_graph(model, jobs)
        self.addCleanup(connection.close)
        config = {'configurable': {'thread_id': 'scale-147'}}
        report = graph.invoke(initial('scale-147', target=147, approval=False), config)['report']
        self.assertGreater(len(model.first_attempt), 0)
        self.assertEqual(report['demand']['assessed'], 147)
        self.assertEqual(report['demand']['relevant'], 147)
        self.assertEqual(report['status'], 'completed')
        self.assertEqual(len(set(model.assessed)), 147)

    def test_single_posting_is_assessed(self):
        connection, graph = self.open_graph(FixtureModel(), FixtureJobs(1))
        self.addCleanup(connection.close)
        config = {'configurable': {'thread_id': 'single-posting'}}
        report = graph.invoke(initial('single-posting', target=10, approval=False), config)['report']
        self.assertEqual((report['demand']['assessed'], report['demand']['relevant']), (1, 1))

    def test_boundary_of_201_postings_all_assessed(self):
        connection, graph = self.open_graph(FixtureModel(), FixtureJobs(201))
        self.addCleanup(connection.close)
        config = {'configurable': {'thread_id': 'boundary-201'}}
        report = graph.invoke(initial('boundary-201', target=201, approval=False), config)['report']
        self.assertEqual((report['demand']['assessed'], report['demand']['relevant']), (201, 201))

    def test_permanent_quota_exhaustion_preserves_partial_batch_results(self):
        class HardQuotaModel(FixtureModel):
            def reply(self, schema, data):
                if schema is BatchJudgments:
                    first_id = min(int(row['id'].rsplit(':', 1)[-1]) for row in data['postings'])
                    if first_id >= 20:
                        error = RuntimeError('synthetic permanent quota exhaustion')
                        error.code = 429
                        error.headers = {}
                        error.response_json = {'error': {'details': [{'violations': [{'quotaId': 'PerDayPerProject', 'quotaValue': '0'}]}]}}
                        raise error
                return super().reply(schema, data)

        model, jobs = HardQuotaModel(), FixtureJobs(60)
        connection, graph = self.open_graph(model, jobs)
        self.addCleanup(connection.close)
        config = {'configurable': {'thread_id': 'hard-quota'}}
        report = graph.invoke(initial('hard-quota', target=60, approval=False), config)['report']
        self.assertEqual(report['demand']['assessed'], 20)
        self.assertEqual(report['status'], 'partial')
        self.assertTrue(any('could not be assessed' in item for item in report['limitations']))
