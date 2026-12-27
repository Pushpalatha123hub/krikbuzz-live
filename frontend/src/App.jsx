import { useEffect, useState, useRef } from 'react'
import { api, getAuth, setAuth } from './api'
import { useMatchSocket } from './useMatchSocket'

const ballLabel = b => (b.is_wicket ? 'W' : b.extra_type === 'wide' ? 'wd' : b.extra_type === 'noball' ? 'nb' : b.runs_bat === 0 ? '•' : String(b.runs_bat))
const ballClass = b => (b.is_wicket ? 'wkt' : b.extra_type ? 'ext' : b.runs_bat === 6 ? 'six' : b.runs_bat === 4 ? 'four' : b.runs_bat === 0 ? 'dot' : 'run')
const Err = ({ msg, onRetry }) => (<div className="state err" role="alert">{msg}{onRetry && <button onClick={onRetry}>Try again</button>}</div>)

function Auth({ onAuth }) {
  const [mode, setMode] = useState('login'), [f, setF] = useState({ name: '', email: '', password: '' })
  const [err, setErr] = useState(''), [busy, setBusy] = useState(false)
  const set = k => e => setF({ ...f, [k]: e.target.value })
  const submit = async e => {
    e.preventDefault(); setBusy(true); setErr('')
    try { const r = await api('/auth/' + mode, { method: 'POST', body: mode === 'login' ? { email: f.email, password: f.password } : f }); setAuth(r); onAuth(r) }
    catch (x) { setErr(x.message) } finally { setBusy(false) }
  }
  return (
    <main className="auth">
      <h1>Krikbuzz <span>Live</span></h1>
      <p className="muted">Every ball, the second it happens.</p>
      <form onSubmit={submit}>
        {mode === 'signup' && <label>Your name<input required value={f.name} onChange={set('name')} autoComplete="name" /></label>}
        <label>Email<input required type="email" value={f.email} onChange={set('email')} autoComplete="email" /></label>
        <label>Password (6+ characters)<input required minLength={6} type="password" value={f.password} onChange={set('password')} autoComplete={mode === 'login' ? 'current-password' : 'new-password'} /></label>
        {err && <div className="state err" role="alert">{err}</div>}
        <button className="primary" disabled={busy}>{busy ? 'Please wait…' : mode === 'login' ? 'Log in' : 'Create account'}</button>
      </form>
      <button className="link" onClick={() => { setMode(mode === 'login' ? 'signup' : 'login'); setErr('') }}>
        {mode === 'login' ? 'New here? Create an account' : 'Have an account? Log in'}</button>
    </main>)
}

function Scoreboard({ score, status, balls }) {
  if (!score || !score.innings) return <section className="score"><p className="waiting">Waiting for the first ball…</p></section>
  const rr = score.legal ? (score.runs / (score.legal / 6)).toFixed(2) : '0.00'
  const last = balls[0]
  const thisOver = last ? balls.filter(b => b.cycle === last.cycle && b.innings === last.innings && b.over_no === last.over_no).reverse() : []
  const empty = Math.max(0, 6 - thisOver.filter(b => b.is_legal).length)
  return (
    <section className="score" aria-label="Scoreboard">
      <div className="scorebar">
        <div><h1>{score.innings === 2 ? 'Australia' : 'India'}</h1><div>Run rate {rr}</div></div>
        <div className="big" aria-live="polite" aria-atomic="true">{score.runs}/{score.wickets}</div>
        <div className="ov">{Math.floor(score.legal / 6)}.{score.legal % 6} ov
          <span className={'badge ' + status}>{status === 'live' ? 'Live' : status === 'reconnecting' ? 'Reconnecting…' : 'Connecting…'}</span></div>
      </div>
      <ol className="chips" aria-label="This over">
        {thisOver.map(b => <li key={b.seq} className={'chip ' + ballClass(b)}>{ballLabel(b)}</li>)}
        {Array.from({ length: empty }, (_, i) => <li key={'e' + i} className="chip empty" aria-hidden="true" />)}
      </ol>
    </section>)
}

function Feed({ balls }) {
  if (!balls.length) return <div className="state">No balls yet. The next delivery will appear here.</div>
  return (
    <ul className="feed">{balls.map(b => (
      <li key={b.seq} className={'ball ' + ballClass(b)}>
        <span className={'chip ' + ballClass(b)}>{ballLabel(b)}</span>
        <div><b>{b.over_no - 1}.{b.ball_in_over}</b> {b.bowler} to {b.batter}
          <div className="muted">{b.commentary || <em>Commentator is thinking…</em>}</div></div>
      </li>))}</ul>)
}

