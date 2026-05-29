import { NavLink, Outlet } from "react-router-dom";
import { ModeToggle } from "./components/ModeToggle";
import { KillSwitchBadge } from "./components/KillSwitchBadge";

const navItems = [
  { to: "/", label: "Dashboard" },
  { to: "/pairs", label: "Pairs" },
  { to: "/decisions", label: "Decisions" },
  { to: "/research", label: "Research" },
  { to: "/settings", label: "Settings" },
];

export default function App() {
  return (
    <div className="min-h-screen flex flex-col">
      <header className="border-b border-slate-800 bg-slate-900/80 backdrop-blur sticky top-0 z-10">
        <div className="max-w-7xl mx-auto px-4 py-3 flex items-center gap-6">
          <div className="font-mono text-sm tracking-tight">
            <span className="text-emerald-400">fx</span>-agent
          </div>
          <nav className="flex gap-3 text-sm">
            {navItems.map((n) => (
              <NavLink
                key={n.to}
                to={n.to}
                end={n.to === "/"}
                className={({ isActive }) =>
                  `px-2 py-1 rounded ${
                    isActive
                      ? "bg-slate-800 text-emerald-300"
                      : "text-slate-300 hover:text-white"
                  }`
                }
              >
                {n.label}
              </NavLink>
            ))}
          </nav>
          <div className="ml-auto flex items-center gap-3">
            <KillSwitchBadge />
            <ModeToggle />
          </div>
        </div>
      </header>
      <main className="flex-1 max-w-7xl mx-auto w-full px-4 py-6">
        <Outlet />
      </main>
      <footer className="border-t border-slate-800 px-4 py-2 text-xs text-slate-500 font-mono">
        paper-trading • OANDA practice • base ccy GBP
      </footer>
    </div>
  );
}
