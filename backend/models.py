import re
from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator


Country = Literal['au', 'ca', 'de', 'fr', 'gb', 'in', 'nl', 'nz', 'sg', 'us', 'za']
Confidence = Literal['High', 'Medium', 'Low']
SkillKind = Literal['Technical', 'Professional']
ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=120)]
NoteText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1200)]
HttpLink = Annotated[str, StringConstraints(pattern=r'^https?://[^\s]+$', max_length=2048)]


class Model(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True, allow_inf_nan=False)


class HiringRequest(Model):
    role: ShortText
    location: ShortText
    preferences: Annotated[str, StringConstraints(max_length=1000)] = ''


class Preferences(Model):
    require_approval: bool = True
    default_target: int = Field(default=80, ge=10, le=400)
    default_lookback: int = Field(default=30, ge=7, le=90)


class Clarification(Model):
    questions: list[ShortText] = Field(max_length=3)


class Answer(Model):
    question: str
    answer: NoteText


class ReviewAnswers(Model):
    answers: list[NoteText] = Field(min_length=1, max_length=3)


class Market(Model):
    country: Country
    location: ShortText


class SearchPlan(Model):
    titles: list[ShortText] = Field(min_length=1, max_length=5)
    locations: list[Market] = Field(min_length=1, max_length=2)
    lookback_days: int = Field(ge=7, le=90)
    target_postings: int = Field(ge=10, le=400)

    @field_validator('titles')
    @classmethod
    def unique_titles(cls, values):
        return list({value.casefold(): value for value in values}.values())


class PlanDecision(Model):
    plan: SearchPlan | None = None


class ResumeRequest(Model):
    interrupt_id: Annotated[str, StringConstraints(min_length=1, max_length=128)]
    response: ReviewAnswers | PlanDecision


class Classification(Model):
    name: ShortText
    kind: SkillKind
    quote: Annotated[str, StringConstraints(min_length=1, max_length=220)]


class Judgment(Model):
    posting_id: str
    relevant: bool
    relevance_quote: str = Field(max_length=240)
    skills: list[Classification] = Field(max_length=18)
    exclusion_reason: Literal['different occupation', 'different market', 'insufficient evidence'] | None = None


class BatchJudgments(Model):
    items: list[Judgment]


class SearchBroaden(Model):
    titles: list[ShortText] = Field(min_length=1, max_length=5)
    lookback_days: int = Field(ge=7, le=90)
    reason: NoteText


class Narrative(Model):
    executive_summary: NoteText
    recommendations: list[NoteText] = Field(min_length=1, max_length=5)


class Salary(Model):
    currency: Annotated[str, StringConstraints(pattern=r'^[A-Z]{3}$')]
    period: Literal['hourly', 'monthly', 'annual']
    kind: Literal['Employer-disclosed', 'Estimated', 'Unspecified']
    minimum: float | None = Field(default=None, gt=0)
    maximum: float | None = Field(default=None, gt=0)

    @model_validator(mode='after')
    def ordered_bounds(self):
        if self.minimum is None and self.maximum is None:
            raise ValueError('A salary needs at least one amount')
        if self.minimum is not None and self.maximum is not None and self.maximum < self.minimum:
            raise ValueError('Salary maximum is below the minimum')
        return self


class Posting(Model):
    id: str
    title: str
    employer: str | None
    location: str | None
    country: Country
    url: HttpLink
    posted_at: date
    description: str
    salary: Salary | None = None
    retrieved_at: datetime | None = None


class Evidence(Model):
    id: str
    title: str
    employer: str | None
    location: str | None
    country: Country
    url: HttpLink
    posted_at: date
    relevance_quote: str
    skills: list[Classification]
    salary: Salary | None
    annual_minimum: float | None
    annual_maximum: float | None
    retrieved_at: datetime | None = None


class QueryResult(Model):
    title: str
    location: Market
    page: int
    api_total: int | None = None
    raw_count: int = 0
    error: str | None = None
    error_code: str | None = None
    http_attempts: int = 0
    cached: bool = False
    fetched_at: datetime | None = None


class Attempt(Model):
    number: int
    reason: str
    plan: SearchPlan
    from_date: date
    to_date: date
    queries: list[QueryResult]
    raw_count: int
    rejected_count: int
    duplicate_count: int


class RankedCount(Model):
    name: str
    count: int
    evidence_ids: list[str]


class Demand(Model):
    retrieved: int
    unique_valid: int
    assessed: int
    relevant: int
    posted_in_last_7_days: int
    posted_in_last_30_days: int
    by_week: list[RankedCount]
    employers: list[RankedCount]
    unique_employers: int
    employer_known_count: int
    title_variations: list[RankedCount]
    confidence: Confidence


class PayBand(Model):
    currency: str
    kind: Literal['Employer-disclosed', 'Estimated', 'Unspecified']
    count: int
    observed_min: float
    observed_max: float
    p25: float | None
    median: float | None
    p75: float | None
    recommended_band: tuple[float, float] | None
    incomplete_ranges: int
    evidence_ids: list[str]
    confidence: Confidence


class Compensation(Model):
    disclosed_count: int
    disclosure_pct: float | None
    estimated_count: int
    unspecified_count: int
    normalized_count: int
    groups: list[PayBand]
    confidence: Confidence


class SkillCount(RankedCount):
    kind: SkillKind
    percentage: float


