// Bundle Monaco locally instead of loading it from a CDN (the default for
// @monaco-editor/react), so the editor works offline and without CSP issues.
import * as monaco from 'monaco-editor'
import EditorWorker from 'monaco-editor/editor/editor.worker.js?worker'
import { loader } from '@monaco-editor/react'

self.MonacoEnvironment = {
  // Python only needs the generic editor worker (no language service worker).
  getWorker: () => new EditorWorker(),
}

export const EDITOR_THEME = 'unravel-pantone'

monaco.editor.defineTheme(EDITOR_THEME, {
  base: 'vs-dark',
  inherit: true,
  rules: [
    { token: '', foreground: 'F0EBE3', background: '24211E' },
    { token: 'comment', foreground: '896E5B', fontStyle: 'italic' },
    { token: 'keyword', foreground: 'D87066', fontStyle: 'bold' },
    { token: 'string', foreground: '9FB174' },
    { token: 'string.escape', foreground: 'C4BA78' },
    { token: 'number', foreground: 'C9BC72' },
    { token: 'type', foreground: '88B04B' },
    { token: 'identifier', foreground: 'F0EBE3' },
    { token: 'delimiter', foreground: 'C7B39E' },
    { token: 'operator', foreground: 'D48973' },
  ],
  colors: {
    'editor.background': '#24211E',
    'editor.foreground': '#F0EBE3',
    'editor.lineHighlightBackground': '#2D2926',
    'editor.selectionBackground': '#2C523499',
    'editor.inactiveSelectionBackground': '#444C3866',
    'editorCursor.foreground': '#9FB174',
    'editorLineNumber.foreground': '#896E5B',
    'editorLineNumber.activeForeground': '#9FB174',
    'editorIndentGuide.background1': '#3A3531',
    'editorIndentGuide.activeBackground1': '#546223',
    'editorGutter.background': '#24211E',
    'editorError.foreground': '#DF746C',
    'scrollbarSlider.background': '#444C3866',
    'scrollbarSlider.hoverBackground': '#81954888',
  },
})

loader.config({ monaco })

export { monaco }
