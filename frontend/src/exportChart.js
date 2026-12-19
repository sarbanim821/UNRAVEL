const SVG_NS = 'http://www.w3.org/2000/svg'
const DEFAULT_BG = '#201d1b'
const DEFAULT_PADDING = 16
const MAX_CANVAS_EDGE = 8192

async function getEmbeddedChartFontCss() {
  return ''
}

export function parseSvgBounds(svgElement) {
  const viewBoxAttr = svgElement.getAttribute('viewBox')
  if (viewBoxAttr) {
    const parts = viewBoxAttr
      .trim()
      .split(/[\s,]+/)
      .map(Number)
    if (parts.length === 4 && parts.every(Number.isFinite) && parts[2] > 0 && parts[3] > 0) {
      return { x: parts[0], y: parts[1], width: parts[2], height: parts[3] }
    }
  }
  const attrW = Number.parseFloat(svgElement.getAttribute('width'))
  const attrH = Number.parseFloat(svgElement.getAttribute('height'))
  if (Number.isFinite(attrW) && Number.isFinite(attrH) && attrW > 0 && attrH > 0) {
    return { x: 0, y: 0, width: attrW, height: attrH }
  }
  if (typeof svgElement.getBoundingClientRect === 'function') {
    const rect = svgElement.getBoundingClientRect()
    if (rect.width > 0 && rect.height > 0) {
      return { x: 0, y: 0, width: rect.width, height: rect.height }
    }
  }
  return { x: 0, y: 0, width: 800, height: 600 }
}

/**
 * UTF-8 safe base64 encoder (handles Unicode characters like '…' or non-ASCII identifiers).
 */
export function utf8ToBase64(text) {
  const bytes = new TextEncoder().encode(text)
  let binary = ''
  const chunkSize = 0x8000
  for (let i = 0; i < bytes.length; i += chunkSize) {
    binary += String.fromCharCode(...bytes.subarray(i, i + chunkSize))
  }
  return btoa(binary)
}

/**
 * Clone a rendered Mermaid <svg> into a standalone, padded SVG document with an opaque background.
 */
export function buildStandaloneSvg(
  svgElement,
  { background = DEFAULT_BG, padding = DEFAULT_PADDING, embeddedCss = '' } = {},
) {
  const bounds = parseSvgBounds(svgElement)
  const vx = bounds.x - padding
  const vy = bounds.y - padding
  const width = Math.ceil(bounds.width + padding * 2)
  const height = Math.ceil(bounds.height + padding * 2)

  const clone = svgElement.cloneNode(true)
  clone.setAttribute('xmlns', SVG_NS)
  clone.setAttribute('xmlns:xlink', 'http://www.w3.org/1999/xlink')
  clone.setAttribute('viewBox', `${vx} ${vy} ${width} ${height}`)
  clone.setAttribute('width', String(width))
  clone.setAttribute('height', String(height))
  clone.style?.removeProperty?.('max-width')
  clone.style?.removeProperty?.('transform')

  if (embeddedCss) {
    const styleEl = svgElement.ownerDocument.createElementNS(SVG_NS, 'style')
    styleEl.textContent = embeddedCss
    clone.insertBefore(styleEl, clone.firstChild)
  }

  if (background) {
    const rect = svgElement.ownerDocument.createElementNS(SVG_NS, 'rect')
    rect.setAttribute('x', String(vx))
    rect.setAttribute('y', String(vy))
    rect.setAttribute('width', String(width))
    rect.setAttribute('height', String(height))
    rect.setAttribute('fill', background)
    clone.insertBefore(rect, clone.firstChild)
  }

  const serialized = new XMLSerializer().serializeToString(clone)
  const svgMarkup = `<?xml version="1.0" encoding="UTF-8"?>\n${serialized}`
  return { svgMarkup, width, height }
}

export function downloadBlob(blob, filename) {
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  document.body.appendChild(link)
  link.click()
  link.remove()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

export async function downloadSvg(svgElement, filename = 'flowchart.svg') {
  const embeddedCss = await getEmbeddedChartFontCss()
  const { svgMarkup } = buildStandaloneSvg(svgElement, { embeddedCss })
  const blob = new Blob([svgMarkup], { type: 'image/svg+xml;charset=utf-8' })
  downloadBlob(blob, filename)
}

export function svgMarkupToPngBlob(
  svgMarkup,
  width,
  height,
  { background = DEFAULT_BG, scale = 2, maxEdge = MAX_CANVAS_EDGE } = {},
) {
  return new Promise((resolve, reject) => {
    const safeScale = Math.min(scale, maxEdge / Math.max(width, height, 1))
    const canvasW = Math.max(1, Math.round(width * safeScale))
    const canvasH = Math.max(1, Math.round(height * safeScale))

    const img = new Image()
    img.decoding = 'async'
    img.onload = () => {
      try {
        const canvas = document.createElement('canvas')
        canvas.width = canvasW
        canvas.height = canvasH
        const ctx = canvas.getContext('2d')
        if (!ctx) {
          reject(new Error('Canvas 2D context is unavailable.'))
          return
        }
        if (background) {
          ctx.fillStyle = background
          ctx.fillRect(0, 0, canvasW, canvasH)
        }
        ctx.scale(safeScale, safeScale)
        ctx.drawImage(img, 0, 0, width, height)
        canvas.toBlob((blob) => {
          if (blob) resolve(blob)
          else reject(new Error('Could not encode PNG image.'))
        }, 'image/png')
      } catch (error) {
        reject(error)
      }
    }
    img.onerror = () => reject(new Error('Could not rasterize SVG to PNG.'))
    img.src = `data:image/svg+xml;base64,${utf8ToBase64(svgMarkup)}`
  })
}

export async function downloadPng(
  svgElement,
  { filename = 'flowchart.png', renderFallbackSvg } = {},
) {
  const embeddedCss = await getEmbeddedChartFontCss()
  const primary = buildStandaloneSvg(svgElement, { embeddedCss })
  try {
    const blob = await svgMarkupToPngBlob(primary.svgMarkup, primary.width, primary.height)
    downloadBlob(blob, filename)
    return
  } catch (error) {
    // Some browsers taint <canvas> when rasterizing SVG <foreignObject> labels.
    // Fall back to a pure-SVG Mermaid render (htmlLabels: false) if provided.
    if (!renderFallbackSvg) throw error
  }

  const fallbackSvg = await renderFallbackSvg()
  const fallback = buildStandaloneSvg(fallbackSvg, { embeddedCss })
  const blob = await svgMarkupToPngBlob(fallback.svgMarkup, fallback.width, fallback.height)
  downloadBlob(blob, filename)
}
