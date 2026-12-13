import hashlib
import json
import re
import time
import unicodedata
from datetime import date, datetime, timezone
from email.utils import parsedate_to_datetime
from html import unescape
from html.parser import HTMLParser
from urllib.parse import parse_qsl, urlencode, urlsplit

from pydantic import ValidationError

from .models import Market, Posting, QueryResult, Salary


CURRENCIES = {
    'au': 'AUD', 'ca': 'CAD', 'de': 'EUR', 'fr': 'EUR', 'gb': 'GBP', 'in': 'INR',
    'nl': 'EUR', 'nz': 'NZD', 'sg': 'SGD', 'us': 'USD', 'za': 'ZAR',
}
PAGE_SIZE = 50
PERIODS = {
    'hour': 'hourly', 'hourly': 'hourly', 'per hour': 'hourly',
    'month': 'monthly', 'monthly': 'monthly', 'per month': 'monthly',
    'year': 'annual', 'yearly': 'annual', 'annual': 'annual', 'annually': 'annual',
    'annum': 'annual', 'per year': 'annual', 'per annum': 'annual',
}


class TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []

    def handle_data(self, data):
        self.parts.append(data)


def clean(value, limit):
    if not isinstance(value, str):
        return ''
    parser = TextExtractor()
    try:
        parser.feed(value[:limit * 3])
        parser.close()
    except AssertionError:
        return ' '.join(unescape(value[:limit]).split())
    return ' '.join(' '.join(parser.parts or [value[:limit]]).split())[:limit]


def normalized(value):
    value = unicodedata.normalize('NFKC', value or '').casefold()
    return ' '.join(re.findall(r'\w+', value))


def safe_link(value):
    if not isinstance(value, str):
        return None
    try:
        url = urlsplit(value)
        if url.scheme in ('http', 'https') and url.hostname and not url.username and not url.password:
            return value
    except ValueError:
        pass
    return None


def salary_from_ad(row, country):
    raw_period = row.get('salary_period') or row.get('salary_frequency')
    period = 'annual' if not raw_period else PERIODS.get(str(raw_period).strip().lower())
    currency = row.get('salary_currency') or CURRENCIES[country]
    predicted = str(row.get('salary_is_predicted')).lower()
    kind = {'0': 'Employer-disclosed', 'false': 'Employer-disclosed', '1': 'Estimated', 'true': 'Estimated'}
    if not period or not isinstance(currency, str):
        return None
    bounds = [row.get('salary_min'), row.get('salary_max')]
    if any(type(bound) is bool for bound in bounds):
        return None
    # Adzuna does not always supply a pay period. Annualizing a figure we had to guess the
    # period for (rather than one Adzuna stated) is not trustworthy enough to count as a
    # confident employer-disclosed observation, even when Adzuna's own prediction flag says so.
    resolved_kind = kind.get(predicted, 'Unspecified') if raw_period else 'Unspecified'
    try:
        return Salary(currency=currency.upper(), period=period, kind=resolved_kind,
                      minimum=bounds[0], maximum=bounds[1])
    except ValidationError:
        return None


def posting_from_ad(row, country, since: date, until: date, retrieved_at=None):
    if not isinstance(row, dict) or not isinstance(row.get('id'), (int, str)) or isinstance(row['id'], bool):
        return None
    original_id = str(row['id']).strip()
    url = safe_link(row.get('redirect_url'))
    title = clean(row.get('title'), 200)
    if not original_id or len(original_id) > 100 or not title or not url:
        return None
    try:
        created = date.fromisoformat(str(row.get('created', ''))[:10])
        if not since <= created <= until:
            return None
        company = row['company'] if isinstance(row.get('company'), dict) else {}
        location = row['location'] if isinstance(row.get('location'), dict) else {}
        return Posting(
            id=f'adzuna:{country}:{original_id}', title=title, country=country, url=url, posted_at=created,
            employer=clean(company.get('display_name'), 200) or None,
            location=clean(location.get('display_name'), 200) or None,
            description=clean(row.get('description'), 2600), salary=salary_from_ad(row, country), retrieved_at=retrieved_at,
        )
    except (ValueError, ValidationError):
        return None


