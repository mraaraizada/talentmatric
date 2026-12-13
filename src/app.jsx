import React, { useEffect, useState } from 'react'
import { Burst, Icon } from './icons.jsx'
import { api, runStages } from './api.js'
import { HiringForm, PreferencesDialog, RunHistory, RunPanel } from './workspace.jsx'
import { ResearchReport } from './report.jsx'

const ticker = ['MARKET DEMAND', 'COMPENSATION', 'SKILLS INTELLIGENCE', 'POSTING EVIDENCE']
const running = new Set(['queued', 'running'])
const activeKey = 'talentmetric/active-run'

function rememberRun(id) {
  try { sessionStorage.setItem(activeKey, id) } catch { /* Research remains available from history. */ }
}

function rememberedRun() {
  try { return sessionStorage.getItem(activeKey) } catch { return null }
}

function Brand() {
  return <><Burst size={26} /><span>TALENTMETRIC</span></>
}

function Header({ onPreferences }) {
  const [menuOpen, setMenuOpen] = useState(false)
  return <header className="site-header">
    <a className="brand" href="#top" aria-label="TalentMetric home"><Brand /></a>
    <nav id="site-nav" className={`site-nav${menuOpen ? ' is-open' : ''}`} aria-label="Main navigation">
      {[['Research', '#research'], ['Report', '#report'], ['History', '#history']].map(([label, href]) =>
        <a key={href} className="nav-link" href={href} onClick={() => setMenuOpen(false)}>{label}</a>)}
    </nav>
    <div className="nav-actions">
      <button className="button button-acid nav-bag" aria-label="Preferences" onClick={() => { setMenuOpen(false); onPreferences() }}><Icon name="settings" size={18} /> <span>Preferences</span></button>
      <button className="button icon-button nav-toggle" aria-label={menuOpen ? 'Close menu' : 'Open menu'} aria-controls="site-nav" aria-expanded={menuOpen} onClick={() => setMenuOpen(!menuOpen)}><Icon name={menuOpen ? 'close' : 'menu'} size={20} /></button>
    </div>
  </header>
}

function Hero({ run }) {
  return <>
    <section className="hero shell" aria-labelledby="hero-heading">
      <div className="hero-copy">
        <p className="sticker mono"><span aria-hidden="true" /> AI-powered talent market scout</p>
        <h1 id="hero-heading" className="glitch"><span>SCOUT</span>{' '}<span className="hero-loud">SMARTER.</span></h1>
        <p className="hero-description"><strong>Evidence-driven hiring intelligence.</strong> Turn a role and location into a market brief drawn from real job postings.</p>
        <div className="hero-actions"><a className="button button-dark hero-button" href="#research">New market research <Icon name="diagonal" size={21} /></a><a className="button hero-secondary" href="#history">Research history <Icon name="down" size={18} /></a></div>
      </div>
      <figure className="hero-visual">
        <div className="hero-frame scout-frame">
          <div className="scout-content">
            <p className="mono"><Burst size={18} /> {run ? runStages[run.stage] || run.status : 'Research workflow'}</p>
            <div className="scout-steps">
              <div><Icon name="scope" /><span>{run ? 'Hiring request' : 'Define your scope'}</span>{run && <strong>{run.request.role}</strong>}</div>
              <div><Icon name="search" /><span>{run ? 'Live postings retrieved' : 'Search live postings'}</span>{run && <strong>{run.retrieved}</strong>}</div>
              <div><Icon name="brief" /><span>{run ? 'Verified relevant postings' : 'Review the evidence'}</span>{run?.report && <strong>{run.report.demand.relevant}</strong>}</div>
            </div>
          </div>
        </div>
        <figcaption className="hero-caption mono"><span />Talent market research workspace</figcaption>
        <div className="hero-stamp" aria-hidden="true"><Burst size={65} /><span>TM</span></div>
      </figure>
    </section>
    <div className="marquee" tabIndex={0} role="region" aria-label="Market demand, compensation, skills intelligence, and posting evidence">
      <div className="marquee-track" aria-hidden="true">{[0, 1].map(copy => <div className="marquee-group" key={copy}>{[...ticker, ...ticker].map((item, index) => <span key={index}>{item}<Burst size={22} /></span>)}</div>)}</div>
    </div>
  </>
}

function Footer({ onPreferences }) {
  return <footer id="about" className="footer">
    <div className="shell footer-inner">
      <div className="footer-main">
        <div className="footer-news"><p className="eyebrow mono"><Burst size={15} /> TalentMetric</p><h2 className="glitch">SCOUT THE MARKET.</h2><p>Evidence-driven hiring intelligence.</p></div>
        <div className="footer-links">
          <div><h3 className="mono">Workspace</h3><a href="#research">New research</a><a href="#history">Research history</a></div>
          <div><h3 className="mono">Reports</h3><a href="#report">Market evidence</a></div>
          <div><h3 className="mono">Settings</h3><button onClick={onPreferences}>Preferences</button></div>
        </div>
      </div>
      <div className="footer-bottom"><a className="brand" href="#top" aria-label="TalentMetric home"><Brand /></a><p className="mono">AI-powered talent market scout</p></div>
    </div>
  </footer>
}

