import { useEffect, useRef, useState } from 'react'
import { api } from './api'

/** Keeps balls, score, chat in sync. On reconnect it sends its last seq so the server replays missed balls. */
export function useMatchSocket(id = 'demo') {
  const [balls, setBalls] = useState([]), [score, setScore] = useState(null), [next, setNext] = useState(null)
  const [chat, setChat] = useState([]), [lbTick, setLbTick] = useState(0)
  const [status, setStatus] = useState('connecting'), [loading, setLoading] = useState(true)
  const [error, setError] = useState(null), [retry, setRetry] = useState(0)
  const last = useRef(0)

  useEffect(() => {
    let ws, timer, dead = false, tries = 0
    const apply = m => {
      if (m.type === 'ball') {
        if (m.seq <= last.current) return                 // already shown: ignore duplicates
        last.current = m.seq
        setBalls(b => [m, ...b].slice(0, 60))
        setScore(s => {
          const base = s && s.cycle === m.cycle && s.innings === m.innings ? s
            : { cycle: m.cycle, innings: m.innings, runs: 0, wickets: 0, legal: 0 }
          return { ...base, runs: base.runs + m.runs_bat + m.extra_runs,
                   wickets: base.wickets + (m.is_wicket ? 1 : 0), legal: base.legal + (m.is_legal ? 1 : 0) }
        })
        if (m.next) setNext(m.next)
      } else if (m.type === 'commentary') setBalls(b => b.map(x => (x.seq === m.seq ? { ...x, commentary: m.text } : x)))
      else if (m.type === 'chat') setChat(c => (c.some(x => x.id === m.id) ? c : [...c.slice(-49), m]))
      else if (m.type === 'leaderboard') setLbTick(t => t + 1)
    }
    const connect = () => {
      ws = new WebSocket(`${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/ws?matchId=${id}&since=${last.current}`)
      ws.onopen = () => {
        tries = 0; setStatus('live')
        // balls are replayed by the server; refetch what is not replayed
        api(`/matches/${id}/chat`).then(c => setChat(old => [...new Map([...old, ...c.messages].map(x => [x.id, x])).values()].sort((a, b) => a.id - b.id).slice(-50))).catch(() => {})
        api(`/matches/${id}/state`).then(s => setNext(s.next)).catch(() => {})
        setLbTick(t => t + 1)
      }
      ws.onmessage = e => apply(JSON.parse(e.data))
      ws.onclose = () => { if (dead) return; setStatus('reconnecting'); timer = setTimeout(connect, Math.min(8000, 500 * 2 ** tries++)) }
    }
    ;(async () => {
      setLoading(true); setError(null)
      try {
        const [s, c] = await Promise.all([api(`/matches/${id}/state`), api(`/matches/${id}/chat`)])
        if (dead) return
        last.current = s.last_seq; setBalls([...s.balls].reverse()); setScore(s.score); setNext(s.next); setChat(c.messages)
        setLoading(false); connect()
      } catch (e) { if (!dead) { setError(e.message); setLoading(false) } }
    })()
    return () => { dead = true; clearTimeout(timer); ws && ws.close() }
  }, [id, retry])

  return { balls, score, next, chat, lbTick, status, loading, error, retry: () => setRetry(r => r + 1) }
}
