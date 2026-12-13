import argparse
import hashlib
import json
import mimetypes
import re
import secrets
from http import HTTPStatus
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

from pydantic import ValidationError

from .models import HiringRequest, MarketBrief, PlanDecision, Preferences, ResumeRequest, ReviewAnswers
from .reporting import markdown
from .runner import ResearchRunner, Settings
from .storage import model_retry_for


COOKIE = 'talentmetric_session'
TOKEN = re.compile(r'[A-Za-z0-9_-]{43}')
RUN_ROUTE = re.compile(r'/api/runs/([a-f0-9-]{36})(?:/(resume|retry|report\.(?:json|md)))?')
CSRF_METHODS = {'POST', 'PUT'}
STATIC_TYPES = {'.js': 'text/javascript', '.css': 'text/css', '.svg': 'image/svg+xml', '.webp': 'image/webp'}


class ApiError(Exception):
    def __init__(self, status, code, message):
        self.status, self.code, self.message = status, code, message


def public_run(run):
    payload = {key: value for key, value in run.items() if key not in {'owner', 'preferences', 'resume'}}
    payload['retry'] = model_retry_for(run)
    if run['report']:
        report = MarketBrief.model_validate(run['report'])
        payload['report'] = report.model_dump(mode='json')
        if report.status == 'partial':
            payload['completion_reasons'] = report.completion_reasons()
    return payload


