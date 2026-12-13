import re
from urllib.parse import quote

from .models import MarketBrief


def md(value):
    return re.sub(r'([\\`*_{}\[\]<>!|#])', r'\\\1', ' '.join(str(value).split()))


def money(value, currency):
    return f'{currency} {value:,.2f}' if value is not None else 'Unavailable'


def markdown(report: MarketBrief):
    demand, pay, skills, outlook = report.demand, report.compensation, report.skills, report.outlook
    lines = [f'# TalentMetric market brief — {md(report.request.role)}', '',
             f'{md(report.request.location)} · {report.as_of} · [The Adzuna API]({report.source_url}) · {report.status.title()}', '',
             f'Thread `{report.thread_id}` · Overall confidence **{report.overall_confidence}**', '',
             '## Executive summary', '', md(report.executive_summary), '', '## Demand and hiring activity', '',
             f'- Retrieved results including repeats: **{demand.retrieved}**', f'- Unique valid postings: **{demand.unique_valid}**',
             f'- Assessed postings: **{demand.assessed}**', f'- Verified relevant postings: **{demand.relevant}**',
             f'- Posted in the last 7 days: **{demand.posted_in_last_7_days}**',
             f'- Posted in the last 30 days: **{demand.posted_in_last_30_days}**',
             f'- Unique employers: **{demand.unique_employers}** across **{demand.employer_known_count}** postings identifying an employer',
             f'- Demand confidence: **{demand.confidence}**']
    for heading, rows in [('Posting weeks (Monday)', demand.by_week), ('Hiring employers', demand.employers[:15]),
                          ('Observed job titles', demand.title_variations[:20])]:
        lines += ['', f'### {heading}', '']
        lines += [f'- {md(row.name)} · {row.count} · {md(", ".join(row.evidence_ids))}' for row in rows] or ['No verified observations.']

    disclosure = f'{pay.disclosure_pct:g}%' if pay.disclosure_pct is not None else 'Unavailable'
    lines += ['', '## Compensation', '', f'Annual equivalents · Confidence **{pay.confidence}**', '',
              f'- Employer-disclosed: {pay.disclosed_count} of {demand.relevant} verified relevant postings ({disclosure})', f'- Estimated: {pay.estimated_count}',
              f'- Unspecified source: {pay.unspecified_count}', f'- Annualized pay records: {pay.normalized_count}', '']
    if not pay.groups:
        lines.append('No valid salary amounts were available.')
    elif not any(group.recommended_band for group in pay.groups):
        lines += ['The observed pay sample is too limited for a recommended salary band.', '']
    for group in pay.groups:
        band = group.recommended_band
        lines += [f'### {group.currency} · {group.kind}', '',
                  f'- Observed range: {money(group.observed_min, group.currency)} to {money(group.observed_max, group.currency)}',
                  f'- P25 / median / P75: {money(group.p25, group.currency)} / {money(group.median, group.currency)} / {money(group.p75, group.currency)}',
                  f'- Samples: {group.count} ({group.count - group.incomplete_ranges} complete ranges for percentile calculations) · {group.confidence} confidence',
                  f'- Recommended band: {money(band[0], group.currency) + " to " + money(band[1], group.currency) if band else "Unavailable"}',
                  f'- Evidence IDs: {md(", ".join(group.evidence_ids))}', '']
        if group.kind == 'Estimated':
            lines += ['[Adzuna Jobsworth](https://www.adzuna.co.uk/jobs/salary-predictor.html)', '']

    lines += ['## Skills', '', f'{skills.coverage} postings with verified skills · Confidence **{skills.confidence}**', '']
    lines += [f'- {md(item.name)} · {item.kind} · {item.count} ({item.percentage:g}%) · {md(", ".join(item.evidence_ids))}'
              for item in skills.items] or ['No explicit skills were verified in the available excerpts.']
    if skills.priority:
        lines += ['', f'Job description priorities: {md(", ".join(skills.priority))}.']
    lines += ['', '## Hiring recommendations', '', *[f'- {md(item)}' for item in report.recommendations], '',
              '## Hiring outlook', '', f'**{outlook.classification}** · {outlook.confidence} confidence', '', md(outlook.explanation), '',
              *[f'- {md(item)}' for item in outlook.limitations], '', f'Evidence IDs: {md(", ".join(outlook.evidence_ids)) or "Unavailable"}', '',
              '## Clarification', '']
    for answer in report.clarification:
        lines += [f'- **{md(answer.question)}** {md(answer.answer)}']
    if not report.clarification:
        lines.append('The agent proceeded without clarification.')

    lines += ['', '## Search attempts and coverage', '']
    for attempt in report.search_attempts:
        lines += [f'### Attempt {attempt.number}', '', md(attempt.reason), '',
                  f'{attempt.from_date} to {attempt.to_date} · Target {attempt.plan.target_postings} relevant postings', '',
                  f'Titles: {md(", ".join(attempt.plan.titles))}', '',
                  f'Markets: {md(", ".join(f"{item.location} ({item.country.upper()})" for item in attempt.plan.locations))}', '',
                  f'Retrieved {attempt.raw_count}, with {attempt.rejected_count} invalid results and {attempt.duplicate_count} duplicates before relevance assessment.', '']
        for query in attempt.queries:
            total = query.api_total if query.api_total is not None else 'Unavailable'
            lines.append(f'- {md(query.title)} in {md(query.location.location)} · page {query.page} · API-reported total {total} · returned {query.raw_count}'
                         + (f' · {md(query.error)}' if query.error else '')
                         + (f' · fetched {query.fetched_at.isoformat()}' if query.fetched_at else '')
                         + (' · reused cached response' if query.cached else f' · {query.http_attempts} HTTP attempts'))
        lines.append('')

    if budget := report.api_usage:
        lines += ['## Adzuna request budget', '',
                  f'- Run reservations: {budget.run_requests_reserved} of {budget.run_limit}',
                  f'- Local reservations: {budget.local_requests_reserved} of {budget.local_limit}',
                  f'- Local capacity remaining: {budget.local_remaining} · Held for interview: {budget.interview_reserve}',
                  '- These figures come from the application ledger. Provider account balances require a separate check.', '']

    for title, rows in [('Assumptions', report.assumptions), ('Limitations', report.limitations), ('Run notes', report.run_notes)]:
        lines += [f'## {title}', '', *([f'- {md(row)}' for row in rows] or ['No additional notes.']), '']

    lines += ['## Assessment coverage IDs', '',
              f'- Valid posting IDs: {md(", ".join(report.valid_posting_ids)) or "Unavailable"}',
              f'- Assessed posting IDs: {md(", ".join(report.assessed_posting_ids)) or "Unavailable"}', '',
              '## Posting evidence', '']
    for row in report.evidence:
        lines.append(f'- **{md(row.title)}** · {md(row.employer or "Employer unavailable")} · {md(row.location or row.country.upper())} '
                     f'· {row.posted_at} · {md(row.id)} · [Open posting]({quote(row.url, safe=":/?&=%#@+;,~.-_")})')
        lines.append(f'  - Relevance: {md(row.relevance_quote)}')
        if row.retrieved_at:
            lines.append(f'  - Retrieved {row.retrieved_at.isoformat()}')
        if row.salary:
            lines.append(f'  - Annual pay: {money(row.annual_minimum, row.salary.currency)} to {money(row.annual_maximum, row.salary.currency)} · {row.salary.kind}')
        for skill in row.skills:
            lines.append(f'  - {md(skill.name)}: {md(skill.quote)}')
    if not report.evidence:
        lines.append('No relevant posting evidence was verified.')
    return '\n'.join(lines) + '\n'
