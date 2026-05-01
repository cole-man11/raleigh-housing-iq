const SIGNAL_STYLES = {
  undervalued_motivated:  'bg-emerald-900 text-emerald-300 ring-emerald-700',
  undervalued:            'bg-emerald-900 text-emerald-300 ring-emerald-700',
  price_drop_momentum:    'bg-amber-900   text-amber-300   ring-amber-700',
  stale_listing:          'bg-sky-900     text-sky-300     ring-sky-700',
}

const SIGNAL_LABELS = {
  undervalued_motivated:  'Undervalued + Motivated',
  undervalued:            'Undervalued',
  price_drop_momentum:    'Price Drop',
  stale_listing:          'Stale Listing',
}

export default function SignalBadge({ type }) {
  const styles = SIGNAL_STYLES[type] ?? 'bg-gray-800 text-gray-300 ring-gray-600'
  const label  = SIGNAL_LABELS[type] ?? type
  return (
    <span className={`inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-medium ring-1 ${styles}`}>
      {label}
    </span>
  )
}
