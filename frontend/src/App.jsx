import { useCallback, useEffect, useRef, useState } from 'react'
import Editor from '@monaco-editor/react'
import { EDITOR_THEME, monaco } from './monacoSetup'
import MermaidView from './MermaidView'
import SavedDrawer from './SavedDrawer'
import {
  API_URL,
  deleteFlowchart,
  fetchFlowchart,
  listFlowcharts,
  openFlowchart,
  saveFlowchart,
} from './api'
import { MAX_CODE_CHARS, checkCodeSize } from './codeLimit'
import { useDebouncedValue } from './useDebouncedValue'
import './App.css'

const DEBOUNCE_MS = 500
const DEFAULT_LEFT_PERCENT = 36
const MARKER_OWNER = 'flowchart'

const EXAMPLES = {
  Loops: `# Type or paste your Python code here
def classify(numbers):
    evens, odds = [], []
    for n in numbers:
        if n < 0:
            continue
        if n % 2 == 0:
            evens.append(n)
        else:
            odds.append(n)
    return evens, odds


result = classify([1, 2, -3, 4])
while not result:
    result = retry()
print(result)
`,
  'Try / Except': `# Try / Except / Finally example
def read_number(path):
    try:
        raw = open(path).read()
        value = int(raw)
    except FileNotFoundError:
        return 0
    except ValueError:
        return -1
    finally:
        log("done")
    return value
`,
  Recursion: `# Recursive function example
def factorial(n):
    if n <= 1:
        return 1
    return n * factorial(n - 1)


for i in range(5):
    print(factorial(i))
`,
}

const SAMPLE_CODE = EXAMPLES.Loops

function suggestTitle(code) {
  const fnMatch = code.match(/^\s*(?:async\s+)?def\s+([A-Za-z_]\w*)/m)
  if (fnMatch) return fnMatch[1]
  const clsMatch = code.match(/^\s*class\s+([A-Za-z_]\w*)/m)
  if (clsMatch) return clsMatch[1]
  return 'Untitled flowchart'
}

function setUrlChartId(id) {
  const url = new URL(window.location.href)
  if (id) url.searchParams.set('id', id)
  else url.searchParams.delete('id')
  window.history.replaceState({}, '', url)
}

function buildShareUrl(id) {
  const url = new URL(window.location.href)
  url.searchParams.set('id', id)
  return url.toString()
}

function toMarker(error, model) {
  const lineCount = model.getLineCount()
  const line = Math.min(Math.max(error.line ?? 1, 1), lineCount)
  const column = Math.max(error.column ?? 1, 1)
  const endLine = error.end_line && error.end_line >= line ? Math.min(error.end_line, lineCount) : line
  let endColumn = error.end_column ?? column + 1
  if (endLine === line && endColumn <= column) endColumn = column + 1
  return {
    severity: monaco.MarkerSeverity.Error,
    message: error.message,
    startLineNumber: line,
    startColumn: column,
    endLineNumber: endLine,
    endColumn,
  }
}

