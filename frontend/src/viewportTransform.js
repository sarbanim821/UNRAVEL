export const MIN_ZOOM = 0.2
export const MAX_ZOOM = 4
export const ZOOM_STEP = 1.25

export function clampZoom(scale) {
  return Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, scale))
}

/**
 * Scale the viewport while keeping the content point under (anchorX, anchorY) fixed.
 */
export function zoomAtPoint(transform, nextScale, anchorX, anchorY) {
  const scale = clampZoom(nextScale)
  if (scale === transform.scale) return transform
  const ratio = scale / transform.scale
  return {
    x: anchorX - (anchorX - transform.x) * ratio,
    y: anchorY - (anchorY - transform.y) * ratio,
    scale,
  }
}

export function panBy(transform, dx, dy) {
  return {
    x: transform.x + dx,
    y: transform.y + dy,
    scale: transform.scale,
  }
}

export function centerAtScale(contentWidth, contentHeight, viewportWidth, viewportHeight, scale = 1) {
  const clamped = clampZoom(scale)
  if (!contentWidth || !contentHeight || !viewportWidth || !viewportHeight) {
    return { x: 0, y: 0, scale: clamped }
  }
  const scaledW = contentWidth * clamped
  const scaledH = contentHeight * clamped
  // Center vertically only when the chart fits comfortably; otherwise start near the top.
  const y = scaledH + 56 <= viewportHeight ? (viewportHeight - scaledH) / 2 : 28
  return {
    x: (viewportWidth - scaledW) / 2,
    y,
    scale: clamped,
  }
}

/**
 * Fit the full chart inside the viewport with padding, without upscaling past 100%.
 */
export function fitToViewport(
  contentWidth,
  contentHeight,
  viewportWidth,
  viewportHeight,
  padding = 32,
) {
  if (!contentWidth || !contentHeight || !viewportWidth || !viewportHeight) {
    return { x: 0, y: 0, scale: 1 }
  }
  const availableW = Math.max(1, viewportWidth - padding * 2)
  const availableH = Math.max(1, viewportHeight - padding * 2)
  const fitScale = clampZoom(Math.min(availableW / contentWidth, availableH / contentHeight, 1))
  return {
    x: (viewportWidth - contentWidth * fitScale) / 2,
    y: (viewportHeight - contentHeight * fitScale) / 2,
    scale: fitScale,
  }
}
