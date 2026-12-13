import math
import re
from collections import defaultdict
from datetime import timedelta

from .models import Compensation, Demand, Evidence, Outlook, PayBand, RankedCount, SkillCount, Skills
from .sources import normalized


FACTORS = {'annual': 1, 'monthly': 12, 'hourly': 2080}
ALIASES = {
    'Python': ('python',), 'SQL': ('sql', 'structured query language'), 'Microsoft Excel': ('excel', 'ms excel'),
    'Microsoft Power BI': ('power bi', 'powerbi'), 'Tableau': ('tableau',), 'JavaScript': ('javascript', 'js'),
    'TypeScript': ('typescript',), 'Node.js': ('node.js', 'nodejs', 'node js'),
    'Amazon Web Services': ('aws', 'amazon web services'), 'Google Cloud': ('gcp', 'google cloud'),
    'C++': ('c++', 'cpp'), 'C#': ('c#', 'c sharp'), '.NET': ('.net', 'dotnet'),
    'Machine learning': ('machine learning', 'ml'), 'Data visualization': ('data visualization', 'data visualisation'),
    'Communication': ('communication', 'communication skills', 'written communication', 'verbal communication'),
    'Stakeholder management': ('stakeholder management', 'stakeholder engagement'),
    'Problem solving': ('problem solving', 'problem-solving'), 'Project management': ('project management',),
}
PROFESSIONAL = {'Communication', 'Stakeholder management', 'Problem solving', 'Project management'}
OCCUPATION_SUFFIX = re.compile(r'\b(?:analyst|engineer|developer|manager|specialist|consultant|architect|designer|scientist|representative)$')


def exact_quote(quote, source):
    return bool(quote) and ' '.join(quote.casefold().split()) in ' '.join(source.casefold().split())


def verified_skills(skills, description, title=''):
    confirmed = {}
    for skill in skills:
        name = normalized(skill.name)
        if OCCUPATION_SUFFIX.search(name) and f' {name} ' in f' {normalized(title)} ':
            continue
        if not exact_quote(skill.quote, description):
            continue
        key = skill.name.casefold()
        canonical = next((name for name, aliases in ALIASES.items() if key in aliases or key == name.casefold()), skill.name)
        spellings = ALIASES.get(canonical, (key,))
        if not any(re.search(rf'(?<!\w){re.escape(item)}(?!\w)', skill.quote, re.IGNORECASE) for item in spellings):
            continue
        kind = ('Professional' if canonical in PROFESSIONAL else 'Technical') if canonical in ALIASES else skill.kind
        confirmed.setdefault(canonical.casefold(), skill.model_copy(update={'name': canonical, 'kind': kind}))
    return list(confirmed.values())


def role_conflict(requested_role, title):
    role, title = normalized(requested_role), normalized(title)
    return bool(re.search(r'\b(?:data|analytics|bi|insights) analyst\b', role)
                and not re.search(r'\b(?:sales|presales)\b', role)
                and re.search(r'\b(?:(?:sales|presales) (?:specialist|representative|engineer|consultant)|account executive)\b', title))


def evidence_for(posting, judgment, requested_role=''):
    source = f'{posting.title}\n{posting.description}'
    if not judgment.relevant or role_conflict(requested_role, posting.title) or not exact_quote(judgment.relevance_quote, source):
        return None
    salary = posting.salary
    factor = FACTORS[salary.period] if salary else 1
    minimum = salary.minimum * factor if salary and salary.minimum is not None else None
    maximum = salary.maximum * factor if salary and salary.maximum is not None else None
    if any(amount is not None and not math.isfinite(amount) for amount in (minimum, maximum)):
        salary, minimum, maximum = None, None, None
    return Evidence(
        **posting.model_dump(exclude={'description', 'salary'}), salary=salary,
        relevance_quote=judgment.relevance_quote, skills=verified_skills(judgment.skills, posting.description, posting.title),
        annual_minimum=minimum, annual_maximum=maximum,
    )


def percentage(part, whole):
    return round(100 * part / whole, 1) if whole else None


def ranked(evidence, key, label):
    groups = defaultdict(list)
    names = {}
    for item in evidence:
        value = key(item)
        if value:
            groups[value].append(item.id)
            names.setdefault(value, label(item))
    return sorted((RankedCount(name=names[key], count=len(ids), evidence_ids=ids) for key, ids in groups.items()),
                  key=lambda item: (-item.count, item.name.casefold()))


def measure_demand(as_of, evidence, assessed, postings, attempts):
    total = len(evidence)
    recent = lambda days: sum(0 <= (as_of - row.posted_at).days < days for row in evidence)
    employers = ranked(evidence, lambda row: normalized(row.employer), lambda row: row.employer)
    titles = ranked(evidence, lambda row: normalized(row.title), lambda row: row.title)
    weeks = ranked(evidence, lambda row: row.posted_at - timedelta(days=row.posted_at.weekday()),
                   lambda row: (row.posted_at - timedelta(days=row.posted_at.weekday())).isoformat())
    coverage = assessed / len(postings) if postings else 0
    successful_scopes = {(query.title.casefold(), query.location.country, query.location.location.casefold())
                         for attempt in attempts for query in attempt.queries if query.error is None}
    confidence = 'High' if total >= 100 and coverage >= .9 and len(successful_scopes) >= 2 else (
        'Medium' if total >= 25 and coverage >= .75 else 'Low')
    return Demand(
        retrieved=sum(attempt.raw_count for attempt in attempts), unique_valid=len(postings), assessed=assessed,
        relevant=total, posted_in_last_7_days=recent(7), posted_in_last_30_days=recent(30),
        by_week=sorted(weeks, key=lambda week: week.name), employers=employers, unique_employers=len(employers),
        employer_known_count=sum(employer.count for employer in employers), title_variations=titles, confidence=confidence,
    )


