export default function StatsBar({ total, lastUpdated }) {
  const time = lastUpdated
    ? new Date(lastUpdated).toLocaleTimeString('en-US',
        { hour: 'numeric', minute: '2-digit' })
    : null

  return (
    <div className="flex items-center gap-4 text-xs text-gray-500">
      <span>
        <span className="text-gray-300 font-medium">{total ?? '—'}</span> flagged listings
      </span>
      {time && <span>Last updated {time}</span>}
    </div>
  )
}
