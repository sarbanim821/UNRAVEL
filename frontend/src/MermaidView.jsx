import { useCallback, useEffect, useRef, useState } from 'react'
import mermaid from 'mermaid'
import { downloadPng, downloadSvg, parseSvgBounds } from './exportChart'
import {
  MAX_ZOOM,
  MIN_ZOOM,
  ZOOM_STEP,
  centerAtScale,
  fitToViewport,
  panBy,
  zoomAtPoint,
} from './viewportTransform'

const MERMAID_BASE_CONFIG = {
  startOnLoad: false,
  securityLevel: 'strict',
  theme: 'base',
  themeVariables: {
    darkMode: true,
    background: '#201d1b',
    fontFamily: '"Times New Roman", Times, serif',
    fontSize: '20px',
    primaryColor: '#2c5234',
    primaryTextColor: '#f4f1ea',
    primaryBorderColor: '#88b04b',
    secondaryColor: '#6a5344',
    secondaryTextColor: '#faf4ee',
    secondaryBorderColor: '#c7a892',
    tertiaryColor: '#2b3024',
    tertiaryTextColor: '#dce6c3',
    tertiaryBorderColor: '#819548',
    lineColor: '#9fb174',
    textColor: '#f0ebe3',
    edgeLabelBackground: '#2d2926',
    clusterBkg: '#262b21',
    clusterBorder: '#819548',
    titleColor: '#c9d7a6',
  },
  themeCSS: `
    .nodeLabel, .edgeLabel, .cluster-label, text {
      font-family: "Times New Roman", Times, serif;
      line-height: 1.35;
    }
    .nodeLabel p, .edgeLabel p, .cluster-label p {
      margin: 0;
      padding: 2px 6px;
      line-height: 1.35;
    }
    foreignObject {
      overflow: visible;
    }
  `,
  flowchart: {
    curve: 'basis',
    htmlLabels: true,
    nodeSpacing: 56,
    rankSpacing: 68,
    padding: 22,
  },
}

mermaid.initialize(MERMAID_BASE_CONFIG)

let renderCount = 0

function extractNodeId(element) {
  const nodeGroup = element?.closest?.('.node')
  if (!nodeGroup) return null
  const dataId = nodeGroup.getAttribute('data-id')
  if (dataId && /^n\d+$/.test(dataId)) return dataId
  const match = nodeGroup.id?.match(/(?:^|-)((?:n)\d+)(?:-|$)/)
  return match ? match[1] : null
}

function decorateClickableNodes(svgEl, nodeLines) {
  if (!svgEl || !nodeLines) return
  for (const nodeGroup of svgEl.querySelectorAll('.node')) {
    const id = extractNodeId(nodeGroup)
    const span = id ? nodeLines[id] : null
    if (span) {
      nodeGroup.classList.add('node-clickable')
      const lineText =
        span.start_line === span.end_line
          ? `Line ${span.start_line} — click to highlight`
          : `Lines ${span.start_line}–${span.end_line} — click to highlight`
      let titleEl = nodeGroup.querySelector(':scope > title')
      if (!titleEl) {
        titleEl = svgEl.ownerDocument.createElementNS('http://www.w3.org/2000/svg', 'title')
        nodeGroup.prepend(titleEl)
      }
      titleEl.textContent = lineText
    }
  }
}

