import React, { useEffect, useRef, useState } from 'react'
import { Burst, Icon } from './icons.jsx'

const tabs = ['Overview', 'Compensation', 'Skills', 'Employers', 'Evidence', 'Market brief']
const amount = (value, currency) => value == null ? 'Unavailable' : new Intl.NumberFormat(undefined, { style: 'currency', currency, maximumFractionDigits: 2 }).format(value)
const percent = value => value == null ? 'Unavailable' : `${value}%`
const metric = (label, value) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>
const adzunaUrl = 'https://www.adzuna.co.uk/'

function Jobsworth() {
  return <a className="provider-attribution" href={`${adzunaUrl}jobs/salary-predictor.html`} title="Salary estimate powered by Adzuna Jobsworth" target="_blank" rel="noreferrer"><Icon name="brief" size={20} /> Adzuna Jobsworth</a>
}

function CountList({ items, name, onExplore, empty }) {
  if (!items.length) return <p>{empty}</p>
  const max = Math.max(...items.map(item => item.count))
  return <ul className="count-list" aria-label={name}>{items.map(item => <li key={item.name}>
    <div><span>{item.name}{item.kind ? <small>{item.kind}</small> : null}</span><span>{item.count}{item.percentage == null ? '' : ` · ${item.percentage}%`}</span></div>
    <meter min={0} max={max} value={item.count} aria-label={`${item.name}: ${item.count} postings`} />
    <button type="button" className="button filter" onClick={() => onExplore(item.evidence_ids, item.name)} aria-label={`View evidence for ${item.name}`}>Evidence <Icon name="right" size={14} /></button>
  </li>)}</ul>
}

function Overview({ report, onExplore }) {
  const { demand, outlook } = report
  return <div className="report-stack">
    <dl className="run-counts report-counts">
      {metric('API results retrieved', demand.retrieved)}{metric('Unique valid', demand.unique_valid)}{metric('Assessed', demand.assessed)}
      {metric('Verified relevant', demand.relevant)}{metric('Last 7 days', demand.posted_in_last_7_days)}{metric('Last 30 days', demand.posted_in_last_30_days)}
    </dl>
    <div className="report-columns">
      <div><h3>Posting activity by week</h3><p>Weeks begin on Monday. Demand confidence {demand.confidence}.</p><CountList items={demand.by_week} name="Posting activity by week" onExplore={onExplore} empty="No verified posting activity." /></div>
      <div><h3>Observed job titles</h3><CountList items={demand.title_variations.slice(0, 10)} name="Observed job titles" onExplore={onExplore} empty="No titles were verified." /></div>
    </div>
    <div className="outlook-note"><strong>{outlook.classification} · {outlook.confidence} confidence</strong><p>{outlook.explanation}</p><p>{outlook.limitations.join(' ')}</p>
      {outlook.evidence_ids.length > 0 && <button className="button filter" onClick={() => onExplore(outlook.evidence_ids, 'Hiring outlook')}>View supporting postings</button>}</div>
  </div>
}

