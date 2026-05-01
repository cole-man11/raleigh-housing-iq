import { useQuery } from '@tanstack/react-query'

const ALERT_LABELS = {
  undervalued_motivated: 'Undervalued + Motivated',
  undervalued:           'Undervalued',
  price_drop_momentum:   'Price Drop',
  stale_listing:         'Stale Listing',
}

async function fetchMetrics() {
  const res = await fetch('/api/metrics')
  if (!res.ok) throw new Error('Failed to fetch metrics')
  return res.json()
}

function RateCell({ value, warn }) {
  if (value == null) return <td className="px-4 py-3 text-center text-gray-600">—</td>
  const highlight = warn && parseFloat(value) > 15
  return (
    <td className={`px-4 py-3 text-center font-mono text-sm
      ${highlight ? 'text-red-400 font-semibold' : 'text-gray-300'}`}>
      {value}%
    </td>
  )
}

export default function Metrics() {
  const { data, isLoading, isError } = useQuery({
    queryKey: ['metrics'],
    queryFn: fetchMetrics,
    refetchInterval: 60 * 1000,
  })

  const rows = data?.signal_performance ?? []

  return (
    <div className="min-h-screen bg-gray-950">
      <header className="border-b border-gray-800 px-6 py-4">
        <div className="max-w-3xl mx-auto">
          <h1 className="text-lg font-semibold tracking-tight">Signal Performance</h1>
          <p className="text-xs text-gray-500 mt-0.5">
            v2 signals only · feedback rates since Phase 5 launch
          </p>
        </div>
      </header>

      <main className="max-w-3xl mx-auto px-6 py-8">

        {isLoading && (
          <div className="flex justify-center py-20">
            <div className="w-6 h-6 border-2 border-gray-600 border-t-gray-300 rounded-full animate-spin" />
          </div>
        )}

        {isError && (
          <p className="text-sm text-gray-500 text-center py-20">
            Could not load metrics. Make sure the API is running.
          </p>
        )}

        {!isLoading && !isError && rows.length === 0 && (
          <div className="text-center py-20 text-gray-500">
            <p className="text-sm">No feedback data yet.</p>
            <p className="text-xs mt-1">
              Save, dismiss, or flag alerts in the feed to start collecting metrics.
            </p>
          </div>
        )}

        {rows.length > 0 && (
          <div className="overflow-x-auto rounded-xl border border-gray-800">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-gray-800 text-xs text-gray-500 uppercase tracking-wide">
                  <th className="px-4 py-3 text-left">Signal Type</th>
                  <th className="px-4 py-3 text-center">Alerts</th>
                  <th className="px-4 py-3 text-center">Saved</th>
                  <th className="px-4 py-3 text-center">Dismissed</th>
                  <th className="px-4 py-3 text-center">Flagged</th>
                  <th className="px-4 py-3 text-left">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-800">
                {rows.map(row => (
                  <tr key={row.alert_type} className="hover:bg-gray-900 transition-colors">
                    <td className="px-4 py-3 font-medium text-white">
                      {ALERT_LABELS[row.alert_type] ?? row.alert_type}
                    </td>
                    <td className="px-4 py-3 text-center text-gray-300 font-mono">
                      {row.total_alerts}
                    </td>
                    <RateCell value={row.save_rate_pct} />
                    <td className="px-4 py-3 text-center font-mono text-sm text-gray-300">
                      {row.dismisses != null
                        ? `${Math.round(row.dismisses / row.total_alerts * 100)}%`
                        : '—'}
                    </td>
                    <RateCell value={row.flag_rate_pct} warn />
                    <td className="px-4 py-3 text-xs">
                      {row.recommendation === 'OK'
                        ? <span className="text-emerald-500">✓ OK</span>
                        : <span className="text-red-400">{row.recommendation}</span>
                      }
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {/* Threshold reference */}
        <div className="mt-8 rounded-xl border border-gray-800 p-5">
          <h2 className="text-sm font-medium text-gray-300 mb-3">Threshold Reference</h2>
          <div className="space-y-2 text-xs text-gray-500">
            <div className="flex justify-between">
              <span>Undervalued gap minimum</span>
              <span className="font-mono text-gray-400">MAPE × 1.5 (dynamic)</span>
            </div>
            <div className="flex justify-between">
              <span>Undervalued model gate</span>
              <span className="font-mono text-gray-400">MAPE &lt; 15%</span>
            </div>
            <div className="flex justify-between">
              <span>Stale listing DOM multiplier</span>
              <span className="font-mono text-gray-400">1.75× zip median</span>
            </div>
            <div className="flex justify-between">
              <span>Price drop momentum</span>
              <span className="font-mono text-gray-400">2+ drops, 30 days, &gt;3% total</span>
            </div>
            <div className="flex justify-between">
              <span>Composite minimum score</span>
              <span className="font-mono text-gray-400">0.08</span>
            </div>
            <div className="flex justify-between border-t border-gray-800 pt-2 mt-2">
              <span>Flag rate threshold (triggers recommendation)</span>
              <span className="font-mono text-amber-500">&gt; 15%</span>
            </div>
          </div>
        </div>

      </main>
    </div>
  )
}
