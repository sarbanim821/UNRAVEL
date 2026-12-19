// In local `vite dev`, talk directly to uvicorn on :8000; in production builds
// (e.g. Vercel), use same-origin `/api` unless VITE_API_URL overrides it.
const DEFAULT_API_URL = import.meta.env.DEV ? 'http://localhost:8000' : '/api'
export const API_URL = (import.meta.env.VITE_API_URL ?? DEFAULT_API_URL).replace(/\/$/, '')

function extractErrorMessage(body, status) {
  if (typeof body?.message === 'string') return body.message
  if (typeof body?.detail === 'string') return body.detail
  if (Array.isArray(body?.detail) && body.detail[0]?.msg) return body.detail[0].msg
  return `Request failed with status ${status}`
}

/**
 * POST code to /flowchart.
 * Resolves to one of:
 *   { kind: 'ok', mermaid, summary, details, stats, nodeLines }
 *   { kind: 'syntax', error: { message, line, column, end_line, end_column, text } }
 *   { kind: 'error', message }
 * Rejects on network failure (or AbortError when cancelled).
 */
export async function fetchFlowchart(code, signal) {
  const response = await fetch(`${API_URL}/flowchart`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ code }),
    signal,
  })
  const body = await response.json().catch(() => null)

  if (response.ok && typeof body?.mermaid === 'string') {
    return {
      kind: 'ok',
      mermaid: body.mermaid,
      summary: body.summary ?? '',
      details: Array.isArray(body.details) ? body.details : [],
      stats: body.stats ?? null,
      nodeLines: body.node_lines ?? {},
    }
  }
  if (response.status === 400 && body?.error === 'syntax_error') {
    return { kind: 'syntax', error: body }
  }
  if (response.status === 413) {
    return {
      kind: 'error',
      message: body?.message ?? 'Code is too large to process.',
    }
  }
  return { kind: 'error', message: extractErrorMessage(body, response.status) }
}

export async function listFlowcharts() {
  const response = await fetch(`${API_URL}/flowcharts`)
  const body = await response.json().catch(() => null)
  if (!response.ok) throw new Error(extractErrorMessage(body, response.status))
  return Array.isArray(body) ? body : []
}

export async function saveFlowchart(title, code) {
  const response = await fetch(`${API_URL}/flowcharts`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ title, code }),
  })
  const body = await response.json().catch(() => null)
  if (!response.ok) throw new Error(extractErrorMessage(body, response.status))
  return body
}

export async function openFlowchart(id) {
  const response = await fetch(`${API_URL}/flowcharts/${encodeURIComponent(id)}`)
  const body = await response.json().catch(() => null)
  if (!response.ok) throw new Error(extractErrorMessage(body, response.status))
  return body
}

export async function deleteFlowchart(id) {
  const response = await fetch(`${API_URL}/flowcharts/${encodeURIComponent(id)}`, {
    method: 'DELETE',
  })
  if (response.status === 204) return
  const body = await response.json().catch(() => null)
  throw new Error(extractErrorMessage(body, response.status))
}