function Compensation({ pay, onExplore }) {
  return <div className="report-stack">
    <dl className="run-counts report-counts">
      {metric('Disclosed pay', pay.disclosed_count)}{metric('Disclosure rate', percent(pay.disclosure_pct))}{metric('Estimated pay', pay.estimated_count)}
      {metric('Unspecified source', pay.unspecified_count)}{metric('Confidence', pay.confidence)}
    </dl>
    <p>Disclosure uses verified relevant postings as the denominator. Figures use annual equivalents. Percentiles describe complete pay-range midpoints within each currency and source.</p>
    {pay.groups.length > 0 && !pay.groups.some(row => row.recommended_band) && <p>The observed pay sample is too limited for a recommended salary band.</p>}
    {pay.groups.length ? <div className="table-scroll"><table><thead><tr><th scope="col">Currency and source</th><th scope="col">Observed range</th><th scope="col">P25 / median / P75</th><th scope="col">Recommended band</th><th scope="col">Evidence</th></tr></thead>
      <tbody>{pay.groups.map(row => <tr key={`${row.currency}-${row.kind}`}>
        <th scope="row">{row.currency} · {row.kind}<small>{row.confidence} confidence · {row.count - row.incomplete_ranges} complete ranges</small>{row.kind === 'Estimated' && <Jobsworth />}</th>
        <td>{amount(row.observed_min, row.currency)} to {amount(row.observed_max, row.currency)}</td>
        <td>{[row.p25, row.median, row.p75].map(value => amount(value, row.currency)).join(' / ')}</td>
        <td>{row.recommended_band ? row.recommended_band.map(value => amount(value, row.currency)).join(' to ') : 'Insufficient evidence'}</td>
        <td><button className="button filter" onClick={() => onExplore(row.evidence_ids, `${row.currency} ${row.kind}`)}>{row.count} postings</button></td>
      </tr>)}</tbody></table></div> : <p>No reliable salary amounts were available in verified postings.</p>}
  </div>
}

function Skills({ skills, onExplore }) {
  const [kind, setKind] = useState('All skills')
  const kinds = ['All skills', 'Technical', 'Professional']
  const visible = skills.items.filter(item => kind === 'All skills' || item.kind === kind)
  return <div className="report-stack"><p>{skills.coverage} postings with verified skills · {skills.confidence} confidence</p>
    {skills.priority.length > 0 && <p><strong>Job description priorities</strong> {skills.priority.join(', ')}</p>}
    <div className="filters" aria-label="Filter skills">{kinds.map(item => <button className={`button filter${item === kind ? ' button-acid' : ''}`} key={item} aria-pressed={item === kind} onClick={() => setKind(item)}>{item}</button>)}</div>
    <CountList items={visible} name="Verified skills" onExplore={onExplore} empty="No verified skills match this filter." />
  </div>
}

function EvidenceExplorer({ evidence, selection, onClear }) {
  const [query, setQuery] = useState('')
  const [salaryOnly, setSalaryOnly] = useState(false)
  const [edges, setEdges] = useState({ start: true, end: true })
  const strip = useRef(null)
  const selected = selection && new Set(selection.ids)
  const visible = evidence.filter(row => (!selected || selected.has(row.id)) && (!salaryOnly || row.salary) &&
    [row.title, row.employer, row.location, ...row.skills.map(skill => skill.name)].join(' ').toLowerCase().includes(query.trim().toLowerCase()))

  useEffect(() => {
    const element = strip.current
    if (!element) return
    function measure() {
      setEdges({ start: element.scrollLeft < 2, end: element.scrollWidth - element.clientWidth - element.scrollLeft < 2 })
    }
    element.scrollTo({ left: 0 })
    measure()
    const observer = new ResizeObserver(measure)
    observer.observe(element)
    element.addEventListener('scroll', measure, { passive: true })
    return () => { observer.disconnect(); element.removeEventListener('scroll', measure) }
  }, [query, salaryOnly, selection, evidence])

  function move(direction) {
    const element = strip.current
    element?.scrollBy({ left: direction * (element.firstElementChild.offsetWidth + 22), behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'instant' : 'smooth' })
  }

  return <div className="report-stack">
    <div className="field-pair evidence-toolbar">
      <label>Search evidence<input type="search" value={query} onChange={event => setQuery(event.target.value)} placeholder="Title, employer, location, or skill" /></label>
      <label className="checkbox-label"><input type="checkbox" checked={salaryOnly} onChange={event => setSalaryOnly(event.target.checked)} /> Postings with pay data</label>
    </div>
    {selection && <div className="form-actions"><p>Showing evidence for <strong>{selection.label}</strong>.</p><button className="button filter" onClick={onClear}>Clear evidence filter</button></div>}
    <div className="evidence-count"><p role="status">{visible.length} of {evidence.length} verified postings</p>
      {visible.length > 0 && <div className="carousel-actions"><button className="button icon-button" disabled={edges.start} aria-label="Previous postings" onClick={() => move(-1)}><Icon name="left" /></button><button className="button button-acid icon-button" disabled={edges.end} aria-label="Next postings" onClick={() => move(1)}><Icon name="right" /></button></div>}
    </div>
    {visible.length ? <ul className="product-strip" ref={strip} aria-label="Verified posting evidence">
      {visible.map(row => <li className="product" key={row.id}>
        <article className="product-card evidence-card">
          <p className="mono"><time dateTime={row.posted_at}>{row.posted_at}</time></p><h4>{row.title}</h4><p>{row.employer || 'Employer unavailable'} · {row.location || row.country.toUpperCase()}</p>
          <a className="provider-attribution" href={adzunaUrl} target="_blank" rel="noreferrer">Adzuna</a>
          {row.retrieved_at && <small>Retrieved <time dateTime={row.retrieved_at}>{new Date(row.retrieved_at).toLocaleString()}</time></small>}
          <blockquote>{row.relevance_quote}</blockquote>
          {row.salary && <p><strong>{row.salary.kind}</strong> · {amount(row.annual_minimum ?? row.annual_maximum, row.salary.currency)}{row.annual_minimum != null && row.annual_maximum != null && row.annual_maximum !== row.annual_minimum ? ` to ${amount(row.annual_maximum, row.salary.currency)}` : ''} annual equivalent</p>}
          {row.salary?.kind === 'Estimated' && <Jobsworth />}
          {row.skills.length > 0 && <details><summary>Verified skills</summary><ul>{row.skills.map(skill => <li key={skill.name}><strong>{skill.name}</strong> · {skill.quote}</li>)}</ul></details>}
          <a className="button filter" href={row.url} target="_blank" rel="noreferrer">Open posting <Icon name="diagonal" size={15} /></a>
        </article>
      </li>)}
    </ul> : <p>{evidence.length ? 'No postings match these filters.' : 'This run has no verified postings.'}</p>}
  </div>
}

