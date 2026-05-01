import { useState } from 'react'

const ACTIONS = [
  { key: 'save',     label: 'Save',    style: 'hover:bg-emerald-800 hover:text-emerald-300' },
  { key: 'dismiss',  label: 'Dismiss', style: 'hover:bg-gray-700    hover:text-gray-200'    },
  { key: 'negative', label: 'Flag',    style: 'hover:bg-red-900     hover:text-red-300'     },
]

export default function FeedbackButtons({ alertId }) {
  const [submitted, setSubmitted] = useState(null)
  const [loading, setLoading] = useState(false)

  async function handleAction(action) {
    if (submitted || loading) return
    setLoading(true)
    try {
      await fetch('/feedback', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ alert_id: alertId, action }),
      })
      setSubmitted(action)
    } catch (e) {
      console.error('Feedback error', e)
    } finally {
      setLoading(false)
    }
  }

  if (submitted) {
    const label = ACTIONS.find(a => a.key === submitted)?.label ?? submitted
    return <p className="text-xs text-gray-500 italic">Marked as: {label}</p>
  }

  return (
    <div className="flex gap-2">
      {ACTIONS.map(({ key, label, style }) => (
        <button
          key={key}
          onClick={() => handleAction(key)}
          disabled={loading}
          className={`px-3 py-1 text-xs rounded border border-gray-700 text-gray-400
            transition-colors disabled:opacity-40 ${style}`}
        >
          {label}
        </button>
      ))}
    </div>
  )
}
