import logging
import math
import re
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from random import uniform
from threading import BoundedSemaphore, Lock
from time import monotonic, sleep
from traceback import extract_tb

from pydantic import ValidationError


DEFAULT_GEMINI_MODEL = 'gemini-3.5-flash-lite'
MAX_RETRY_WAIT = 40
RETRYABLE = {'invalid_output', 'overload', 'timeout', 'transient'}
CAN_FALL_BACK = {'overload', 'timeout', 'transient', 'unsupported_model'}
LOG = logging.getLogger(__name__)


class ModelFailure(Exception):
    def __init__(self, message, kind='invalid_output', *, status=None, provider_code=None, retry_after=None, hard_quota=False):
        super().__init__(message)
        self.kind = kind
        self.status = status
        self.provider_code = provider_code
        self.retry_after = retry_after
        self.hard_quota = hard_quota

    @property
    def retryable(self):
        return self.kind in RETRYABLE or (self.kind == 'quota' and not self.hard_quota
                                          and self.retry_after is not None and self.retry_after <= MAX_RETRY_WAIT)

    @property
    def can_resume(self):
        return not self.hard_quota and self.kind in RETRYABLE | {'quota', 'connection'}

    @property
    def default_cooldown(self):
        return {'quota': 60, 'connection': 15, 'credentials': 15, 'permission': 15}.get(self.kind, 0)

    @property
    def public_message(self):
        code = ' '.join(part for part in (f'HTTP {self.status}' if self.status else None, self.provider_code) if part)
        message = f'{self} ({code})' if code else str(self)
        if self.retry_after is not None:
            message += f' Retry after at least {math.ceil(self.retry_after)} seconds.'
        return message


def error_chain(error):
    errors = []
    while error is not None and len(errors) < 8 and all(error is not seen for seen in errors):
        errors.append(error)
        error = error.__cause__ or error.__context__
    return errors


def retry_seconds(value):
    if isinstance(value, dict):
        seconds, nanos = value.get('seconds', 0), value.get('nanos', 0)
        try:
            delay = float(seconds) + float(nanos) / 1_000_000_000
            return delay if math.isfinite(delay) and delay >= 0 else None
        except (TypeError, ValueError):
            return None
    if not isinstance(value, (str, int, float)):
        return None
    try:
        delay = float(str(value).removesuffix('s'))
        return delay if math.isfinite(delay) and delay >= 0 else None
    except ValueError:
        try:
            ended = parsedate_to_datetime(str(value))
            return max(0, (ended - datetime.now(timezone.utc)).total_seconds()) if ended.tzinfo else None
        except (TypeError, ValueError, OverflowError):
            return None


def provider_error_fields(errors):
    status, codes, delays, hard_quota = None, [], [], False

    def add_code(value):
        nonlocal status
        value = str(getattr(value, 'name', value)).upper()
        if re.fullmatch(r'[1-5][0-9]{2}', value):
            status = status or int(value)
        elif value != 'NONE' and re.fullmatch(r'[A-Z][A-Z0-9_]{1,63}', value) and value not in codes:
            codes.append(value)

    for error in errors:
        response = getattr(error, 'response', None)
        for value in (getattr(error, 'code', None), getattr(error, 'status', None),
                      getattr(error, 'status_code', None), getattr(response, 'status_code', None)):
            add_code(value)
        headers = getattr(response, 'headers', {}) or getattr(error, 'headers', {}) or {}
        delays.append(retry_seconds(headers.get('Retry-After', headers.get('retry-after'))))
        payload = getattr(error, 'response_json', None) or getattr(error, 'details', None)
        if not isinstance(payload, (dict, list)) and response is not None:
            try:
                payload = response.json()
            except (AttributeError, ValueError, RuntimeError):
                payload = None
        if isinstance(payload, dict):
            payload = payload.get('error', payload)
            if isinstance(payload, dict):
                add_code(payload.get('code'))
                add_code(payload.get('status'))
                payload = payload.get('details', [])
        if isinstance(payload, list):
            for item in payload:
                if not isinstance(item, dict):
                    continue
                add_code(item.get('reason'))
                delays.append(retry_seconds(item.get('retryDelay')))
                for violation in item.get('violations', []) or []:
                    if isinstance(violation, dict):
                        quota_id = str(violation.get('quotaId', '')).casefold().replace('_', '')
                        hard_quota |= 'perday' in quota_id or str(violation.get('quotaValue')) == '0'
    return status, codes, max((delay for delay in delays if delay is not None), default=None), hard_quota