function Predict({ next }) {
  const [msg, setMsg] = useState(null), [mine, setMine] = useState([]), [busy, setBusy] = useState(false)
  const load = () => api('/matches/demo/predictions/me').then(r => setMine(r.predictions)).catch(() => {})
  useEffect(() => { load() }, [next?.over, next?.innings])
  const chosen = mine.find(p => next && p.cycle === next.cycle && p.innings === next.innings && p.over === next.over)?.bucket
  const pick = async bucket => {
    setBusy(true); setMsg(null)
    try { await api('/matches/demo/predictions', { method: 'POST', body: { innings: next.innings, over: next.over, bucket } }); setMsg({ ok: `Locked in ${bucket} runs for over ${next.over}.` }); load() }
    catch (e) { setMsg({ err: e.message }) } finally { setBusy(false) }
  }
  if (!next) return <div className="state">Loading…</div>
  return (
    <section className="predict" aria-label="Predict the next over">
      <h2>Runs in over {next.over}?</h2>
            <div className="buckets">{['0-5', '6-10', '11+'].map(b => <button key={b} disabled={busy || !!chosen} aria-pressed={chosen === b} onClick={() => pick(b)}>{b}</button>)}</div>
      {msg?.ok && <div className="state ok" role="status">{msg.ok}</div>}
      {msg?.err && <div className="state err" role="alert">{msg.err}</div>}
    </section>)
}

function MyPicks({ next, tick }) {
  const [mine, setMine] = useState(null)
  useEffect(() => { api('/matches/demo/predictions/me').then(r => setMine(r.predictions)).catch(() => setMine([])) }, [next?.over, next?.innings, tick])
  if (!mine) return <div className="skeleton" aria-busy="true" />
  return (
    <div>
      <h2>Your predictions</h2>
      <p className="muted">Picks lock when the over starts. 10 points for the right range, 3 for the one next to it.</p>
      {mine.length ? <ul className="plain">{mine.map((p, i) => <li key={i}>Over {p.over}, innings {p.innings}: <b>{p.bucket}</b>. {p.scored ? `${p.points} points` : 'Waiting for the over to finish.'}</li>)}</ul>
        : <div className="state">No predictions yet. Pick a range for the next over.</div>}
    </div>)
}

function Leaderboard({ tick }) {
  const [rows, setRows] = useState(null), [err, setErr] = useState(null)
  const load = () => { setErr(null); api('/matches/demo/leaderboard').then(r => setRows(r.leaderboard)).catch(e => setErr(e.message)) }
  useEffect(load, [tick])
  if (err) return <Err msg={err} onRetry={load} />
  if (!rows) return <div className="skeleton" aria-busy="true" />
  if (!rows.length) return <div className="state">No scores yet. Make a prediction and finish an over to get on the board.</div>
  return <ol className="board">{rows.map(r => <li key={r.rank}><span>{r.rank}</span><b>{r.name}</b><span className="muted">{r.predictions} picks</span><strong>{r.points} pts</strong></li>)}</ol>
}

function Chat({ chat }) {
  const [text, setText] = useState(''), [err, setErr] = useState(''), box = useRef()
  useEffect(() => { box.current && (box.current.scrollTop = box.current.scrollHeight) }, [chat])
  const send = async e => {
    e.preventDefault(); if (!text.trim()) return; setErr('')
    try { await api('/matches/demo/chat', { method: 'POST', body: { text } }); setText('') } catch (x) { setErr(x.message) }
  }
  return (
    <div>
      <div className="chatbox" ref={box} role="log" aria-live="polite" aria-label="Fan chat">
        {chat.length ? chat.map(m => <p key={m.id}><b>{m.user}</b> {m.text}</p>) : <div className="state">No messages yet. Say hi!</div>}
      </div>
      <form className="row composer" onSubmit={send}>
        <label className="sr" htmlFor="chat-in">Message</label>
        <input id="chat-in" value={text} maxLength={300} onChange={e => setText(e.target.value)} placeholder="Cheer the team on" />
        <button className="primary">Send</button>
      </form>
      {err && <div className="state err" role="alert">{err}</div>}
    </div>)
}

