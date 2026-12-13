import argparse
import json
import time
from http.cookiejar import CookieJar
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import HTTPCookieProcessor, Request, build_opener


SAMPLES = {
    '01': ('Data Analyst', 'Bangalore', '01-clear'),
    '02': ('Engineer', 'Texas', '02-ambiguous'),
}


def main():
    parser = argparse.ArgumentParser(description='Run one assessment sample using the live TalentMetric server.')
    parser.add_argument('sample', choices=SAMPLES)
    parser.add_argument('--origin', default='http://127.0.0.1:8000')
    options = parser.parse_args()
    origin = options.origin.rstrip('/')
    role, location, folder = SAMPLES[options.sample]
    client = build_opener(HTTPCookieProcessor(CookieJar()))

    def request(path, payload=None, raw=False, method=None):
        body = json.dumps(payload).encode('utf-8') if payload is not None else None
        headers = {'Content-Type': 'application/json'} if body else {}
        with client.open(Request(f'{origin}/api{path}', data=body, headers=headers, method=method), timeout=30) as response:
            data = response.read()
        return data if raw else json.loads(data)

    try:
        session = request('/session')
        if session['blockers']:
            raise SystemExit('Live sample unavailable. ' + ' '.join(session['blockers']))
        budget = session.get('api_usage')
        if budget and not budget['local_remaining']:
            raise SystemExit('Live sample unavailable. The local Adzuna budget is exhausted.')
        request('/preferences', {'require_approval': True, 'default_target': 20, 'default_lookback': 30}, method='PUT')
        run = request('/runs', {'role': role, 'location': location})
        route = f'/runs/{run["id"]}'
        previous = None
        print(f'Research thread {run["id"]}')
        while run['status'] in ('queued', 'running', 'waiting'):
            if run['stage'] != previous:
                print(run['stage'].replace('_', ' ').capitalize())
                previous = run['stage']
            if pending := (run['pending'] if run['status'] == 'waiting' else None):
                if pending['kind'] == 'clarification':
                    answers = []
                    for question in pending['questions']:
                        answer = ''
                        while not answer:
                            answer = input(f'{question} ').strip()
                        answers.append(answer)
                    response = {'answers': answers}
                else:
                    print(json.dumps(pending['plan'], indent=2))
                    if input('Approve this plan? [y/N] ').strip().casefold() != 'y':
                        raise SystemExit('The plan still awaits approval. Rerun the sample when you are ready to approve a plan.')
                    response = {'plan': None}
                run = request(route + '/resume', {'interrupt_id': pending['id'], 'response': response})
                continue
            time.sleep(2)
            run = request(route)
        if run['status'] != 'completed' or not run['report']:
            raise SystemExit(f'The sample did not complete. Status: {run["status"]}. Review thread {run["id"]} before publishing exports.')
        if bool(run['report']['clarification']) != (options.sample == '02'):
            raise SystemExit('The completed run did not demonstrate the expected clarification behavior.')
        attempts = [query for attempt in run['report']['search_attempts'] for query in attempt['queries']]
        if not any(query['http_attempts'] and query['fetched_at'] and not query['cached'] for query in attempts):
            raise SystemExit('The sample requires at least one successful live Adzuna request in this thread.')
        exports = {name: request(f'{route}/report.{name}', raw=True) for name in ('json', 'md')}
    except HTTPError as error:
        reply = json.loads(error.read())
        raise SystemExit(reply.get('error', {}).get('message', f'HTTP {error.code}')) from None
    except URLError:
        raise SystemExit('The TalentMetric server is not reachable.') from None
    destination = Path('samples') / folder
    destination.mkdir(parents=True, exist_ok=True)
    for name, body in exports.items():
        (destination / f'report.{name}').write_bytes(body)
    print(f'Saved live reports in {destination.as_posix()}')


if __name__ == '__main__':
    main()
