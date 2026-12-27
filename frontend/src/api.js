export const getAuth = () => JSON.parse(localStorage.getItem('kb_auth') || 'null')
export const setAuth = a => (a ? localStorage.setItem('kb_auth', JSON.stringify(a)) : localStorage.removeItem('kb_auth'))

export async function api(path, { method = 'GET', body } = {}) {
  const a = getAuth()
  const r = await fetch('/api' + path, {
    method, body: body ? JSON.stringify(body) : undefined,
    headers: { 'Content-Type': 'application/json', ...(a ? { Authorization: 'Bearer ' + a.token } : {}) } })
  let d = null
  try { d = await r.json() } catch {}
  if (r.status === 401 && a) { setAuth(null); location.reload() }
  if (!r.ok) throw new Error(typeof d?.detail === 'string' ? d.detail : `Request failed (${r.status})`)
  return d
}