function Ask() {
  const [q, setQ] = useState(''), [log, setLog] = useState([]), [busy, setBusy] = useState(false), [note, setNote] = useState('')
  const ask = async question => {
    if (!question.trim()) return; setBusy(true)
    try { const r = await api('/matches/demo/ask', { method: 'POST', body: { question } }); setLog(l => [{ q: question, a: r.answer }, ...l]) }
    catch (e) { setLog(l => [{ q: question, a: e.message, err: true }, ...l]) } finally { setBusy(false); setQ('') }
  }
  const voice = () => {
    const SR = window.SpeechRecognition || window.webkitSpeechRecognition
    if (!SR) return setNote('Voice input does not work in this browser. Type your question instead.')
    const r = new SR(); r.lang = 'en-IN'; r.onresult = e => ask(e.results[0][0].transcript); r.onerror = () => setNote('Could not hear you. Check microphone access or type your question.'); setNote(''); r.start()
  }
  return (
    <div>
      <form className="row" onSubmit={e => { e.preventDefault(); ask(q) }}>
        <label className="sr" htmlFor="ask-in">Question</label>
        <input id="ask-in" value={q} onChange={e => setQ(e.target.value)} placeholder="Who is the top scorer?" />
        <button type="button" onClick={voice} aria-label="Ask by voice">🎤</button>
        <button className="primary" disabled={busy}>{busy ? '…' : 'Ask'}</button>
      </form>
      {note && <div className="state" role="status">{note}</div>}
      <div className="suggest">{['Who is the top scorer?', 'What is the score?', 'Who took the last wicket?'].map(x => <button key={x} disabled={busy} onClick={() => ask(x)}>{x}</button>)}</div>
      {log.length ? <ul className="plain">{log.map((x, i) => <li key={i}><b>{x.q}</b><div className={x.err ? 'err-text' : ''}>{x.a}</div></li>)}</ul>
        : <div className="state">Pick a question or type your own. Answers come only from this match’s data.</div>}
    </div>)
}


export default function App() {
  const [auth, setA] = useState(getAuth())
  if (!auth) return <Auth onAuth={setA} />
  return <Shell auth={auth} onLogout={() => { setAuth(null); setA(null) }} />
}


const TABS = [['comm', 'Feed'], ['predict', 'Predict'], ['board', 'Leaders'], ['chat', 'Chat'], ['ask', 'Ask']]

function OtherMatches() {
  const [list, setList] = useState([])
  useEffect(() => {
    const load = () => api('/live').then(d => setList(d.matches || [])).catch(() => {})
    load(); const t = setInterval(load, 30000); return () => clearInterval(t)
  }, [])
  if (!list.length) return null
  return (
    <details className="others">
      <summary>Real matches today ({list.length})</summary>
      <ul className="plain">{list.map(x => <li key={x.id}><b>{x.name}</b>
        {x.score.map((r, i) => <div key={i}>{r.inning}: {r.runs}/{r.wickets} ({r.overs} ov)</div>)}
        <div className="muted">{x.status_text || x.state}</div></li>)}</ul>
    </details>)
}

function Shell({ auth, onLogout }) {
  const m = useMatchSocket('demo'), [tab, setTab] = useState('comm'), [frozen, setFrozen] = useState(null)
  const shown = frozen || m.balls
  const fresh = frozen ? m.balls.filter(b => b.seq > (frozen[0]?.seq || 0)).length : 0
  const keys = e => {
    const step = e.key === 'ArrowRight' ? 1 : e.key === 'ArrowLeft' ? -1 : 0
    if (!step) return
    const next = TABS[(TABS.findIndex(t => t[0] === tab) + step + TABS.length) % TABS.length][0]
    setTab(next); document.getElementById('tab-' + next)?.focus()
  }
  return (
    <div className="app">
      <header className="top"><span className="brand">Krikbuzz Live</span><span className="who">{auth.user.name}</span><button onClick={onLogout}>Log out</button></header>
      <main className="centre">
        {m.loading ? <div className="skeleton tall" aria-busy="true" />
          : m.error ? <Err msg={`Could not load the match: ${m.error}`} onRetry={m.retry} />
          : <>
            <div className="hero">
              <Scoreboard score={m.score} status={m.status} balls={m.balls} />
              <Predict next={m.next} />
            </div>
            <div className="side">
              <div className="tabs" role="tablist" onKeyDown={keys}>{TABS.map(([k, l]) => <button key={k} id={'tab-' + k} role="tab" aria-selected={tab === k} aria-controls="panel" tabIndex={tab === k ? 0 : -1} onClick={() => setTab(k)}>{l}</button>)}</div>
              <div className="panel" id="panel" role="tabpanel" aria-labelledby={'tab-' + tab}>
                {tab === 'comm' && <>
                  <div className="row between"><h2>Ball by ball</h2>
                    <button onClick={() => setFrozen(frozen ? null : m.balls)}>{frozen ? `Resume (${fresh} new)` : 'Pause feed'}</button></div>
                  <Feed balls={shown} /></>}
                {tab === 'predict' && <MyPicks next={m.next} tick={m.lbTick} />}
                {tab === 'board' && <Leaderboard tick={m.lbTick} />}
                {tab === 'chat' && <Chat chat={m.chat} />}
                {tab === 'ask' && <Ask />}
              </div>
            </div>
          </>}
        <OtherMatches />
      </main>
    </div>)
}