export function App({ Cursor }) {
  const [checking, setChecking] = useState(true)
  const [connectionError, setConnectionError] = useState('')
  const [blockers, setBlockers] = useState([])
  const [preferences, setPreferences] = useState(null)
  const [history, setHistory] = useState([])
  const [activeId, setActiveId] = useState(null)
  const [run, setRun] = useState(null)
  const [refresh, setRefresh] = useState(0)
  const [loading, setLoading] = useState(false)
  const [startBusy, setStartBusy] = useState(false)
  const [startError, setStartError] = useState('')
  const [runBusy, setRunBusy] = useState(false)
  const [runError, setRunError] = useState('')
  const [preferencesOpen, setPreferencesOpen] = useState(false)
  const [preferencesBusy, setPreferencesBusy] = useState(false)
  const [preferencesError, setPreferencesError] = useState('')

  async function bootstrap() {
    setChecking(true)
    setConnectionError('')
    try {
      const session = await api('/session')
      setBlockers(session.blockers)
      setPreferences(session.preferences)
      setHistory(session.history)
      const saved = rememberedRun()
      setActiveId(current => current || (session.history.some(item => item.id === saved) ? saved : session.history[0]?.id ?? null))
    } catch (error) {
      setConnectionError(error.message)
    } finally {
      setChecking(false)
    }
  }

  useEffect(() => { bootstrap() }, [])

  useEffect(() => {
    if (!activeId) return
    const controller = new AbortController()
    let timer
    async function poll() {
      try {
        const result = await api(`/runs/${activeId}`, { signal: controller.signal })
        if (controller.signal.aborted) return
        setRun(result)
        setLoading(false)
        setRunError('')
        setHistory(current => [result, ...current.filter(item => item.id !== result.id)].sort((a, b) => b.created_at.localeCompare(a.created_at)))
        if (running.has(result.status)) timer = setTimeout(poll, 1100)
      } catch (error) {
        if (!controller.signal.aborted) {
          setLoading(false)
          setRunError(error.message)
        }
      }
    }
    poll()
    return () => { controller.abort(); clearTimeout(timer) }
  }, [activeId, refresh])

  function selectRun(id) {
    if (id !== activeId) {
      setRun(null)
      setLoading(true)
      setRunError('')
      setActiveId(id)
      rememberRun(id)
    }
  }

  async function start(request) {
    setStartBusy(true)
    setStartError('')
    try {
      const result = await api('/runs', { method: 'POST', body: request })
      setRun(result)
      setRunError('')
      setActiveId(result.id)
      rememberRun(result.id)
    } catch (error) {
      setStartError(error.message)
    } finally {
      setStartBusy(false)
    }
  }

  async function advanceRun(action, body) {
    setRunBusy(true)
    setRunError('')
    try {
      const result = await api(`/runs/${activeId}/${action}`, { method: 'POST', body })
      setRun(current => current?.id === result.id ? result : current)
      setRefresh(value => value + 1)
    } catch (error) {
      setRunError(error.message)
    } finally {
      setRunBusy(false)
    }
  }

  async function savePreferences(value) {
    setPreferencesBusy(true)
    setPreferencesError('')
    try {
      setPreferences(await api('/preferences', { method: 'PUT', body: value }))
      setPreferencesOpen(false)
    } catch (error) {
      setPreferencesError(error.message)
    } finally {
      setPreferencesBusy(false)
    }
  }

  function openPreferences() {
    setPreferencesError('')
    setPreferencesOpen(true)
  }

  return <div id="top">
    <Header onPreferences={openPreferences} />
    <main>
      <Hero run={run} />
      <section className="collections shell" id="research" aria-labelledby="research-heading">
        <div className="section-heading"><div><p className="eyebrow mono"><Burst size={15} /> Hiring request</p><h2 id="research-heading" className="glitch">NEW RESEARCH</h2></div><p className="section-aside">Adzuna posting evidence<br /> with a reviewable search plan.</p></div>
        <div className="research-grid">
          <HiringForm onSubmit={start} unavailable={connectionError || blockers.join(' ')} retry={bootstrap} busy={startBusy || checking} error={startError} />
          <RunPanel run={run} loading={loading} busy={runBusy} error={runError} retry={() => setRefresh(value => value + 1)}
            onResume={(id, response) => advanceRun('resume', { interrupt_id: id, response })} onRetry={() => advanceRun('retry')} />
        </div>
      </section>
      <ResearchReport key={run?.report?.thread_id ?? 'empty'} report={run?.report} />
      <RunHistory history={history} active={activeId} onSelect={selectRun} loading={checking} />
    </main>
    <Footer onPreferences={openPreferences} />
    <PreferencesDialog open={preferencesOpen} preferences={preferences} onClose={() => setPreferencesOpen(false)} onSave={savePreferences} busy={preferencesBusy} error={preferencesError} />
    <Cursor />
  </div>
}
