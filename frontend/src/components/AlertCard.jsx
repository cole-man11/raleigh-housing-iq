import { useState } from 'react'
import SignalBadge from './SignalBadge'
import ScoreBar from './ScoreBar'
import FeedbackButtons from './FeedbackButtons'

function fmt(n) {
  return n != null ? `$${Number(n).toLocaleString()}` : '—'
}

function SignalSection({ alert }) {
  const [expanded, setExpanded] = useState(false)
  return (
    <div className="border-t border-gray-800 pt-3 flex flex-col gap-2">
      <div className="flex items-center gap-2">
        <SignalBadge type={alert.signal_type} />
        <ScoreBar score={alert.score} />
      </div>

      <p className="text-sm font-medium text-white leading-snug">{alert.headline}</p>
      <p className="text-sm text-gray-300">{alert.recommendation}</p>

      {alert.explanation && (
        <div>
          <button
            onClick={() => setExpanded(e => !e)}
            className="text-xs text-gray-500 hover:text-gray-300 transition-colors"
          >
            {expanded ? 'Hide analysis ▲' : 'Show analysis ▼'}
          </button>
          {expanded && (
            <p className="mt-2 text-sm text-gray-400 leading-relaxed border-l-2 border-gray-700 pl-3">
              {alert.explanation}
            </p>
          )}
        </div>
      )}

      <div className="flex items-center justify-between">
        <p className="text-xs text-gray-600">
          {alert.created_at
            ? new Date(alert.created_at).toLocaleDateString('en-US',
                { month: 'short', day: 'numeric' })
            : ''}
        </p>
        <FeedbackButtons alertId={alert.alert_id} />
      </div>
    </div>
  )
}

export default function AlertCard({ group }) {
  const { listing, signals } = group

  return (
    <div className="bg-gray-900 border border-gray-800 rounded-xl p-5 flex flex-col gap-3
                    hover:border-gray-700 transition-colors">

      {/* Listing header — shown once regardless of signal count */}
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="font-medium text-white truncate">{listing.address}</p>
          <p className="text-sm text-gray-400 mt-0.5">
            {listing.city} · {listing.zip_code}
          </p>
          <p className="text-xs text-gray-500 mt-0.5">
            {listing.sqft?.toLocaleString()} sqft · {listing.beds}bd / {listing.baths}ba
            {listing.days_on_market
              ? ` · ${listing.days_on_market} days on market`
              : ''}
          </p>
        </div>
        <div className="text-right shrink-0">
          <p className="text-xl font-semibold">{fmt(listing.price)}</p>
          {listing.price_per_sqft && (
            <p className="text-xs text-gray-500">
              ${Math.round(listing.price_per_sqft)}/sqft
            </p>
          )}
        </div>
      </div>

      {/* One section per signal */}
      {signals.map(alert => (
        <SignalSection key={alert.alert_id} alert={alert} />
      ))}
    </div>
  )
}