def percentile(values, quantile):
    sample = sorted(values)
    index = (len(sample) - 1) * quantile
    lower = math.floor(index)
    upper = math.ceil(index)
    return round(sample[lower] * (1 - (index - lower)) + sample[upper] * (index - lower), 2)


def measure_compensation(evidence):
    groups = defaultdict(list)
    for item in evidence:
        if item.salary:
            groups[item.salary.currency, item.salary.kind].append(item)
    bands = []
    for (currency, kind), rows in sorted(groups.items()):
        endpoints = [amount for item in rows for amount in (item.annual_minimum, item.annual_maximum) if amount is not None]
        midpoints = [(item.annual_minimum / 2 + item.annual_maximum / 2)
                     for item in rows if item.annual_minimum is not None and item.annual_maximum is not None]
        complete = len(midpoints)
        disclosure = len(rows) / len(evidence)
        tail_ratio = percentile(midpoints, .75) / percentile(midpoints, .25) if complete and percentile(midpoints, .25) else math.inf
        if kind != 'Employer-disclosed' or complete < 10 or disclosure < .15 or tail_ratio > 4:
            confidence = 'Low'
        else:
            confidence = 'High' if complete >= 40 and disclosure >= .4 and tail_ratio <= 2 else 'Medium'
        p25 = percentile(midpoints, .25) if complete else None
        median = percentile(midpoints, .5) if complete else None
        p75 = percentile(midpoints, .75) if complete else None
        bands.append(PayBand(
            currency=currency, kind=kind, count=len(rows), observed_min=min(endpoints), observed_max=max(endpoints),
            p25=p25, median=median, p75=p75, recommended_band=(p25, p75) if confidence != 'Low' else None,
            incomplete_ranges=len(rows) - complete, confidence=confidence, evidence_ids=[item.id for item in rows],
        ))
    count = lambda kind: sum(band.count for band in bands if band.kind == kind)
    disclosed = count('Employer-disclosed')
    confidence_order = ['Low', 'Medium', 'High']
    return Compensation(
        disclosed_count=disclosed, disclosure_pct=percentage(disclosed, len(evidence)), estimated_count=count('Estimated'),
        unspecified_count=count('Unspecified'), normalized_count=sum(band.count for band in bands), groups=bands,
        confidence=max((band.confidence for band in bands), key=confidence_order.index, default='Low'),
    )


def measure_skills(evidence):
    groups = defaultdict(list)
    names = {}
    kinds = defaultdict(list)
    for item in evidence:
        for skill in item.skills:
            key = skill.name.casefold()
            groups[key].append(item.id)
            names.setdefault(key, skill.name)
            kinds[key].append(skill.kind)
    items = sorted((SkillCount(
        name=names[key], kind='Technical' if kinds[key].count('Technical') >= kinds[key].count('Professional') else 'Professional',
        count=len(ids), percentage=percentage(len(ids), len(evidence)), evidence_ids=ids,
    ) for key, ids in groups.items()), key=lambda item: (-item.count, item.name.casefold()))
    covered = sum(bool(row.skills) for row in evidence)
    confidence = 'High' if covered >= 60 and covered / len(evidence) >= .75 else (
        'Medium' if covered >= 20 and covered / len(evidence) >= .5 else 'Low')
    priority = [item.name for item in items if item.count >= 3 and item.percentage >= 15][:6]
    return Skills(coverage=covered, items=items, priority=priority, confidence=confidence)


def measure_outlook(as_of, demand, skills, evidence):
    common_technical = {item.name.casefold() for item in skills.items if item.kind == 'Technical' and item.percentage >= 25}
    complex_roles = [row.id for row in evidence if len({s.name.casefold() for s in row.skills} & common_technical) >= 3]
    fresh = [row.id for row in evidence if 0 <= (as_of - row.posted_at).days < 7]
    if demand.confidence == 'Low' or demand.relevant < 30:
        label, confidence = 'Competitive', 'Low'
        detail = 'Use Competitive as a planning baseline because the sample is too limited for a stronger assessment.'
        support = [row.id for row in evidence]
    elif len(complex_roles) / demand.relevant >= .35 and len(fresh) / demand.relevant >= .4 and demand.unique_employers >= 10:
        label, confidence = 'Hard to fill', 'Medium'
        detail = 'Many recent advertisements and recurring combinations of technical requirements indicate a demanding search. Validate the candidate pool before setting hiring targets.'
        support = list(dict.fromkeys(complex_roles + fresh))
    elif len(fresh) / demand.relevant < .25 and len(complex_roles) / demand.relevant < .2:
        label, confidence = 'Favourable', 'Medium'
        detail = 'Recent posting activity and simultaneous technical requirements are lighter within this sample, suggesting a less demanding outreach plan.'
        support = [row.id for row in evidence]
    else:
        label, confidence = 'Competitive', 'Medium'
        detail = 'Posting activity and the observed mix of technical requirements support a measured recruiting plan.'
        support = [row.id for row in evidence]
    return Outlook(classification=label, confidence=confidence, explanation=detail, evidence_ids=support,
                   limitations=['Job adverts show hiring activity and advertised requirements. Candidate supply, applicant conversion, and time to fill require separate evidence.'])