function Brief({ report }) {
  return <div className="report-stack">
    <div><h3>Executive summary</h3><p>{report.executive_summary}</p></div>
    <div><h3>Hiring recommendations</h3><ul>{report.recommendations.map(item => <li key={item}>{item}</li>)}</ul></div>
    <div><h3>Clarification</h3>{report.clarification.length ? <dl className="clarification-list">{report.clarification.map(item => <div key={item.question}><dt>{item.question}</dt><dd>{item.answer}</dd></div>)}</dl> : <p>The agent proceeded without clarification.</p>}</div>
    <div><h3>Search scope and coverage</h3><p>Provider totals describe each API query. The figures can overlap across titles, markets, or pages.</p>
      {report.search_attempts.map(attempt => <details className="timeline" key={attempt.number}>
        <summary>Attempt {attempt.number} · {attempt.from_date} to {attempt.to_date} · {attempt.raw_count} retrieved</summary>
        <p>{attempt.reason}</p><p>{attempt.plan.titles.join(', ')} in {attempt.plan.locations.map(market => market.location).join(', ')}. Target {attempt.plan.target_postings}. {attempt.rejected_count} invalid results and {attempt.duplicate_count} duplicates before relevance assessment.</p>
        {attempt.queries.length ? <ul>{attempt.queries.map((row, index) => <li key={index}>{row.title} · {row.location.location} · page {row.page} · API total {row.api_total ?? 'unavailable'} · retrieved {row.raw_count}{row.error && ` · ${row.error}`}{row.cached ? ' · reused cached response' : ` · ${row.http_attempts} outbound ${row.http_attempts === 1 ? 'request' : 'requests'}`}</li>)}</ul> : <p>No jobs API calls were made in this attempt.</p>}
      </details>)}
    </div>
    {report.api_usage && <div><h3>Adzuna request usage</h3><p>{report.api_usage.run_requests_reserved} of {report.api_usage.run_limit} requests reserved by this run. {report.api_usage.local_remaining} remain in the local budget as of completion. Check the provider dashboard for the account balance.</p></div>}
    {[['Assumptions', report.assumptions], ['Limitations', report.limitations], ['Run notes', report.run_notes]].filter(([, items]) => items.length).map(([heading, items]) => <div key={heading}><h3>{heading}</h3><ul>{items.map((item, index) => <li key={index}>{item}</li>)}</ul></div>)}
  </div>
}