def handler_for(runner, dist):
    store = runner.store
    ledger = getattr(runner, 'ledger', None)
    dist = dist.resolve()

    class Handler(BaseHTTPRequestHandler):
        timeout = 20

        def setup(self):
            super().setup()
            self.new_session = None

        def log_message(self, format, *args):
            # Avoid logging request targets, which can carry externally supplied parameters.
            return

        def respond(self, status, body, mime='application/json; charset=utf-8', filename=None):
            data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode('utf-8')
            self.send_response(status)
            self.send_header('Content-Type', mime)
            self.send_header('Content-Length', str(len(data)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Referrer-Policy', 'no-referrer')
            if filename:
                self.send_header('Content-Disposition', f'attachment; filename="{filename}"')
            if self.new_session:
                secure = '; Secure' if runner.settings.origin.startswith('https://') else ''
                self.send_header('Set-Cookie', f'{COOKIE}={self.new_session}; HttpOnly; SameSite=Strict; Path=/; Max-Age=31536000{secure}')
            self.end_headers()
            if self.command != 'HEAD':
                self.wfile.write(data)

        def session(self, create=False):
            cookies = SimpleCookie()
            try:
                cookies.load(self.headers.get('Cookie', ''))
            except ValueError:
                pass
            token = cookies[COOKIE].value if COOKIE in cookies else ''
            if not TOKEN.fullmatch(token):
                if not create:
                    raise ApiError(401, 'session_required', 'Open the research workspace before using this endpoint.')
                token = self.new_session = secrets.token_urlsafe(32)
            return hashlib.sha256(token.encode()).hexdigest()

        def validated_body(self, model):
            if self.headers.get_content_type() != 'application/json':
                raise ApiError(415, 'unsupported_media', 'Send JSON in the request body.')
            try:
                length = int(self.headers.get('Content-Length', '0'))
            except ValueError:
                length = 0
            if not 0 < length <= 32_768:
                raise ApiError(413, 'invalid_body_length', 'Send a JSON body up to 32 KB.')
            try:
                return model.model_validate_json(self.rfile.read(length))
            except ValidationError as error:
                details = ['.'.join(map(str, item['loc'])) + ' ' + item['msg']
                           for item in error.errors(include_url=False, include_input=False)[:4]]
                raise ApiError(422, 'invalid_input', ' '.join(details)) from None

        def available(self):
            blockers = runner.blockers()
            if blockers:
                raise ApiError(503, 'research_unavailable', ' '.join(blockers))

        def handle_api(self, path):
            if self.command in CSRF_METHODS:
                origin = self.headers.get('Origin')
                expected = runner.settings.origin or f'http://{self.headers.get("Host")}'
                if (origin and origin != expected) or self.headers.get('Sec-Fetch-Site') == 'cross-site':
                    raise ApiError(403, 'origin_denied', 'This request must come from the TalentMetric workspace.')
            if path == '/api/health' and self.command == 'GET':
                return self.respond(200, {'status': 'ok', 'research_ready': not runner.blockers()})
            if path == '/api/session' and self.command == 'GET':
                owner = self.session(create=True)
                return self.respond(200, {'preferences': store.preferences(owner).model_dump(),
                                          'history': store.history(owner), 'blockers': runner.blockers(),
                                          'api_usage': ledger.snapshot() if ledger else None})
            owner = self.session()
            if path == '/api/preferences' and self.command == 'PUT':
                preferences = self.validated_body(Preferences)
                store.save_preferences(owner, preferences)
                return self.respond(200, preferences.model_dump())
            if path == '/api/runs':
                if self.command == 'GET':
                    return self.respond(200, store.history(owner))
                if self.command == 'POST':
                    request = self.validated_body(HiringRequest)
                    self.available()
                    if ledger and not ledger.cache_seconds and ledger.snapshot()['local_remaining'] == 0:
                        raise ApiError(429, 'budget_exhausted', 'The local Adzuna request budget is exhausted. Existing reports are still available.')
                    identity = store.create(owner, request, store.preferences(owner))
                    if identity is None:
                        raise ApiError(429, 'workspace_busy', 'The research queue is full. Try again shortly.')
                    runner.enqueue(identity)
                    return self.respond(202, public_run(store.get(identity, owner)))
            route = RUN_ROUTE.fullmatch(path)
            if route:
                identity, operation = route.groups()
                run = store.get(identity, owner)
                if run is None:
                    raise ApiError(404, 'run_not_found', 'This research run is unavailable in the current session.')
                if operation is None and self.command == 'GET':
                    return self.respond(200, public_run(run))
                if operation == 'retry' and self.command == 'POST':
                    self.available()
                    result = store.queue_model_retry(identity, owner)
                    if result == 'cooldown':
                        raise ApiError(429, 'retry_cooldown', 'The model provider asked TalentMetric to wait. Try again after the time shown for this run.')
                    if result == 'busy':
                        raise ApiError(429, 'workspace_busy', 'The research queue is full. Try again shortly.')
                    if result != 'queued':
                        raise ApiError(409, 'retry_unavailable', 'This run is no longer eligible for a model retry.')
                    runner.enqueue(identity)
                    return self.respond(202, public_run(store.get(identity, owner)))
                if operation == 'resume' and self.command == 'POST':
                    answer = self.validated_body(ResumeRequest)
                    pending = run['pending']
                    if run['status'] != 'waiting' or not pending or pending['id'] != answer.interrupt_id:
                        raise ApiError(409, 'interrupt_closed', 'This input request has already changed. Refresh the run.')
                    if pending['kind'] == 'clarification':
                        if not isinstance(answer.response, ReviewAnswers) or len(answer.response.answers) != len(pending['questions']):
                            raise ApiError(422, 'answers_incomplete', 'Answer each question before resuming.')
                    elif not isinstance(answer.response, PlanDecision):
                        raise ApiError(422, 'plan_required', 'Approve the plan or submit a complete edited plan.')
                    self.available()
                    queued = store.queue_resume(identity, owner, answer)
                    if queued is None:
                        raise ApiError(429, 'workspace_busy', 'The research queue is full. Try again shortly.')
                    if not queued:
                        raise ApiError(409, 'interrupt_closed', 'This input request has already changed. Refresh the run.')
                    runner.enqueue(identity)
                    return self.respond(202, public_run(store.get(identity, owner)))
                if operation in ('report.json', 'report.md') and self.command == 'GET':
                    if not run['report']:
                        raise ApiError(409, 'report_pending', 'This run does not have a report yet.')
                    report = MarketBrief.model_validate(run['report'])
                    extension = operation.split('.')[-1]
                    data = report.model_dump_json(indent=2) if extension == 'json' else markdown(report)
                    mime = 'application/json' if extension == 'json' else 'text/markdown'
                    return self.respond(200, data.encode('utf-8'), f'{mime}; charset=utf-8', f'talentmetric-{identity}.{extension}')
            raise ApiError(404, 'not_found', 'This API endpoint is unavailable.')

        def handle_static(self, path):
            if self.command not in ('GET', 'HEAD'):
                raise ApiError(405, 'method_not_allowed', 'Use GET for frontend assets.')
            asset = (dist / (unquote(path.lstrip('/')) or 'index.html')).resolve()
            if not asset.is_relative_to(dist) or not asset.is_file():
                if path == '/' and not (dist / 'index.html').is_file():
                    raise ApiError(503, 'frontend_unbuilt', 'Build the React frontend with npm run build.')
                raise ApiError(404, 'not_found', 'This asset is unavailable.')
            mime = STATIC_TYPES.get(asset.suffix) or mimetypes.guess_type(asset.name)[0] or 'application/octet-stream'
            return self.respond(200, asset.read_bytes(), mime)

        def dispatch(self):
            path = urlsplit(self.path).path
            try:
                if path.startswith('/api/'):
                    self.handle_api(path)
                else:
                    self.handle_static(path)
            except ApiError as error:
                self.respond(error.status, {'error': {'code': error.code, 'message': error.message}})
            except (BrokenPipeError, ConnectionResetError, TimeoutError):
                return
            except Exception as error:
                print(f'Request stopped: {type(error).__name__}', flush=True)
                self.respond(HTTPStatus.INTERNAL_SERVER_ERROR, {'error': {'code': 'server_error', 'message': 'The server could not complete this request.'}})

        do_GET = do_HEAD = do_POST = do_PUT = dispatch

    return Handler


def main():
    parser = argparse.ArgumentParser(description='Run the TalentMetric web workspace.')
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port', type=int, default=8000)
    options = parser.parse_args()
    runner = ResearchRunner(Settings.load())
    try:
        with ThreadingHTTPServer((options.host, options.port), handler_for(runner, Path('dist'))) as server:
            print(f'TalentMetric listening on http://{options.host}:{options.port}', flush=True)
            server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        runner.close()


if __name__ == '__main__':
    main()
