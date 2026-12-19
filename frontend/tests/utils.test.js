import assert from 'node:assert/strict'
import test from 'node:test'
import { MAX_CODE_CHARS, checkCodeSize } from '../src/codeLimit.js'
import { parseSvgBounds, utf8ToBase64 } from '../src/exportChart.js'
import {
  MAX_ZOOM,
  MIN_ZOOM,
  centerAtScale,
  clampZoom,
  fitToViewport,
  panBy,
  zoomAtPoint,
} from '../src/viewportTransform.js'

test('clampZoom stays within MIN_ZOOM and MAX_ZOOM', () => {
  assert.equal(clampZoom(0.01), MIN_ZOOM)
  assert.equal(clampZoom(10), MAX_ZOOM)
  assert.equal(clampZoom(1.5), 1.5)
})

test('zoomAtPoint keeps the content coordinate under the cursor fixed', () => {
  const start = { x: 40, y: 20, scale: 1 }
  const anchorX = 240
  const anchorY = 120
  const contentBeforeX = (anchorX - start.x) / start.scale
  const contentBeforeY = (anchorY - start.y) / start.scale

  const zoomed = zoomAtPoint(start, 2, anchorX, anchorY)
  assert.equal(zoomed.scale, 2)

  const contentAfterX = (anchorX - zoomed.x) / zoomed.scale
  const contentAfterY = (anchorY - zoomed.y) / zoomed.scale
  assert.ok(Math.abs(contentAfterX - contentBeforeX) < 1e-9)
  assert.ok(Math.abs(contentAfterY - contentBeforeY) < 1e-9)
})

test('panBy translates x and y without changing scale', () => {
  assert.deepEqual(panBy({ x: 10, y: -5, scale: 1.5 }, 25, -15), {
    x: 35,
    y: -20,
    scale: 1.5,
  })
})

test('fitToViewport scales down large charts and centers small ones without upscaling', () => {
  const bigFit = fitToViewport(2000, 1000, 664, 564, 32)
  assert.equal(bigFit.scale, 0.3)
  assert.ok(Math.abs(bigFit.x - 32) < 1e-9)

  const smallFit = fitToViewport(200, 100, 600, 400, 32)
  assert.equal(smallFit.scale, 1)
  assert.equal(smallFit.x, 200)
  assert.equal(smallFit.y, 150)
})

test('centerAtScale centers small charts and pins tall charts near the top', () => {
  assert.deepEqual(centerAtScale(400, 200, 800, 600, 1), { x: 200, y: 200, scale: 1 })
  assert.deepEqual(centerAtScale(400, 1200, 800, 600, 1), { x: 200, y: 28, scale: 1 })
})

test('parseSvgBounds prefers viewBox, then width/height attributes', () => {
  const withViewBox = {
    getAttribute(name) {
      return name === 'viewBox' ? '-8 -8 420.5 310' : null
    },
  }
  assert.deepEqual(parseSvgBounds(withViewBox), { x: -8, y: -8, width: 420.5, height: 310 })

  const withDims = {
    getAttribute(name) {
      if (name === 'width') return '300px'
      if (name === 'height') return '150px'
      return null
    },
  }
  assert.deepEqual(parseSvgBounds(withDims), { x: 0, y: 0, width: 300, height: 150 })
})

test('utf8ToBase64 encodes Unicode characters cleanly', () => {
  const sample = '<svg>if x ≤ 1… — π</svg>'
  const encoded = utf8ToBase64(sample)
  assert.equal(Buffer.from(encoded, 'base64').toString('utf8'), sample)
})

test('checkCodeSize reports normal, warning, and exceeded states accurately', () => {
  const ok = checkCodeSize('x = 1', MAX_CODE_CHARS)
  assert.equal(ok.exceeded, false)
  assert.equal(ok.warning, false)
  assert.equal(ok.message, null)

  const warn = checkCodeSize('a'.repeat(90_000), MAX_CODE_CHARS)
  assert.equal(warn.exceeded, false)
  assert.equal(warn.warning, true)

  const over = checkCodeSize('a'.repeat(MAX_CODE_CHARS + 5), MAX_CODE_CHARS)
  assert.equal(over.exceeded, true)
  assert.equal(over.warning, false)
  assert.equal(over.excess, 5)
  assert.match(over.message, /100,000/)
  assert.match(over.message, /Remove 5 characters/)
})