def model_failure(error, provider='Gemini', credential_name='GOOGLE_API_KEY'):
    if isinstance(error, ModelFailure):
        return error
    errors = error_chain(error)
    status, codes, delay, hard_quota = provider_error_fields(errors)
    names = {type(item).__name__ for item in errors}
    # Recognize provider variants without retaining raw messages or request headers.
    detail = ' '.join(str(item).casefold() for item in errors)

    def failure(message, kind):
        return ModelFailure(message, kind, status=status, provider_code=next(iter(codes), None),
                            retry_after=delay, hard_quota=hard_quota)

    if status == 401 or 'UNAUTHENTICATED' in codes or 'ModelAuthenticationError' in names or any(marker in detail for marker in (
        'api_key_invalid', 'api_key_expired', 'api key not valid', 'invalid api key', 'api key expired',
        'invalid_api_key',
    )) or {'API_KEY_INVALID', 'API_KEY_EXPIRED', 'invalid_api_key'}.intersection(codes):
        return failure(f'{provider} rejected the API key. Check {credential_name}.', 'credentials')
    if status == 429 or 'RESOURCE_EXHAUSTED' in codes or {
        'ModelRateLimitError', 'GoogleRateLimitError', 'RateLimitError',
    }.intersection(names) or 'rate_limit_exceeded' in codes:
        hard_quota |= any(term in detail for term in (
            'daily quota', 'requests per day', 'tokens per day', '(tpd)', 'limit: 0', 'spend cap', 'prepay balance'))
        return failure(f'{provider} reached a project quota or rate limit. Check usage before retrying.', 'quota')
    if status == 403 or 'PERMISSION_DENIED' in codes or 'ModelPermissionDeniedError' in names or 'free tier is not available for this project' in detail:
        return failure(f'{provider} denied this project access. Check account access and model eligibility.', 'permission')
    if status == 404 or 'NOT_FOUND' in codes or 'ModelNotFoundError' in names or 'not supported for generatecontent' in detail or (
        'model is not supported' in detail or 'does not exist or you do not have access' in detail or 'model_not_found' in codes
    ):
        return failure(f'The configured {provider} model is unavailable to this project. Check LLM_MODEL and account access.', 'unsupported_model')
    if status in {408, 504} or 'DEADLINE_EXCEEDED' in codes or {
        'ReadTimeout', 'WriteTimeout', 'PoolTimeout', 'TimeoutError', 'ModelTimeoutError', 'GoogleTimeoutError',
    }.intersection(names):
        return failure(f'{provider} did not respond before the request deadline.', 'timeout')
    if status == 503 or 'UNAVAILABLE' in codes:
        return failure(f'{provider} could not serve this request. Retry this run when capacity returns.', 'overload')
    if status in {500, 502} or 'INTERNAL' in codes:
        return failure(f'{provider} returned a server error while processing this request.', 'transient')
    if any(isinstance(item, OSError) for item in errors) or names & {
        'ConnectError', 'ConnectTimeout', 'NetworkError', 'ProxyError', 'RemoteProtocolError', 'APIConnectionError',
        'TransportError', 'ModelConnectionError',
    }:
        if not status:
            return failure(f'Could not connect to {provider}. Check the backend network and proxy settings.', 'connection')
    if any(isinstance(item, ValidationError) for item in errors) or names & {'OutputParserException', 'JSONDecodeError'}:
        return failure(f'{provider} returned an invalid structured response.', 'invalid_output')
    if status == 400 and any(word in detail for word in ('schema', 'response_json_schema', 'response_schema')):
        return failure(f'{provider} rejected the structured-output schema for this model.', 'rejected_request')
    if status or codes:
        return failure(f'{provider} rejected the model request. Check the selected model and request settings.', 'rejected_request')
    return failure(f'TalentMetric could not process the {provider} request. Check the backend diagnostic log.', 'local_error')


class GeminiCalls:
    def __init__(self, concurrency, provider='Gemini', credential_name='GOOGLE_API_KEY'):
        self.slots = BoundedSemaphore(concurrency)
        self.lock = Lock()
        self.block = None
        self.blocked_until = 0
        self.provider = provider
        self.credential_name = credential_name

    def blocked(self):
        with self.lock:
            if self.block is None or monotonic() >= self.blocked_until:
                return None
            failure = self.block
            return ModelFailure(str(failure), failure.kind, status=failure.status, provider_code=failure.provider_code,
                                retry_after=math.ceil(self.blocked_until - monotonic()), hard_quota=failure.hard_quota)

    def invoke(self, runnable, messages):
        return self.run('generation', lambda: runnable.invoke(messages), attempts=1)

    def run(self, operation, task, *, attempts=3, fallback=None, model=None, fallback_model=None):
        for index in range(attempts):
            with self.slots:
                if blocker := self.blocked():
                    raise blocker
                try:
                    return task()
                except Exception as error:
                    failure = model_failure(error, provider=self.provider, credential_name=self.credential_name)
                    trace = extract_tb(error_chain(error)[-1].__traceback__)[-5:]
                    LOG.warning('%s %s model=%s kind=%s http=%s provider=%s retry_after=%s exception=%s frames=%s',
                                self.provider, operation, model or 'configured', failure.kind, failure.status, failure.provider_code,
                                failure.retry_after, type(error).__name__,
                                ' > '.join(f'{Path(frame.filename).name}:{frame.lineno}:{frame.name}' for frame in trace))
                    if failure.default_cooldown:
                        pause = failure.retry_after if failure.retry_after is not None else failure.default_cooldown
                        with self.lock:
                            deadline = monotonic() + pause
                            if deadline >= self.blocked_until:
                                self.block, self.blocked_until = failure, deadline
            can_switch = fallback is not None and failure.kind in CAN_FALL_BACK and (
                failure.kind == 'unsupported_model' or index + 2 >= attempts)
            delay = failure.retry_after or 0
            if index + 1 >= attempts or delay > MAX_RETRY_WAIT or not (failure.retryable or can_switch):
                raise failure from None
            if can_switch:
                task, model, fallback = fallback, fallback_model, None
            sleep(max(delay, uniform(0.5, 1.0) * 2 ** index) + 0.05)


def build_gemini_model(settings, *, model=None):
    from langchain_google_genai import ChatGoogleGenerativeAI

    model = model or settings.model
    options = {'thinking_level': 'minimal'} if model == DEFAULT_GEMINI_MODEL else {}
    return ChatGoogleGenerativeAI(model=model, api_key=settings.api_key, vertexai=False,
                                  timeout=settings.llm_timeout_seconds, max_retries=1, **options)


DEFAULT_GROQ_MODEL = 'openai/gpt-oss-120b'


def build_groq_model(settings, *, model=None):
    from langchain_groq import ChatGroq

    model = model or settings.model
    return ChatGroq(model=model, api_key=settings.api_key, timeout=settings.llm_timeout_seconds, max_retries=1)
