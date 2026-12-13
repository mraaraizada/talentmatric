import unittest
from datetime import date, datetime, timezone

from pydantic import ValidationError

from backend.analytics import evidence_for, measure_compensation, measure_demand, measure_outlook, measure_skills, percentile
from backend.models import Attempt, Classification, Judgment, Market, MarketBrief, QueryResult, SearchPlan
from backend.sources import deduplicate, posting_from_ad, retry_delay, salary_from_ad


AS_OF = date(2026, 4, 30)


def fixture_row(identity='1', **extra):
    """Synthetic provider payload for tests. Never a live posting."""
    return {
        'id': identity, 'title': 'Data Analyst', 'company': {'display_name': 'Fixture Employer'},
        'location': {'display_name': 'Bangalore'}, 'created': '2026-04-29T12:00:00Z',
        'redirect_url': f'https://example.invalid/fixture/{identity}',
        'description': 'Use SQL and MS Excel. Communication skills are useful.',
        'salary_min': 20, 'salary_max': 40, 'salary_period': 'hourly', 'salary_is_predicted': 0,
    } | extra


def fixture_posting(identity='1', **extra):
    return posting_from_ad(fixture_row(identity, **extra), 'in', date(2026, 4, 1), AS_OF)


def fixture_evidence(posting):
    return evidence_for(posting, Judgment(posting_id=posting.id, relevant=True, relevance_quote='Data Analyst', skills=[
        Classification(name='SQL', kind='Technical', quote='Use SQL'),
        Classification(name='MS Excel', kind='Technical', quote='MS Excel'),
        Classification(name='Excel', kind='Professional', quote='MS Excel'),
        Classification(name='Communication skills', kind='Professional', quote='Communication skills'),
        Classification(name='Python', kind='Technical', quote='Python'),
    ]))


def fixture_report(identity):
    row = fixture_evidence(fixture_posting())
    market = Market(country='in', location='Bangalore')
    attempt = Attempt(number=1, reason='Synthetic test only', from_date=date(2026, 4, 1), to_date=AS_OF,
                      plan=SearchPlan(titles=['Data Analyst'], locations=[market], lookback_days=30, target_postings=10),
                      queries=[QueryResult(title='Data Analyst', location=market, page=1, api_total=42, raw_count=1)],
                      raw_count=1, rejected_count=0, duplicate_count=0)
    demand = measure_demand(AS_OF, [row], 1, [row], [attempt])
    skills = measure_skills([row])
    return MarketBrief(thread_id=identity, generated_at=datetime(2026, 4, 30, tzinfo=timezone.utc), as_of=AS_OF,
                       status='partial', request={'role': 'Data Analyst', 'location': 'Bangalore'}, executive_summary='Test fixture only.',
                       demand=demand, compensation=measure_compensation([row]), skills=skills,
                       recommendations=['Test fixture only.'], outlook=measure_outlook(AS_OF, demand, skills, [row]),
                       overall_confidence='Low', evidence=[row], valid_posting_ids=[row.id], assessed_posting_ids=[row.id],
                       clarification=[], search_attempts=[attempt], assumptions=[], limitations=['Test data.'], run_notes=[])