export function ResearchReport({ report }) {
  const [tab, setTab] = useState('Overview')
  const [selection, setSelection] = useState(null)

  function explore(ids, label) {
    setSelection({ ids, label })
    setTab('Evidence')
    requestAnimationFrame(() => document.getElementById('report-tabs')?.scrollIntoView({ block: 'start' }))
  }

  return <section id="report" className="collections shell" aria-labelledby="report-heading">
    <div className="section-heading"><div><p className="eyebrow mono"><Burst size={15} /> Market intelligence</p><h2 className="glitch" id="report-heading">RESEARCH REPORT</h2></div></div>
    {!report ? <div className="research-panel"><p>A completed or partial research run will appear here. Open a past report from research history.</p></div> : <>
      <div className="bento report-bento">
        <a className="category category-feature" href="#report-tabs" onClick={() => { setSelection(null); setTab('Overview') }}>
          <div className="category-copy"><p className="mono">{report.status === 'partial' ? 'Partial results' : 'Research complete'} · {report.as_of}</p><h3>{report.request.role}</h3><p>{report.request.location} · {report.demand.relevant} verified postings</p></div><span className="category-arrow"><Icon name="diagonal" /></span>
        </a>
        <a className="category category-layers" href="#report-tabs" onClick={() => setTab('Compensation')}><div className="category-copy"><p className="mono">{percent(report.compensation.disclosure_pct)}{report.compensation.disclosure_pct != null ? ' disclosure' : ''}</p><h3>COMPENSATION</h3></div><span className="category-arrow"><Icon name="diagonal" /></span></a>
        <a className="category category-accessories" href="#report-tabs" onClick={() => setTab('Skills')}><div className="category-copy"><p className="mono">{report.skills.coverage} postings with verified skills</p><h3>SKILLS</h3></div><span className="category-arrow"><Icon name="diagonal" /></span></a>
      </div>
      <div id="report-tabs" className="report-controls">
        <div className="filters" aria-label="Report sections">{tabs.map(item => <button className={`button filter${item === tab ? ' button-acid' : ''}`} key={item} aria-pressed={item === tab} onClick={() => { setTab(item); setSelection(null) }}>{item}</button>)}</div>
        <div className="form-actions"><a className="button filter" href={`/api/runs/${report.thread_id}/report.json`} download>JSON <Icon name="down" size={15} /></a><a className="button filter" href={`/api/runs/${report.thread_id}/report.md`} download>Markdown <Icon name="down" size={15} /></a></div>
      </div>
      <p className="report-source">Data source <a href={report.source_url ?? adzunaUrl} target="_blank" rel="noreferrer">The Adzuna API</a></p>
      <article className="research-panel report-content" aria-label={tab}>
        {tab === 'Overview' && <Overview report={report} onExplore={explore} />}
        {tab === 'Compensation' && <Compensation pay={report.compensation} onExplore={explore} />}
        {tab === 'Skills' && <Skills skills={report.skills} onExplore={explore} />}
        {tab === 'Employers' && <div className="report-stack"><p>{report.demand.unique_employers} unique employers across {report.demand.employer_known_count} postings identifying an employer.</p><CountList items={report.demand.employers} name="Hiring employers" onExplore={explore} empty="No employers were identified in verified postings." /></div>}
        {tab === 'Evidence' && <EvidenceExplorer key={selection?.label || 'all'} evidence={report.evidence} selection={selection} onClear={() => setSelection(null)} />}
        {tab === 'Market brief' && <Brief report={report} />}
      </article>
    </>}
  </section>
}
