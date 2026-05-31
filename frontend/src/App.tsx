import { NavLink, Outlet } from "react-router-dom";
import { BottomNav } from "./components/BottomNav";
import { KillSwitchBadge } from "./components/KillSwitchBadge";
import { ModeToggle } from "./components/ModeToggle";
import { ThemeToggle } from "./components/ThemeToggle";

// Full nav: shown on desktop top bar. The mobile bottom tab bar has the 5
// most important destinations; the rest stay reachable via direct URL or
// from the More tab → Settings page.
const navItems = [
  { to: "/", label: "Guide" },
  { to: "/dashboard", label: "Dashboard" },
  { to: "/pairs", label: "Pairs" },
  { to: "/decisions", label: "Decisions" },
  { to: "/backtest", label: "Backtest" },
  { to: "/observability", label: "Observability" },
  { to: "/research", label: "Research" },
  { to: "/settings", label: "Settings" },
];

export default function App() {
  return (
    <div className="min-h-screen flex flex-col">
      <header
        className="border-b border-slate-800 bg-slate-900/80 backdrop-blur sticky top-0 z-10"
        style={{ paddingTop: "env(safe-area-inset-top)" }}
      >
        <div className="max-w-7xl mx-auto px-3 sm:px-4 py-2 sm:py-3 flex items-center gap-3 sm:gap-6">
          <div className="font-mono text-sm tracking-tight whitespace-nowrap">
            <span className="text-emerald-400">fx</span>-agent
          </div>
          {/* desktop nav — hidden on mobile (the bottom tab bar takes over) */}
          <nav className="hidden md:flex gap-2 lg:gap-3 text-sm overflow-x-auto no-scrollbar">
            {navItems.map((n) => (
              <NavLink
                key={n.to}
                to={n.to}
                end={n.to === "/"}
                className={({ isActive }) =>
                  `px-2 py-1 rounded whitespace-nowrap ${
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
          <div className="ml-auto flex items-center gap-2">
            <KillSwitchBadge />
            <ModeToggle />
            <ThemeToggle />
          </div>
        </div>
      </header>

      {/* Bottom padding leaves room for the mobile tab bar */}
      <main className="flex-1 max-w-7xl mx-auto w-full px-3 sm:px-4 py-4 sm:py-6 pb-24 md:pb-6">
        <Outlet />
      </main>

      <footer className="hidden md:block border-t border-slate-800 px-4 py-2 text-xs text-slate-500 font-mono">
        paper-trading • OANDA practice • base ccy GBP
      </footer>

      <BottomNav />
    </div>
  );
}
