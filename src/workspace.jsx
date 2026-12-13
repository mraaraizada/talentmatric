import React, { useEffect, useRef, useState } from 'react'
import { Burst, Icon } from './icons.jsx'
import { countryNames, runStages, when } from './api.js'

export function HiringForm({ onSubmit, unavailable, retry, busy, error }) {
  function submit(event) {
    event.preventDefault()
    const fields = Object.fromEntries(new FormData(event.currentTarget))
    onSubmit({ role: fields.role.trim(), location: fields.location.trim(), preferences: fields.preferences.trim() })
  }

  return <form className="research-panel fields" onSubmit={submit}>
    <div className="field-pair">
      <label>Job role<input name="role" placeholder="Data Analyst" required minLength={2} maxLength={120} /></label>
      <label>Location<input name="location" placeholder="Bangalore" required minLength={2} maxLength={120} /></label>
    </div>
    <label>Hiring preferences <small>Optional</small><textarea name="preferences" placeholder="Seniority, work mode, sector, or other constraints" rows={3} maxLength={1000} /></label>
    {unavailable && <div className="connection-notice"><p>{unavailable}</p><button className="button filter" type="button" onClick={retry}>Check connection</button></div>}
    {error && <p className="error-message" role="alert">{error}</p>}
    <div className="form-actions"><button className="button button-dark" disabled={busy || Boolean(unavailable)} type="submit">{busy ? 'Starting research…' : 'Start research'} <Icon name="right" size={20} /></button></div>
  </form>
}

function PlanEditor({ pending, busy, onSubmit }) {
  const original = pending.plan
  const [markets, setMarkets] = useState(original.locations)
  function editMarket(index, update) {
    setMarkets(current => current.map((market, position) => position === index ? { ...market, ...update } : market))
  }
  function submit(event) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    const titles = form.get('titles').split('\n').map(value => value.trim()).filter(Boolean)
    if (!titles.length || titles.length > 5 || titles.some(title => title.length < 2 || title.length > 120)) {
      const input = event.currentTarget.elements.titles
      input.setCustomValidity('Enter one to five titles, each 2 to 120 characters long.')
      input.reportValidity()
      return
    }
    onSubmit({ plan: { titles, locations: markets.map(market => ({ ...market, location: market.location.trim() })),
      lookback_days: Number(form.get('lookback')), target_postings: Number(form.get('target')) } })
  }
  return <form className="fields" onSubmit={submit}>
    <p>Review the proposed search from <strong>{pending.from_date}</strong> through <strong>{pending.to_date}</strong>. Changing the lookback updates its start date.</p>
    <label>Job titles <small>One per line</small><textarea name="titles" defaultValue={original.titles.join('\n')} rows={3} required maxLength={604} onChange={event => event.currentTarget.setCustomValidity('')} /></label>
    {markets.map((market, index) => <div className="field-pair market-fields" key={index}>
      <label>Market {index + 1}<input value={market.location} required minLength={2} maxLength={120} onChange={event => editMarket(index, { location: event.target.value })} /></label>
      <label>Country<select value={market.country} onChange={event => editMarket(index, { country: event.target.value })}>
        {Object.entries(countryNames).map(([code, name]) => <option key={code} value={code}>{name}</option>)}
      </select></label>
    </div>)}
    <div className="form-actions">
      {markets.length < 2 ? <button type="button" className="button filter" onClick={() => setMarkets([...markets, { country: markets[0].country, location: '' }])}><Icon name="plus" size={15} /> Add market</button>
        : <button type="button" className="button filter" onClick={() => setMarkets(markets.slice(0, 1))}><Icon name="minus" size={15} /> Remove second market</button>}
    </div>
    <div className="field-pair">
      <label>Lookback in days<input type="number" name="lookback" required min={7} max={90} defaultValue={original.lookback_days} /></label>
      <label>Relevant posting target<input type="number" name="target" required min={10} max={400} defaultValue={original.target_postings} /></label>
    </div>
    <div className="form-actions"><button className="button button-dark" disabled={busy} type="submit">{busy ? 'Resuming…' : 'Approve and search'} <Icon name="right" size={20} /></button></div>
  </form>
}