class Skills(Model):
    coverage: int
    items: list[SkillCount]
    priority: list[str]
    confidence: Confidence


class Outlook(Model):
    classification: Literal['Favourable', 'Competitive', 'Hard to fill']
    explanation: str
    confidence: Confidence
    evidence_ids: list[str]
    limitations: list[str]


class ApiUsage(Model):
    local_requests_reserved: int
    run_requests_reserved: int
    run_limit: int
    local_limit: int
    local_remaining: int
    interview_reserve: int


def budget_limited(usage):
    return usage and (usage['local_remaining'] == 0 or usage['run_requests_reserved'] >= usage['run_limit'])


def coverage_reasons(demand, attempts, usage):
    queries = [query for attempt in attempts for query in attempt.queries]
    blocks = sum(query.error_code == 'budget_exhausted' and query.http_attempts == 0 for query in queries)
    failures = sum(query.error is not None and query.http_attempts > 0 for query in queries)
    reasons = []
    if failures:
        reasons.append(f'{failures} Adzuna {"request failed" if failures == 1 else "requests failed"} after applicable retries.')
    if blocks:
        reasons.append(f'The local budget blocked {blocks} {"query" if blocks == 1 else "queries"} before contacting Adzuna.')
    if demand.assessed < demand.unique_valid:
        reasons.append(f'{demand.unique_valid - demand.assessed} valid postings could not be assessed and were excluded from relevant-posting metrics.')
    if attempts and demand.relevant < attempts[-1].plan.target_postings:
        target = attempts[-1].plan.target_postings
        reasons.append(f'The search verified {demand.relevant} of the target {target} relevant postings.')
        if usage and usage['run_requests_reserved'] >= usage['run_limit']:
            reasons.append(f'The run reached the local Adzuna request limit of {usage["run_limit"]}.')
        elif usage and usage['local_remaining'] == 0:
            reasons.append('The local Adzuna budget for research runs was exhausted.')
    return reasons


class MarketBrief(Model):
    schema_version: Literal['1.0'] = '1.0'
    thread_id: str
    generated_at: datetime
    as_of: date
    status: Literal['completed', 'partial']
    source: Literal['Adzuna'] = 'Adzuna'
    source_url: Literal['https://www.adzuna.co.uk/'] = 'https://www.adzuna.co.uk/'
    request: HiringRequest
    executive_summary: str
    demand: Demand
    compensation: Compensation
    skills: Skills
    recommendations: list[str]
    outlook: Outlook
    overall_confidence: Confidence
    evidence: list[Evidence]
    valid_posting_ids: list[str]
    assessed_posting_ids: list[str]
    clarification: list[Answer]
    search_attempts: list[Attempt]
    assumptions: list[str]
    limitations: list[str]
    run_notes: list[str]
    api_usage: ApiUsage | None = None

    def completion_reasons(self):
        reasons = coverage_reasons(self.demand, self.search_attempts, self.api_usage.model_dump() if self.api_usage else None)
        return [*reasons, *(note for note in self.run_notes if note.startswith('Jobs-tool selection stopped.'))]

    @model_validator(mode='after')
    def verify_evidence(self):
        ids = {row.id for row in self.evidence}
        assessed = set(self.assessed_posting_ids)
        valid = set(self.valid_posting_ids)
        if not (len(ids) == len(self.evidence) == self.demand.relevant and ids <= assessed <= valid
                and len(assessed) == len(self.assessed_posting_ids) == self.demand.assessed
                and len(valid) == len(self.valid_posting_ids) == self.demand.unique_valid):
            raise ValueError('Posting counts must agree with their audit identifiers')
        if self.demand.retrieved != sum(item.raw_count for item in self.search_attempts):
            raise ValueError('Retrieved count must agree with the attempts')
        groups = [*self.demand.by_week, *self.demand.employers, *self.demand.title_variations, *self.compensation.groups, *self.skills.items]
        if any(group.count != len(group.evidence_ids) or group.count != len(set(group.evidence_ids))
               or not set(group.evidence_ids) <= ids for group in groups):
            raise ValueError('Metric evidence must agree with verified postings')
        if not set(self.outlook.evidence_ids) <= ids:
            raise ValueError('Outlook evidence must agree with verified postings')
        disclosed = sum(row.salary is not None and row.salary.kind == 'Employer-disclosed' for row in self.evidence)
        rate = round(100 * disclosed / len(ids), 1) if ids else None
        if self.compensation.disclosed_count != disclosed or self.compensation.disclosure_pct != rate:
            raise ValueError('Salary disclosure must agree with verified postings')
        if self.skills.coverage != sum(bool(row.skills) for row in self.evidence):
            raise ValueError('Skill coverage must agree with verified postings')
        if any(group.recommended_band is not None and (group.confidence == 'Low' or group.kind != 'Employer-disclosed')
               for group in self.compensation.groups):
            raise ValueError('Pay recommendations require sufficient employer-disclosed evidence')
        legacy = re.compile(r'\d+ jobs API requests failed after applicable retries\.|'
                            r'The research did not reach the relevant posting target\.|'
                            r'The local Adzuna request budget limited additional searches\.')
        if any(legacy.fullmatch(item) for item in self.limitations):
            retained = [item for item in self.limitations if not legacy.fullmatch(item)]
            self.limitations = list(dict.fromkeys([*retained, *self.completion_reasons()]))
        return self