class AnalyticsTests(unittest.TestCase):
    def test_validates_source_date_and_url(self):
        self.assertIsNone(fixture_posting(created='2026-05-01T00:00:00Z'))
        self.assertIsNone(fixture_posting(created='invalid'))
        self.assertIsNone(fixture_posting(redirect_url='javascript:alert(1)'))
        self.assertIsNone(fixture_posting(redirect_url='https://user:pass@example.invalid/'))
        self.assertIsNone(fixture_posting(title=''))

    def test_deduplicates_provider_ids_and_tracking_urls(self):
        unique = deduplicate([fixture_posting(), fixture_posting(), fixture_posting('2', redirect_url='https://example.invalid/fixture/1?utm_source=x'), fixture_posting('3')])
        self.assertEqual([row.id for row in unique], ['adzuna:in:1', 'adzuna:in:3'])

    def test_deduplicates_reposted_descriptions_in_same_market(self):
        desc = 'Work with the engineering team on customer reporting and business intelligence. ' * 3
        self.assertEqual(len(deduplicate([fixture_posting(description=desc), fixture_posting('2', description=desc)])), 1)

    def test_skill_aliases_have_one_vote_and_need_a_quote(self):
        evidence = fixture_evidence(fixture_posting())
        skills = measure_skills([evidence, fixture_evidence(fixture_posting('2'))])
        self.assertEqual({item.name: item.count for item in skills.items}, {'Communication': 2, 'Microsoft Excel': 2, 'SQL': 2})
        self.assertTrue(all(item.percentage == 100 for item in skills.items))
        self.assertTrue(all(len(item.evidence_ids) == 2 for item in skills.items))
        self.assertEqual(next(item.kind for item in skills.items if item.name == 'Communication'), 'Professional')

    def test_relevance_requires_a_source_quote(self):
        posting = fixture_posting()
        self.assertIsNone(evidence_for(posting, Judgment(posting_id=posting.id, relevant=True, relevance_quote='Different occupation', skills=[])))

    def test_sales_specialism_is_not_an_analyst_match(self):
        posting = fixture_posting(title='Data Analytics Sales Specialist, Cloud Products')
        judgment = Judgment(posting_id=posting.id, relevant=True, relevance_quote=posting.title, skills=[])
        self.assertIsNone(evidence_for(posting, judgment, 'Data Analyst'))
        self.assertIsNotNone(evidence_for(posting, judgment, 'Data Analytics Sales Specialist'))
        reporting = fixture_posting(title='Sales Data Analyst')
        self.assertIsNotNone(evidence_for(reporting, judgment.model_copy(update={'relevance_quote': reporting.title}), 'Data Analyst'))

    def test_title_and_role_mentions_alone_do_not_count_as_skills(self):
        posting = fixture_posting(title='Data Analyst II — Power BI', description='The Data Analyst builds reports. Use SQL.')
        judgment = Judgment(posting_id=posting.id, relevant=True, relevance_quote=posting.title, skills=[
            Classification(name='Data Analyst', kind='Technical', quote='The Data Analyst'),
            Classification(name='Power BI', kind='Technical', quote='Power BI'),
            Classification(name='SQL', kind='Technical', quote='Use SQL'),
        ])
        self.assertEqual([skill.name for skill in evidence_for(posting, judgment).skills], ['SQL'])

    def test_pay_preserves_estimates_currency_and_incomplete_bounds(self):
        relevant = [fixture_evidence(fixture_posting()),
                    fixture_evidence(fixture_posting('2', salary_min=1000, salary_max=2000, salary_period='monthly', salary_is_predicted=1)),
                    fixture_evidence(fixture_posting('3', salary_min=None, salary_max=50000, salary_period='annual', salary_currency='USD'))]
        pay = measure_compensation(relevant)
        annual = next(group for group in pay.groups if group.currency == 'INR' and group.kind == 'Employer-disclosed')
        estimate = next(group for group in pay.groups if group.kind == 'Estimated')
        incomplete = next(group for group in pay.groups if group.currency == 'USD')
        self.assertEqual((annual.observed_min, annual.median, annual.observed_max), (41600, 62400, 83200))
        self.assertEqual((estimate.median, estimate.recommended_band), (18000, None))
        self.assertEqual((incomplete.incomplete_ranges, incomplete.median, incomplete.observed_min), (1, None, 50000))
        self.assertEqual(pay.disclosure_pct, 66.7)

    def test_rejects_invalid_salary_and_calculates_percentiles(self):
        for bounds in ({'salary_min': -1}, {'salary_min': 100, 'salary_max': 20}, {'salary_min': float('inf')},
                       {'salary_period': 'weekly'}, {'salary_min': True}):
            self.assertIsNone(salary_from_ad(fixture_row(**bounds), 'in'))
        self.assertEqual([percentile([10, 20, 30, 40], value) for value in (.25, .5, .75)], [17.5, 25, 32.5])

    def test_limited_evidence_has_low_confidence(self):
        relevant = [fixture_evidence(fixture_posting())]
        demand = measure_demand(AS_OF, relevant, 1, relevant, [])
        outlook = measure_outlook(AS_OF, demand, measure_skills(relevant), relevant)
        self.assertEqual((demand.unique_employers, demand.posted_in_last_7_days), (1, 1))
        self.assertEqual((outlook.classification, outlook.confidence), ('Competitive', 'Low'))
        self.assertIn('Candidate supply', outlook.limitations[0])

    def test_report_rejects_unsupported_counts(self):
        data = fixture_report('test-id').model_dump()
        data['demand']['relevant'] = 2
        with self.assertRaises(ValidationError):
            MarketBrief.model_validate(data)

    def test_report_reconciles_historical_local_blocks_without_inventing_http_failures(self):
        data = fixture_report('test-id').model_dump()
        data['status'] = 'partial'
        data['limitations'] = ['1 jobs API requests failed after applicable retries.', 'The research did not reach the relevant posting target.']
        query = data['search_attempts'][0]['queries'][0]
        data['search_attempts'][0]['queries'].append({**query, 'page': 2, 'raw_count': 0, 'http_attempts': 0,
                                                     'error_code': 'budget_exhausted', 'error': 'Local budget exhausted'})
        report = MarketBrief.model_validate(data)
        self.assertIn('The local budget blocked 1 query before contacting Adzuna.', report.limitations)
        self.assertIn('The search verified 1 of the target 10 relevant postings.', report.limitations)
        self.assertNotIn('failed after applicable retries', ' '.join(report.limitations))
        self.assertEqual(MarketBrief.model_validate_json(report.model_dump_json()), report)

    def test_retry_delay_preserves_long_provider_backoff(self):
        self.assertEqual(retry_delay('120'), 120)
        self.assertEqual(retry_delay('n/a'), 1)