def deduplicate(postings):
    unique: dict[str, Posting] = {}
    urls: set[str] = set()
    descriptions: set[tuple[str, ...]] = set()
    for posting in postings:
        url = urlsplit(posting.url)
        params = sorted((key, value) for key, value in parse_qsl(url.query)
                        if not key.startswith('utm_') and key not in {'gclid', 'fbclid'})
        canonical_url = url._replace(scheme='https', netloc=url.netloc.casefold(), query=urlencode(params), fragment='').geturl()
        description = normalized(posting.description)
        fingerprint = (posting.country, normalized(posting.title), normalized(posting.employer),
                       normalized(posting.location), description)
        if posting.id in unique or canonical_url in urls or (len(description) >= 160 and fingerprint in descriptions):
            continue
        unique[posting.id] = posting
        urls.add(canonical_url)
        if len(description) >= 160:
            descriptions.add(fingerprint)
    return list(unique.values())


def retry_delay(value):
    if value.isascii() and value.isdigit() and len(value) < 8:
        return max(1, int(value))
    try:
        timestamp = parsedate_to_datetime(value)
        if timestamp.tzinfo is not None:
            return max(1, (timestamp - datetime.now(timezone.utc)).total_seconds())
    except (TypeError, ValueError, OverflowError):
        pass
    return 1


class Adzuna:
    def __init__(self, app_id, app_key, *, ledger, client=None, sleep=time.sleep):
        if client is None:
            import httpx

            client = httpx.Client(timeout=httpx.Timeout(15, connect=5), follow_redirects=False, trust_env=True)
            self.request_error = httpx.RequestError
            self.connect_error = (httpx.ConnectError, httpx.ConnectTimeout, httpx.ProxyError)
        else:
            self.request_error = OSError
            self.connect_error = (ConnectionError,)
        self.credentials = {'app_id': app_id, 'app_key': app_key}
        self.client = client
        self.sleep = sleep
        self.ledger = ledger

    def search(self, title: str, market: Market, days: int, page: int, *, thread_id: str):
        endpoint = f'https://api.adzuna.com/v1/api/jobs/{market.country}/search/{page}'
        params = dict(self.credentials, results_per_page=PAGE_SIZE, what=title,
                      where=market.location, max_days_old=days, sort_by='date')
        key = hashlib.sha256(json.dumps([market.country, title.strip().casefold(), market.location.strip().casefold(),
                                         days, page, PAGE_SIZE]).encode()).hexdigest()
        query = QueryResult(title=title, location=market, page=page)
        for trial in range(2):
            request_id, blocker, cached = self.ledger.claim(thread_id, key, retry=trial > 0)
            if cached:
                payload, received_at = cached
                query.cached = True
                query.fetched_at = datetime.fromtimestamp(received_at, timezone.utc)
                return self._page(query, payload)
            if blocker:
                messages = {'budget_exhausted': 'The local Adzuna request budget is exhausted.',
                            'duplicate_query': 'This exact query was already attempted on this thread.',
                            'query_in_progress': 'Another run is fetching this exact query.'}
                if query.error is not None and blocker == 'budget_exhausted':
                    query.error += ' The local request budget blocked the retry.'
                else:
                    query.error_code, query.error = blocker, messages[blocker]
                break

            query.http_attempts += 1
            wait = 1
            try:
                response = self.client.get(endpoint, params=params, headers={'Accept': 'application/json'})
            except self.request_error as error:
                transient = not isinstance(error, self.connect_error)
                query.error_code = 'transient' if transient else 'connection'
                query.error = 'Adzuna connection or timeout.'
            else:
                status = response.status_code
                transient = status in {500, 502, 503, 504}
                if response.is_success:
                    try:
                        payload = response.json()
                    except ValueError:
                        payload = None
                    if isinstance(payload, dict) and isinstance(payload.get('results'), list):
                        payload = {'count': payload.get('count'), 'results': payload['results'][:PAGE_SIZE]}
                        self.ledger.finish(request_id, key, 'success', payload)
                        query.fetched_at = datetime.now(timezone.utc)
                        query.error = query.error_code = None
                        return self._page(query, payload)
                    query.error_code, query.error = 'invalid_response', 'Adzuna returned an invalid response.'
                elif status in {401, 403}:
                    query.error_code, query.error = 'access_denied', 'Adzuna denied access. Check credentials, quota, and market access.'
                elif status in {402, 429}:
                    query.error_code, query.error = 'provider_limit', 'Adzuna reported a quota or rate limit.'
                else:
                    query.error_code, query.error = ('transient' if transient else 'http_error'), f'Adzuna returned HTTP {status}.'
                wait = retry_delay(response.headers.get('Retry-After', '1'))
            self.ledger.finish(request_id, key, query.error_code)
            if not transient or trial > 0 or wait > 4:
                break
            self.sleep(wait)
        return query, []

    @staticmethod
    def _page(query, payload):
        rows = payload['results']
        query.raw_count = len(rows)
        total = payload['count']
        query.api_total = total if type(total) is int and total >= 0 else None
        return query, rows
