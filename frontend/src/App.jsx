import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import AlertCard from './components/AlertCard'
import FilterBar from './components/FilterBar'
import StatsBar from './components/StatsBar'

async function fetchAlerts({ zipCode, signalType }) {
  const params = new URLSearchParams({ limit: 50 })
  if (zipCode)    params.set('zip_code',    zipCode)
  if (signalType) params.set('signal_type', signalType)
  const res = await fetch(`/alerts?${params}`)
  if (!res.ok) throw new Error('Failed to fetch alerts')
  return res.json()
}

// Group flat alert list into one entry per listing, each with all its signals
function groupByListing(alerts) {
  const map = new Map()
  for (const alert of alerts) {
    const id = alert.listing.id
    if (!map.has(id)) {
      map.set(id, { listing: alert.listing, signals: [] })
    }
    map.get(id).signals.push(alert)
  }
  return Array.from(map.values())
}

export default function App() {
  const [zipCode,    setZipCode]    = useState('')
  const [signalType, setSignalType] = useState('')

  const { data, isLoading, isError, dataUpdatedAt } = useQuery({
    queryKey: ['alerts', zipCode, signalType],
    queryFn:  () => fetchAlerts({ zipCode, signalType }),
    refetchInterval: 5 * 60 * 1000,
  })

  const grouped = groupByListing(data?.alerts ?? [])
  const total   = data?.total ?? 0

  return (
    <div className="min-h-screen bg-gray-950">
      <header className="px-6 py-4">
        <div className="max-w-3xl mx-auto flex items-center justify-between">
          <div>
            <h1 className="text-lg font-semibold tracking-tight">Raleigh Housing IQ</h1>
            <p className="text-xs text-gray-500 mt-0.5">Triangle market · active alerts</p>
          </div>
          <StatsBar total={grouped.length} lastUpdated={dataUpdatedAt} />
        </div>
      </header>

      <div className="max-w-3xl mx-auto px-6 py-4">
        <FilterBar
          zipCode={zipCode}       setZipCode={setZipCode}
          signalType={signalType} setSignalType={setSignalType}
        />
      </div>

      <main className="max-w-3xl mx-auto px-6 pb-16">
        {isLoading && (
          <div className="flex justify-center py-20">
            <div className="w-6 h-6 border-2 border-gray-600 border-t-gray-300
                            rounded-full animate-spin" />
          </div>
        )}

        {isError && (
          <div className="text-center py-20 text-gray-500">
            <p className="text-sm">Could not load alerts.</p>
            <p className="text-xs mt-1">Make sure the API is running at localhost:8000.</p>
          </div>
        )}

        {!isLoading && !isError && grouped.length === 0 && (
          <div className="text-center py-20 text-gray-500">
            <p className="text-sm">No alerts match your filters.</p>
            <p className="text-xs mt-1">Run the pipeline or clear your filters.</p>
          </div>
        )}

        <div className="flex flex-col gap-4">
          {grouped.map(group => (
            <AlertCard key={group.listing.id} group={group} />
          ))}
        </div>
      </main>
    </div>
  )
}