export default function App() {
  const [code, setCode] = useState(SAMPLE_CODE)
  const debouncedCode = useDebouncedValue(code, DEBOUNCE_MS)
  const [chart, setChart] = useState('') // last successfully generated Mermaid text
  const [analysis, setAnalysis] = useState({ summary: '', details: [], stats: null, nodeLines: {} })
  // Latest /flowchart outcome, tagged with the code it was generated for.
  const [response, setResponse] = useState({ code: null, kind: 'loading' })
  const [leftPercent, setLeftPercent] = useState(DEFAULT_LEFT_PERCENT)
  const [copied, setCopied] = useState(false)
  const [briefExpanded, setBriefExpanded] = useState(true)

  // Saved flowcharts & shareable links
  const [activeChart, setActiveChart] = useState(null) // { id, title } | null
  const [drawerOpen, setDrawerOpen] = useState(false)
  const [savedItems, setSavedItems] = useState([])
  const [savedLoading, setSavedLoading] = useState(false)
  const [savedError, setSavedError] = useState(null)
  const [saveOpen, setSaveOpen] = useState(false)
  const [saveTitle, setSaveTitle] = useState('')
  const [saving, setSaving] = useState(false)
  const [saveError, setSaveError] = useState(null)
  const [sharedId, setSharedId] = useState(null)
  const [notice, setNotice] = useState(null)

  const editorRef = useRef(null)
  const highlightRef = useRef(null)
  const splitRef = useRef(null)

  const showNotice = useCallback((text) => {
    setNotice(text)
    setTimeout(() => setNotice((prev) => (prev === text ? null : prev)), 2400)
  }, [])

  const codeSize = checkCodeSize(code, MAX_CODE_CHARS)
  const debouncedTooLarge = debouncedCode.length > MAX_CODE_CHARS
  const result = codeSize.exceeded
    ? { kind: 'too_large', message: codeSize.message }
    : response.code === debouncedCode
      ? response
      : { kind: 'loading' }

  // Auto-load a shared chart when opening /?id=<flowchart_id>.
  useEffect(() => {
    const sharedChartId = new URLSearchParams(window.location.search).get('id')
    if (!sharedChartId) return
    let cancelled = false
    openFlowchart(sharedChartId)
      .then((doc) => {
        if (cancelled) return
        setCode(doc.code)
        setChart(doc.mermaid)
        setActiveChart({ id: doc.id, title: doc.title })
      })
      .catch((error) => {
        if (!cancelled) showNotice(`Could not open shared chart: ${error.message}`)
      })
    return () => {
      cancelled = true
    }
  }, [showNotice])

  // Call /flowchart whenever valid-sized debounced code changes; abort stale requests.
  useEffect(() => {
    if (debouncedTooLarge) return
    const controller = new AbortController()
    fetchFlowchart(debouncedCode, controller.signal)
      .then((res) => {
        if (res.kind === 'ok') {
          setChart(res.mermaid)
          setAnalysis({
            summary: res.summary,
            details: res.details,
            stats: res.stats,
            nodeLines: res.nodeLines,
          })
        }
        setResponse({ code: debouncedCode, ...res })
      })
      .catch((error) => {
        if (error.name !== 'AbortError') setResponse({ code: debouncedCode, kind: 'offline' })
      })
    return () => controller.abort()
  }, [debouncedCode, debouncedTooLarge])

  // Show syntax errors as squiggles in the editor.
  const syntaxError = result.kind === 'syntax' ? result.error : null
  useEffect(() => {
    const model = editorRef.current?.getModel()
    if (!model) return
    const markers = syntaxError?.line ? [toMarker(syntaxError, model)] : []
    monaco.editor.setModelMarkers(model, MARKER_OWNER, markers)
  }, [syntaxError])

  const revealError = () => {
    const editor = editorRef.current
    if (!editor || !syntaxError?.line) return
    const position = { lineNumber: syntaxError.line, column: syntaxError.column ?? 1 }
    editor.revealPositionInCenter(position)
    editor.setPosition(position)
    editor.focus()
  }

  // Click a flowchart node → highlight and scroll to its Python lines in Monaco.
  const handleSelectNodeLine = useCallback(({ start_line: startLine, end_line: endLine }) => {
    const editor = editorRef.current
    const model = editor?.getModel()
    if (!editor || !model) return
    const maxLine = model.getLineCount()
    const from = Math.min(Math.max(startLine, 1), maxLine)
    const to = Math.min(Math.max(endLine, from), maxLine)

    editor.revealLineInCenter(from)
    editor.setPosition({ lineNumber: from, column: 1 })
    editor.focus()

    const decoration = {
      range: new monaco.Range(from, 1, to, model.getLineMaxColumn(to)),
      options: {
        isWholeLine: true,
        className: 'monaco-node-highlight',
        linesDecorationsClassName: 'monaco-node-gutter',
      },
    }
    if (!highlightRef.current) {
      highlightRef.current = editor.createDecorationsCollection([decoration])
    } else {
      highlightRef.current.set([decoration])
    }
  }, [])

  const handleCodeChange = (value) => {
    setCode(value ?? '')
    highlightRef.current?.clear()
  }

  const handleClear = () => {
    setCode('')
    setActiveChart(null)
    setUrlChartId(null)
    highlightRef.current?.clear()
    editorRef.current?.focus()
  }

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(code)
      setCopied(true)
      setTimeout(() => setCopied(false), 1400)
    } catch {
      // Clipboard API may be unavailable in insecure contexts.
    }
  }

  const loadSavedList = useCallback(async () => {
    setSavedLoading(true)
    setSavedError(null)
    try {
      const items = await listFlowcharts()
      setSavedItems(items)
    } catch (error) {
      setSavedError(error.message)
    } finally {
      setSavedLoading(false)
    }
  }, [])

  const handleOpenDrawer = () => {
    setDrawerOpen(true)
    loadSavedList()
  }

  const handleOpenSave = () => {
    setSaveTitle(activeChart?.title || suggestTitle(code))
    setSaveError(null)
    setSaveOpen(true)
  }

  const handleConfirmSave = async (event) => {
    event.preventDefault()
    const trimmed = saveTitle.trim()
    if (!trimmed) {
      setSaveError('Please enter a title.')
      return
    }
    setSaving(true)
    setSaveError(null)
    try {
      const saved = await saveFlowchart(trimmed, code)
      setActiveChart({ id: saved.id, title: saved.title })
      setUrlChartId(saved.id)
      setSaveOpen(false)
      showNotice(`Saved "${saved.title}"`)
      if (drawerOpen) loadSavedList()
    } catch (error) {
      setSaveError(error.message)
    } finally {
      setSaving(false)
    }
  }

  const handleOpenSaved = async (id) => {
    try {
      const doc = await openFlowchart(id)
      setCode(doc.code)
      setChart(doc.mermaid)
      setActiveChart({ id: doc.id, title: doc.title })
      setUrlChartId(doc.id)
      setDrawerOpen(false)
      highlightRef.current?.clear()
      showNotice(`Opened "${doc.title}"`)
    } catch (error) {
      setSavedError(error.message)
    }
  }

  const handleDeleteSaved = async (id) => {
    try {
      await deleteFlowchart(id)
      setSavedItems((prev) => prev.filter((item) => item.id !== id))
      if (activeChart?.id === id) {
        setActiveChart(null)
        setUrlChartId(null)
      }
    } catch (error) {
      setSavedError(error.message)
    }
  }

  const copyShareLink = async (id) => {
    try {
      await navigator.clipboard.writeText(buildShareUrl(id))
      setSharedId(id)
      showNotice('Shareable link copied')
      setTimeout(() => setSharedId((prev) => (prev === id ? null : prev)), 1600)
    } catch {
      showNotice('Could not copy link to clipboard')
    }
  }

  const handleToolbarShare = () => {
    if (activeChart?.id) {
      copyShareLink(activeChart.id)
    } else {
      handleOpenSave()
      showNotice('Save first to get a shareable link')
    }
  }

  // Draggable divider between the panes.
  const startDrag = (event) => {
    event.currentTarget.setPointerCapture(event.pointerId)
  }
  const drag = (event) => {
    if (!event.currentTarget.hasPointerCapture(event.pointerId)) return
    const rect = splitRef.current.getBoundingClientRect()
    const percent = ((event.clientX - rect.left) / rect.width) * 100
    setLeftPercent(Math.min(75, Math.max(20, percent)))
  }

  const typing = !codeSize.exceeded && code !== debouncedCode
  const status = typing
    ? { tone: 'muted', text: 'Typing…' }
    : {
        loading: { tone: 'muted', text: 'Updating…' },
        ok: { tone: 'ok', text: 'Up to date' },
        syntax: { tone: 'error', text: `Syntax error on line ${result.error?.line ?? '?'}` },
        too_large: { tone: 'error', text: 'Code too large' },
        offline: { tone: 'error', text: 'Backend offline' },
        error: { tone: 'error', text: 'Error' },
      }[result.kind]

  const countTone = codeSize.exceeded ? 'error' : codeSize.warning ? 'warn' : 'muted'
  const stats = analysis.stats

  return (
    <div className="app">
      <header className="toolbar">
        <div className="toolbar-left">
          <button
            type="button"
            className="menu-button"
            onClick={handleOpenDrawer}
            aria-label="Saved flowcharts"
            title="Saved flowcharts"
          >
            <svg width="18" height="14" viewBox="0 0 18 14" fill="none" aria-hidden="true">
              <line x1="1" y1="2" x2="17" y2="2" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" />
              <line x1="1" y1="7" x2="17" y2="7" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" />
              <line x1="1" y1="12" x2="17" y2="12" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" />
            </svg>
          </button>
          <h1>Unravel</h1>
          {activeChart && (
            <span className="active-chart-pill" title={`Saved flowchart: ${activeChart.title}`}>
              {activeChart.title}
            </span>
          )}
          {notice && <span className="toolbar-notice">{notice}</span>}
        </div>
        <div className="toolbar-right">
          <div className="toolbar-actions" role="group" aria-label="Flowchart storage">
            <button
              type="button"
              onClick={handleOpenSave}
              disabled={codeSize.exceeded || !code.trim()}
              title="Save flowchart to MongoDB"
            >
              Save
            </button>
            <button
              type="button"
              onClick={handleToolbarShare}
              title={activeChart ? 'Copy shareable link' : 'Save to create a shareable link'}
            >
              {activeChart && sharedId === activeChart.id ? 'Link Copied' : 'Share'}
            </button>
          </div>
          <span
            className={`char-count char-count-${countTone}`}
            title={`Maximum ${MAX_CODE_CHARS.toLocaleString('en-US')} characters`}
          >
            {codeSize.length.toLocaleString('en-US')} / {MAX_CODE_CHARS.toLocaleString('en-US')} chars
          </span>
          <span className={`status status-${status.tone}`} role="status">
            {status.text}
          </span>
        </div>
      </header>

      <main
        ref={splitRef}
        className="split"
        style={{ gridTemplateColumns: `${leftPercent}% 6px 1fr` }}
      >
        <section className="pane" aria-label="Python code">
          <div className="editor-bar">
            <span className="editor-prompt">Type your Python code here</span>
            <div className="editor-commands" role="group" aria-label="Code commands">
              {Object.entries(EXAMPLES).map(([label, snippet]) => (
                <button
                  key={label}
                  type="button"
                  onClick={() => {
                    setCode(snippet)
                    setActiveChart(null)
                    setUrlChartId(null)
                    highlightRef.current?.clear()
                  }}
                  title={`Load ${label} example`}
                >
                  {label}
                </button>
              ))}
              <button type="button" onClick={handleCopy} disabled={!code} title="Copy Python code">
                {copied ? 'Copied' : 'Copy'}
              </button>
              <button
                type="button"
                className="cmd-clear"
                onClick={handleClear}
                disabled={!code}
                title="Clear editor"
              >
                Clear
              </button>
            </div>
          </div>

          <div className="editor-wrap">
            <Editor
              language="python"
              theme={EDITOR_THEME}
              value={code}
              onChange={handleCodeChange}
              onMount={(editor) => {
                editorRef.current = editor
              }}
              options={{
                automaticLayout: true,
                minimap: { enabled: false },
                fontSize: 14,
                scrollBeyondLastLine: false,
                tabSize: 4,
                insertSpaces: true,
              }}
            />
          </div>

          {analysis.summary && (
            <div className="brief-panel">
              <div className="brief-header">
                <div className="brief-title-row">
                  <span className="brief-label">In brief</span>
                  {stats && (
                    <div className="stats-strip" aria-label="Code statistics">
                      <span>{stats.lines} lines</span>
                      <span>{stats.functions} fn</span>
                      <span>{stats.loops} loops</span>
                      <span>{stats.branches} branches</span>
                      {stats.try_blocks > 0 && <span>{stats.try_blocks} try</span>}
                      <span>depth {stats.max_depth}</span>
                    </div>
                  )}
                </div>
                <button
                  type="button"
                  className="brief-toggle"
                  onClick={() => setBriefExpanded((prev) => !prev)}
                  aria-expanded={briefExpanded}
                >
                  {briefExpanded ? 'Hide' : 'Show'}
                </button>
              </div>
              {briefExpanded && (
                <div className="brief-content">
                  <p className="brief-summary">{analysis.summary}</p>
                  {analysis.details.length > 0 && (
                    <ul className="brief-details">
                      {analysis.details.map((line, index) => (
                        <li key={index}>{line}</li>
                      ))}
                    </ul>
                  )}
                </div>
              )}
            </div>
          )}
        </section>

        <div
          className="divider"
          role="separator"
          aria-orientation="vertical"
          aria-label="Resize panes"
          onPointerDown={startDrag}
          onPointerMove={drag}
          onDoubleClick={() => setLeftPercent(DEFAULT_LEFT_PERCENT)}
        />

        <section className="pane" aria-label="Flowchart">

          {result.kind === 'syntax' && (
            <button type="button" className="banner banner-error banner-button" onClick={revealError}>
              <strong>
                SyntaxError (line {result.error.line ?? '?'}
                {result.error.column ? `, col ${result.error.column}` : ''}):
              </strong>{' '}
              {result.error.message}
              {result.error.text && <code>{result.error.text.trim()}</code>}
            </button>
          )}
          {result.kind === 'too_large' && <div className="banner banner-error">{result.message}</div>}
          {result.kind === 'offline' && (
            <div className="banner banner-error">
              Can’t reach the backend at {API_URL}. Is it running?
            </div>
          )}
          {result.kind === 'error' && <div className="banner banner-error">{result.message}</div>}

          {chart ? (
            <MermaidView
              chart={chart}
              dimmed={['syntax', 'too_large', 'offline', 'error'].includes(result.kind)}
              nodeLines={analysis.nodeLines}
              onSelectNodeLine={handleSelectNodeLine}
            />
          ) : (
            result.kind === 'loading' && <p className="placeholder">Generating flowchart…</p>
          )}
        </section>
      </main>

      {saveOpen && (
        <div className="modal-backdrop" onClick={() => !saving && setSaveOpen(false)}>
          <form
            className="modal"
            onSubmit={handleConfirmSave}
            onClick={(event) => event.stopPropagation()}
          >
            <h2>Save Flowchart</h2>
            <label htmlFor="flowchart-title">Title</label>
            <input
              id="flowchart-title"
              type="text"
              value={saveTitle}
              onChange={(event) => setSaveTitle(event.target.value)}
              maxLength={200}
              placeholder="e.g. Classify numbers"
              autoFocus
            />
            {saveError && <p className="modal-error">{saveError}</p>}
            <div className="modal-actions">
              <button type="button" onClick={() => setSaveOpen(false)} disabled={saving}>
                Cancel
              </button>
              <button type="submit" className="btn-primary" disabled={saving}>
                {saving ? 'Saving…' : 'Save'}
              </button>
            </div>
          </form>
        </div>
      )}

      <SavedDrawer
        open={drawerOpen}
        items={savedItems}
        loading={savedLoading}
        error={savedError}
        activeId={activeChart?.id ?? null}
        copiedId={sharedId}
        onClose={() => setDrawerOpen(false)}
        onRefresh={loadSavedList}
        onOpenItem={handleOpenSaved}
        onShareItem={copyShareLink}
        onDeleteItem={handleDeleteSaved}
      />
    </div>
  )
}