export function RunPanel({ run, loading, onResume, onRetry, busy, error, retry }) {
  const pending = run?.status === 'waiting' ? run.pending : null
  const isActive = run && ['queued', 'running'].includes(run.status)
  const title = run ? runStages[run.stage] || run.status : loading ? 'Loading research…' : 'No active research'
  const timeline = run?.events.filter((event, index, all) => {
    if (event.status) return true
    if (event.stage === 'search' && (!run.attempts || all[index + 1]?.stage === 'plan')) return false
    return event.stage !== 'draft_plan' || !/could not assess|request assessment failed/i.test(run.error || '')
  }) ?? []

  function respond(event) {
    event.preventDefault()
    const answers = new FormData(event.currentTarget).getAll('answer').map(item => item.trim())
    onResume(pending.id, { answers })
  }

  return <article className="research-panel run-panel" aria-busy={isActive || loading || undefined}>
    <p className="eyebrow mono"><Burst size={15} /> Research progress</p>
    <h3 className="panel-heading" aria-live="polite">{title}</h3>
    {error && <div className="connection-notice"><p className="error-message" role="alert">{error}</p><button className="button filter" onClick={retry}>Refresh run</button></div>}
    {run ? <>
      <p className="run-scope"><strong>{run.request.role}</strong> · {run.request.location}</p>
      <dl className="run-counts"><div><dt>Search attempts</dt><dd>{run.attempts}</dd></div><div><dt>Retrieved</dt><dd>{run.retrieved}</dd></div><div><dt>Assessed</dt><dd>{run.assessed}</dd></div></dl>
      {isActive && <p className="activity-line"><span /> Research is running. You can return from history.</p>}
      {run.status === 'failed' && <p className="error-message" role="alert">{run.error}</p>}
      {run.status === 'partial' && run.completion_reasons?.length > 0 && <ul>{run.completion_reasons.map(reason => <li key={reason}>{reason}</li>)}</ul>}
      {run.retry && <>
        {Date.parse(run.retry.available_at) > Date.now() && <p>Retry after <time dateTime={run.retry.available_at}>{new Date(run.retry.available_at).toLocaleString()}</time>.</p>}
        <div className="form-actions"><button type="button" className="button button-acid" disabled={busy} onClick={onRetry}>
          {busy ? 'Resuming…' : run.retry.node === 'draft_plan' ? 'Retry search planning'
            : run.retry.node === 'reassess' ? 'Resume analysis' : 'Retry request assessment'}
        </button></div>
      </>}
      {run.report && <a className="button button-acid" href="#report">Open market brief <Icon name="down" size={19} /></a>}
      {pending?.kind === 'clarification' && <form className="fields pause-form" key={pending.id} onSubmit={respond}>
        <p>This thread is paused. Answer every question to continue, or return to it from history.</p>
        {pending.questions.map((question, index) => <label key={index}>{question}<textarea name="answer" required rows={2} maxLength={1200} /></label>)}
        <div className="form-actions"><button className="button button-dark" disabled={busy} type="submit">{busy ? 'Resuming…' : 'Send answers'} <Icon name="right" size={20} /></button></div>
      </form>}
      {pending?.kind === 'plan' && <div className="pause-form"><p>This thread is paused pending approval. You can return to it from history.</p><PlanEditor key={pending.id} pending={pending} busy={busy} onSubmit={value => onResume(pending.id, value)} /></div>}
      {timeline.length > 1 && <details className="timeline"><summary>Run timeline</summary><ol>{timeline.map((event, index) => <li key={index}>
        {runStages[event.stage] || 'Research updated'}{event.status === 'waiting' && ' · Waiting for your input'} <time dateTime={event.at}>{when(event.at, 'medium')}</time>
        {['assess_coverage', 'broaden', 'brief'].includes(event.stage) && event.assessed != null && <small> · {event.assessed} assessed across {event.attempts} {event.attempts === 1 ? 'search attempt' : 'search attempts'}</small>}
      </li>)}</ol></details>}
      <p className="thread-key mono">Thread {run.id}</p>
    </> : !loading && <p>Enter a role and location to begin, or return to a previous run from history.</p>}
  </article>
}

