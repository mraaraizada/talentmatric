import json
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import httpx

from backend.gemini import GeminiCalls, ModelFailure, build_gemini_model, model_failure
from backend.models import SearchPlan
from backend.runner import Settings


def provider_error(code, message='synthetic provider error'):
    error = RuntimeError(message)
    error.code = code
    return error


def http_error(code, status, details=(), headers=None):
    request = httpx.Request('POST', 'https://fixture.invalid/gemini')
    response = httpx.Response(code, request=request, headers=headers,
                              json={'error': {'code': code, 'status': status, 'message': 'fixture-secret', 'details': list(details)}})
    return httpx.HTTPStatusError('fixture-secret', request=request, response=response)


class GeminiTests(unittest.TestCase):
    def test_provider_errors_are_actionable_without_leaking_details(self):
        examples = (
            (provider_error(400, 'API_KEY_INVALID fixture-secret'), 'credentials', False),
            (provider_error(403), 'permission', False),
            (provider_error(404), 'unsupported_model', False),
            (provider_error(429), 'quota', False),
            (provider_error(502), 'transient', True),
            (provider_error(503), 'overload', True),
            (provider_error(504), 'timeout', True),
            (provider_error(400, 'response_json_schema fixture-secret'), 'rejected_request', False),
            (ConnectionRefusedError('fixture-secret'), 'connection', False),
        )
        for error, kind, retryable in examples:
            with self.subTest(kind=kind):
                wrapped = RuntimeError('native LangChain wrapper')
                wrapped.__cause__ = error
                failure = model_failure(wrapped)
                self.assertEqual((failure.kind, failure.retryable), (kind, retryable))
                self.assertNotIn('fixture-secret', str(failure))

    def test_quota_failure_stops_subsequent_batches_from_calling_google(self):
        calls = GeminiCalls(1)
        invoke = Mock(side_effect=provider_error(429))
        for _ in range(2):
            with self.assertRaisesRegex(ModelFailure, 'quota or rate limit'):
                calls.invoke(SimpleNamespace(invoke=invoke), [])
        self.assertEqual(invoke.call_count, 1)

    def test_temporary_deficit_recovers_with_bounded_exponential_backoff(self):
        failure = http_error(503, 'UNAVAILABLE')
        task = Mock(side_effect=[failure, failure, 'fixture recovered'])
        with (patch('backend.gemini.uniform', return_value=0.75), patch('backend.gemini.sleep') as wait,
              self.assertLogs('backend.gemini', 'WARNING') as logs):
            self.assertEqual(GeminiCalls(1).run('planning fixture', task), 'fixture recovered')
        self.assertEqual(task.call_count, 3)
        self.assertEqual([call.args[0] for call in wait.call_args_list], [0.8, 1.55])
        self.assertIn('http=503 provider=UNAVAILABLE', logs.output[0])
        self.assertNotIn('fixture-secret', ' '.join(logs.output))

    def test_retry_after_and_google_retry_info_use_the_longer_delay(self):
        failure = http_error(429, 'RESOURCE_EXHAUSTED', [{'retryDelay': '2.5s'}], {'Retry-After': '1'})
        task = Mock(side_effect=[failure, 'fixture recovered'])
        clock = [0.0]

        def advance(seconds):
            clock[0] += seconds

        with (patch('backend.gemini.monotonic', side_effect=lambda: clock[0]),
              patch('backend.gemini.sleep', side_effect=advance), self.assertLogs('backend.gemini', 'WARNING')):
            self.assertEqual(GeminiCalls(1).run('quota fixture', task), 'fixture recovered')
        self.assertEqual(task.call_count, 2)
        self.assertGreaterEqual(clock[0], 2.5)

    def test_daily_quota_and_long_retry_after_stop_automatic_retries(self):
        for failure, delay in (
            (http_error(429, 'RESOURCE_EXHAUSTED', [{'retryDelay': '2s', 'violations': [{'quotaId': 'RequestsPerDay'}]}]), 2),
            (http_error(429, 'RESOURCE_EXHAUSTED', headers={'Retry-After': '120'}), 120),
        ):
            task, fallback = Mock(side_effect=failure), Mock()
            with self.assertLogs('backend.gemini', 'WARNING'), self.assertRaises(ModelFailure) as caught:
                GeminiCalls(1).run('quota fixture', task, fallback=fallback)
            self.assertEqual((caught.exception.kind, caught.exception.retry_after), ('quota', delay))
            self.assertEqual(caught.exception.can_resume, delay == 120)
            task.assert_called_once()
            fallback.assert_not_called()

    def test_fallback_is_used_within_the_same_attempt_budget(self):
        task = Mock(side_effect=http_error(503, 'UNAVAILABLE'))
        fallback = Mock(return_value='fallback fixture')
        with patch('backend.gemini.sleep'), self.assertLogs('backend.gemini', 'WARNING'):
            self.assertEqual(GeminiCalls(1).run('planning fixture', task, fallback=fallback), 'fallback fixture')
        self.assertEqual(task.call_count, 2)
        fallback.assert_called_once()

    def test_installed_gemini_adapter_serializes_and_validates_the_plan_schema(self):
        from google.genai import types
        from langchain_core.messages import HumanMessage

        data = {'titles': ['Data Analyst'], 'locations': [{'country': 'in', 'location': 'Bangalore'}],
                'lookback_days': 30, 'target_postings': 60}
        replies = []
        for payload in ({**data, 'target_postings': -1}, data):
            part = types.Part(text=json.dumps(payload))
            candidate = types.Candidate(content=types.Content(role='model', parts=[part]), finish_reason='STOP')
            replies.append(types.GenerateContentResponse(candidates=[candidate]))
        model = build_gemini_model(Settings(Path('.'), api_key='synthetic-key'))
        runnable = model.with_structured_output(SearchPlan, method='json_schema')
        with (patch.object(model.client.models, 'generate_content', side_effect=replies) as generate,
              patch('backend.gemini.sleep'), self.assertLogs('backend.gemini', 'WARNING') as logs):
            result = GeminiCalls(1).run('planning schema fixture', lambda: runnable.invoke([HumanMessage(content='Fixture')]))
        self.assertEqual(result, SearchPlan.model_validate(data))
        self.assertEqual(generate.call_count, 2)
        config = generate.call_args.kwargs['config']
        self.assertEqual(config.response_mime_type, 'application/json')
        self.assertTrue({'titles', 'locations'} <= set(config.response_json_schema['required']))
        self.assertEqual(config.http_options.timeout, 60000)
        self.assertEqual(config.http_options.retry_options.attempts, 1)
        self.assertIn('kind=invalid_output', logs.output[0])

    def test_installed_gemini_adapter_parses_the_bound_tool_call(self):
        from google.genai import types
        from langchain_core.messages import HumanMessage
        from langchain_core.tools import tool

        @tool
        def fixture_query(query_index: int) -> int:
            """Return the selected fixture query index."""
            return query_index

        part = types.Part(function_call=types.FunctionCall(name=fixture_query.name, args={'query_index': 1}))
        candidate = types.Candidate(content=types.Content(role='model', parts=[part]), finish_reason='STOP')
        response = types.GenerateContentResponse(candidates=[candidate])
        model = build_gemini_model(Settings(Path('.'), api_key='synthetic-key'))
        runnable = model.bind_tools([fixture_query], tool_choice='any')
        with patch.object(model.client.models, 'generate_content', return_value=response) as generate:
            output = GeminiCalls(1).invoke(runnable, [HumanMessage(content='Choose a fixture query.')])
        chosen, = output.tool_calls
        config = generate.call_args.kwargs['config']
        self.assertEqual(config.tool_config.function_calling_config.mode, 'ANY')
        self.assertEqual(chosen['name'], fixture_query.name)
        self.assertEqual(fixture_query.invoke(chosen['args']), 1)
