function formatTimestamp(iso) {
  try {
    return new Date(iso).toLocaleString(undefined, {
      month: 'short',
      day: 'numeric',
      hour: '2-digit',
      minute: '2-digit',
    })
  } catch {
    return ''
  }
}

export default function SavedDrawer({
  open,
  items,
  loading,
  error,
  activeId,
  copiedId,
  onClose,
  onRefresh,
  onOpenItem,
  onShareItem,
  onDeleteItem,
}) {
  if (!open) return null

  return (
    <div className="drawer-backdrop" onClick={onClose}>
      <aside
        className="drawer"
        role="dialog"
        aria-label="Saved flowcharts"
        onClick={(event) => event.stopPropagation()}
      >
        <div className="drawer-header">
          <h2>Saved Flowcharts</h2>
          <div className="drawer-header-actions">
            <button type="button" onClick={onRefresh} disabled={loading} title="Refresh list">
              Refresh
            </button>
            <button type="button" onClick={onClose} aria-label="Close saved flowcharts">
              ✕
            </button>
          </div>
        </div>

        {error && <div className="banner banner-error drawer-banner">{error}</div>}

        <div className="drawer-body">
          {loading && items.length === 0 ? (
            <p className="drawer-empty">Loading saved flowcharts…</p>
          ) : items.length === 0 ? (
            <p className="drawer-empty">
              No saved flowcharts yet. Click <strong>Save</strong> in the top bar to store one in
              MongoDB.
            </p>
          ) : (
            <ul className="saved-list">
              {items.map((item) => (
                <li
                  key={item.id}
                  className={`saved-item${item.id === activeId ? ' saved-item-active' : ''}`}
                >
                  <button
                    type="button"
                    className="saved-item-main"
                    onClick={() => onOpenItem(item.id)}
                  >
                    <span className="saved-item-title">{item.title}</span>
                    <span className="saved-item-date">{formatTimestamp(item.updated_at)}</span>
                  </button>
                  <div className="saved-item-actions">
                    <button
                      type="button"
                      onClick={() => onShareItem(item.id)}
                      title="Copy shareable link"
                    >
                      {copiedId === item.id ? 'Copied' : 'Share'}
                    </button>
                    <button
                      type="button"
                      className="cmd-clear"
                      onClick={() => onDeleteItem(item.id)}
                      title="Delete saved flowchart"
                    >
                      Delete
                    </button>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </div>
      </aside>
    </div>
  )
}