export function RunHistory({ history, active, onSelect, loading }) {
  const [filter, setFilter] = useState('All runs')
  const statuses = ['All runs', 'Awaiting input', 'Reports ready', 'In progress', 'Failed']
  const visible = history.filter(item => filter === 'All runs' || (
    filter === 'Awaiting input' ? item.status === 'waiting' : filter === 'Reports ready' ? ['completed', 'partial'].includes(item.status) :
      filter === 'In progress' ? ['queued', 'running'].includes(item.status) : item.status === 'failed'))
  return <section className="drops shell" id="history" aria-labelledby="history-heading">
    <div className="section-heading"><div><p className="eyebrow mono"><Burst size={15} /> This workspace</p><h2 className="glitch" id="history-heading">RESEARCH HISTORY</h2></div></div>
    <div className="filters" aria-label="Filter research history">{statuses.map(status => <button className={`button filter${filter === status ? ' button-acid' : ''}`} key={status} aria-pressed={filter === status} onClick={() => setFilter(status)}>{status}</button>)}</div>
    {visible.length ? <ul className="history-list">{visible.map(run => <li key={run.id}>
      <a className="button history-row" href="#research" aria-current={run.id === active ? 'true' : undefined} onClick={() => onSelect(run.id)}>
        <span><strong>{run.request.role}</strong><span>{run.request.location}</span></span>
        <span className="history-state"><span>{runStages[run.stage] || run.status}</span><time dateTime={run.updated_at}>{when(run.updated_at)}</time></span>
        <Icon name="right" size={21} />
      </a>
    </li>)}</ul> : <div className="research-panel"><p>{loading ? 'Loading research history…' : history.length ? 'No research runs match this filter.' : 'Your research runs will appear here.'}</p></div>}
  </section>
}

export function PreferencesDialog({ open, preferences, onClose, onSave, busy, error }) {
  const dialog = useRef(null)
  const title = useRef(null)
  useEffect(() => {
    if (open && !dialog.current.open) {
      dialog.current.showModal()
      title.current.focus()
    } else if (!open && dialog.current.open) dialog.current.close()
  }, [open])
  function submit(event) {
    event.preventDefault()
    const fields = new FormData(event.currentTarget)
    onSave({ require_approval: fields.has('approval'), default_target: Number(fields.get('target')), default_lookback: Number(fields.get('lookback')) })
  }
  return <dialog ref={dialog} className="store-dialog" aria-labelledby="preferences-heading" onCancel={event => { event.preventDefault(); onClose() }} onClick={event => { if (event.target === event.currentTarget) onClose() }}>
    {open && <div className="dialog-content">
      <header className="dialog-header"><h2 id="preferences-heading" ref={title} tabIndex={-1}>Preferences</h2><button className="button icon-button" type="button" onClick={onClose} aria-label="Close preferences"><Icon name="close" /></button></header>
      {preferences ? <form className="fields" onSubmit={submit}>
        <label>Default posting target<input name="target" type="number" min={10} max={400} required defaultValue={preferences.default_target} /></label>
        <label>Default lookback in days<input name="lookback" type="number" min={7} max={90} required defaultValue={preferences.default_lookback} /></label>
        <label className="checkbox-label"><input name="approval" type="checkbox" defaultChecked={preferences.require_approval} /> Review each search plan before collecting postings</label>
        {error && <p className="error-message" role="alert">{error}</p>}
        <button className="button button-dark dialog-cta" disabled={busy} type="submit">{busy ? 'Saving…' : 'Save preferences'} <Icon name="right" size={19} /></button>
      </form> : <p>Connect to the research server to view and edit preferences.</p>}
    </div>}
  </dialog>
}
