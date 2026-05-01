import { NavLink } from 'react-router-dom'

export default function Nav() {
  const base   = 'px-4 py-2 text-sm rounded-lg transition-colors'
  const active = `${base} bg-gray-800 text-white`
  const idle   = `${base} text-gray-500 hover:text-gray-300`

  return (
    <nav className="border-b border-gray-800 px-6 py-2">
      <div className="max-w-3xl mx-auto flex gap-2">
        <NavLink to="/"        className={({ isActive }) => isActive ? active : idle}>
          Feed
        </NavLink>
        <NavLink to="/metrics" className={({ isActive }) => isActive ? active : idle}>
          Metrics
        </NavLink>
      </div>
    </nav>
  )
}