export default function MermaidView({ chart, dimmed, nodeLines = {}, onSelectNodeLine }) {
  const viewportRef = useRef(null)
  const containerRef = useRef(null)
  const contentSizeRef = useRef({ width: 0, height: 0 })
  const hasFittedRef = useRef(false)
  const dragRef = useRef(null)
  const nodeLinesRef = useRef(nodeLines)

  useEffect(() => {
    nodeLinesRef.current = nodeLines
    const svgEl = containerRef.current?.querySelector('svg')
    if (svgEl) decorateClickableNodes(svgEl, nodeLines)
  }, [nodeLines])

  const [renderError, setRenderError] = useState(null)
  const [exportError, setExportError] = useState(null)
  const [exportingPng, setExportingPng] = useState(false)
  const [hasSvg, setHasSvg] = useState(false)
  const [isDragging, setIsDragging] = useState(false)
  const [transform, setTransform] = useState({ x: 0, y: 0, scale: 1 })

  const fitChart = useCallback(() => {
    const viewport = viewportRef.current
    const { width, height } = contentSizeRef.current
    if (!viewport || !width || !height) return
    setTransform(fitToViewport(width, height, viewport.clientWidth, viewport.clientHeight))
  }, [])

  const resetZoom = useCallback(() => {
    const viewport = viewportRef.current
    const { width, height } = contentSizeRef.current
    if (!viewport || !width || !height) {
      setTransform({ x: 0, y: 0, scale: 1 })
      return
    }
    setTransform(centerAtScale(width, height, viewport.clientWidth, viewport.clientHeight, 1))
  }, [])

  const zoomBy = useCallback((factor) => {
    const viewport = viewportRef.current
    const anchorX = viewport ? viewport.clientWidth / 2 : 0
    const anchorY = viewport ? viewport.clientHeight / 2 : 0
    setTransform((prev) => zoomAtPoint(prev, prev.scale * factor, anchorX, anchorY))
  }, [])

  // Render Mermaid diagram whenever chart text updates.
  // Render Mermaid diagram whenever chart text updates.
  useEffect(() => {
    if (!chart) return
    let cancelled = false
    const id = `mermaid-svg-${++renderCount}`
    const ensureFont = document.fonts?.ready ?? Promise.resolve()

    ensureFont
      .then(() => {
        if (cancelled) return null
        return mermaid.render(id, chart)
      })
      .then((rendered) => {
        if (!rendered || cancelled || !containerRef.current) return
        const { svg, bindFunctions } = rendered
        containerRef.current.innerHTML = svg
        bindFunctions?.(containerRef.current)

        const svgEl = containerRef.current.querySelector('svg')
        if (svgEl) {
          const bounds = parseSvgBounds(svgEl)
          svgEl.style.maxWidth = 'none'
          svgEl.setAttribute('width', String(bounds.width))
          svgEl.setAttribute('height', String(bounds.height))
          contentSizeRef.current = { width: bounds.width, height: bounds.height }
          decorateClickableNodes(svgEl, nodeLinesRef.current)

          if (!hasFittedRef.current && viewportRef.current) {
            hasFittedRef.current = true
            setTransform(
              centerAtScale(
                bounds.width,
                bounds.height,
                viewportRef.current.clientWidth,
                viewportRef.current.clientHeight,
                1,
              ),
            )
          }
        }
        setHasSvg(Boolean(svgEl))
        setRenderError(null)
        setExportError(null)
      })
      .catch((error) => {
        // Mermaid can leave its temporary render container behind on failure.
        document.getElementById(`d${id}`)?.remove()
        if (!cancelled) setRenderError(error?.message ?? String(error))
      })

    return () => {
      cancelled = true
    }
  }, [chart])

  // Cursor-anchored scroll/pinch zoom via non-passive wheel listener.
  useEffect(() => {
    const viewport = viewportRef.current
    if (!viewport) return

    const onWheel = (event) => {
      event.preventDefault()
      const rect = viewport.getBoundingClientRect()
      const anchorX = event.clientX - rect.left
      const anchorY = event.clientY - rect.top
      const sensitivity = event.ctrlKey ? 0.01 : 0.0018
      const factor = Math.exp(-Math.max(-240, Math.min(240, event.deltaY)) * sensitivity)
      setTransform((prev) => zoomAtPoint(prev, prev.scale * factor, anchorX, anchorY))
    }

    viewport.addEventListener('wheel', onWheel, { passive: false })
    return () => viewport.removeEventListener('wheel', onWheel)
  }, [])

  // Pointer drag to pan; short clicks on a node jump to its source line(s) in Monaco.
  const handlePointerDown = (event) => {
    if (event.button !== 0) return
    event.currentTarget.setPointerCapture(event.pointerId)
    dragRef.current = {
      pointerId: event.pointerId,
      startX: event.clientX,
      startY: event.clientY,
      x: event.clientX,
      y: event.clientY,
      moved: false,
      target: event.target,
    }
    setIsDragging(true)
  }

  const handlePointerMove = (event) => {
    const drag = dragRef.current
    if (!drag || drag.pointerId !== event.pointerId) return
    const dx = event.clientX - drag.x
    const dy = event.clientY - drag.y
    if (!drag.moved && Math.hypot(event.clientX - drag.startX, event.clientY - drag.startY) > 5) {
      drag.moved = true
    }
    drag.x = event.clientX
    drag.y = event.clientY
    setTransform((prev) => panBy(prev, dx, dy))
  }

  const endDrag = (event) => {
    const drag = dragRef.current
    if (!drag || drag.pointerId !== event.pointerId) return
    dragRef.current = null
    setIsDragging(false)

    if (event.type === 'pointerup' && !drag.moved && onSelectNodeLine) {
      const nodeId = extractNodeId(drag.target)
      const span = nodeId ? nodeLinesRef.current[nodeId] : null
      if (span) onSelectNodeLine(span)
    }
  }

  // Fallback pure-SVG render (no <foreignObject>) for strict browsers during PNG export.
  const renderPureSvgFallback = useCallback(async () => {
    const id = `mermaid-export-${++renderCount}`
    mermaid.initialize({
      ...MERMAID_BASE_CONFIG,
      flowchart: { ...MERMAID_BASE_CONFIG.flowchart, htmlLabels: false },
    })
    try {
      const { svg } = await mermaid.render(id, chart)
      const wrapper = document.createElement('div')
      wrapper.innerHTML = svg
      const svgEl = wrapper.querySelector('svg')
      if (!svgEl) throw new Error('Fallback SVG render produced no SVG element.')
      return svgEl
    } finally {
      document.getElementById(`d${id}`)?.remove()
      mermaid.initialize(MERMAID_BASE_CONFIG)
    }
  }, [chart])

  const handleDownloadSvg = async () => {
    const svgEl = containerRef.current?.querySelector('svg')
    if (!svgEl) return
    try {
      setExportError(null)
      await downloadSvg(svgEl, 'flowchart.svg')
    } catch (error) {
      setExportError(`SVG download failed: ${error?.message ?? String(error)}`)
    }
  }

  const handleDownloadPng = async () => {
    const svgEl = containerRef.current?.querySelector('svg')
    if (!svgEl || exportingPng) return
    setExportingPng(true)
    setExportError(null)
    try {
      await downloadPng(svgEl, {
        filename: 'flowchart.png',
        renderFallbackSvg: renderPureSvgFallback,
      })
    } catch (error) {
      setExportError(`PNG download failed: ${error?.message ?? String(error)}`)
    } finally {
      setExportingPng(false)
    }
  }

  const canZoomOut = transform.scale > MIN_ZOOM + 0.001
  const canZoomIn = transform.scale < MAX_ZOOM - 0.001

  return (
    <div className="chart-pane">
      {renderError && <div className="banner banner-error">Could not render chart: {renderError}</div>}
      {exportError && <div className="banner banner-error">{exportError}</div>}

      <div
        ref={viewportRef}
        className={`chart-viewport${isDragging ? ' chart-viewport-dragging' : ''}`}
        onPointerDown={handlePointerDown}
        onPointerMove={handlePointerMove}
        onPointerUp={endDrag}
        onPointerCancel={endDrag}
        onLostPointerCapture={endDrag}
        onDoubleClick={fitChart}
      >
        <div
          className="chart-stage"
          style={{
            transform: `translate(${transform.x}px, ${transform.y}px) scale(${transform.scale})`,
          }}
        >
          <div ref={containerRef} className={`chart${dimmed ? ' chart-dimmed' : ''}`} />
        </div>
      </div>

      <div className="chart-actions" role="group" aria-label="Download flowchart">
        <button
          type="button"
          onClick={handleDownloadSvg}
          disabled={!hasSvg}
          title="Download flowchart as SVG"
        >
          SVG
        </button>
        <button
          type="button"
          onClick={handleDownloadPng}
          disabled={!hasSvg || exportingPng}
          title="Download flowchart as PNG"
        >
          {exportingPng ? 'PNG…' : 'PNG'}
        </button>
      </div>

      <div className="chart-hint" aria-hidden="true">
        Click a node to highlight code · Drag to pan · Scroll to zoom · Double-click to fit
      </div>

      <div className="zoom-controls" role="group" aria-label="Zoom controls">
        <button
          type="button"
          onClick={() => zoomBy(1 / ZOOM_STEP)}
          disabled={!canZoomOut}
          aria-label="Zoom out"
          title="Zoom out"
        >
          −
        </button>
        <button
          type="button"
          onClick={resetZoom}
          aria-label="Reset zoom to 100%"
          title="Reset to 100%"
        >
          {Math.round(transform.scale * 100)}%
        </button>
        <button
          type="button"
          onClick={() => zoomBy(ZOOM_STEP)}
          disabled={!canZoomIn}
          aria-label="Zoom in"
          title="Zoom in"
        >
          +
        </button>
        <button type="button" onClick={fitChart} aria-label="Fit to view" title="Fit to view">
          Fit
        </button>
      </div>
    </div>
  )
}
