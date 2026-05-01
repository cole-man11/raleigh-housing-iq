const SIGNAL_OPTIONS = [
  { value: '',                   label: 'All signals'   },
  { value: 'undervalued',        label: 'Undervalued'   },
  { value: 'price_drop_momentum',label: 'Price Drop'    },
  { value: 'stale_listing',      label: 'Stale Listing' },
]

export default function FilterBar({ zipCode, setZipCode, signalType, setSignalType }) {
  return (
    <div className="flex flex-wrap gap-3">
      <input
        type="text"
        placeholder="Filter by ZIP"
        value={zipCode}
        onChange={e => setZipCode(e.target.value.trim())}
        maxLength={5}
        className="px-3 py-1.5 text-sm bg-gray-800 border border-gray-700 rounded-lg
                   text-gray-200 placeholder-gray-500 focus:outline-none focus:border-gray-500
                   w-32"
      />
      <select
        value={signalType}
        onChange={e => setSignalType(e.target.value)}
        className="px-3 py-1.5 text-sm bg-gray-800 border border-gray-700 rounded-lg
                   text-gray-200 focus:outline-none focus:border-gray-500"
      >
        {SIGNAL_OPTIONS.map(o => (
          <option key={o.value} value={o.value}>{o.label}</option>
        ))}
      </select>
    </div>
  )
}
