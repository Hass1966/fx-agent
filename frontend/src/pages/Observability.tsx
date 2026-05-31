import { useMemo, useState } from "react";

type Dashboard = {
  uid: string;
  slug: string;
  title: string;
};

// Grafana derives the slug from the dashboard title but happily accepts a
// placeholder if we only care about the UID — see /d/<uid>/x.
const DASHBOARDS: Dashboard[] = [
  { uid: "fx-pnl",       slug: "fx-agent-01-trading-pandl-gbp", title: "01 Trading P&L (GBP)" },
  { uid: "fx-decisions", slug: "fx-agent-02-agent-decisions",   title: "02 Agent Decisions" },
  { uid: "fx-risk",      slug: "fx-agent-04-risk-and-bias",     title: "04 Risk & Bias" },
  { uid: "fx-model",     slug: "fx-agent-03-model-quality",     title: "03 Model Quality" },
  { uid: "fx-health",    slug: "fx-agent-00-system-health",     title: "00 System Health" },
];

// Build the Grafana base URL from the browser's hostname so it works
// both over LAN (`192.168.68.117:3003`) and SSH tunnel (`localhost:3003`).
function useGrafanaBase(): string {
  return useMemo(() => {
    const host =
      typeof window !== "undefined" ? window.location.hostname : "localhost";
    return `http://${host}:3003`;
  }, []);
}

function dashboardUrl(base: string, d: Dashboard, kiosk = true): string {
  const params = new URLSearchParams({
    theme: "dark",
    refresh: "30s",
  });
  if (kiosk) params.set("kiosk", "tv");
  return `${base}/d/${d.uid}/${d.slug}?${params.toString()}`;
}

export default function Observability() {
  const base = useGrafanaBase();
  const [active, setActive] = useState<Dashboard>(DASHBOARDS[0]);

  return (
    <div className="space-y-4">
      <header className="flex items-center gap-2 flex-wrap">
        <h1 className="text-xl font-mono">observability</h1>
        <span className="text-xs text-slate-500 ml-2">
          embedded Grafana (anonymous viewer)
        </span>
        <a
          href={`${base}/d/${active.uid}/${active.slug}?theme=dark`}
          target="_blank"
          rel="noreferrer"
          className="ml-auto text-xs px-2 py-1 border border-slate-700 rounded hover:bg-slate-800"
        >
          open in new tab ↗
        </a>
      </header>

      <nav className="flex gap-1 flex-wrap text-xs">
        {DASHBOARDS.map((d) => (
          <button
            key={d.uid}
            onClick={() => setActive(d)}
            className={`px-2 py-1 rounded font-mono border ${
              active.uid === d.uid
                ? "bg-emerald-900/40 border-emerald-700 text-emerald-200"
                : "border-slate-700 text-slate-400 hover:bg-slate-800"
            }`}
          >
            {d.title}
          </button>
        ))}
      </nav>

      <div className="rounded border border-slate-800 bg-slate-950 overflow-hidden">
        <iframe
          key={active.uid}
          src={dashboardUrl(base, active, true)}
          title={active.title}
          className="w-full"
          style={{ height: "calc(100vh - 220px)", border: 0 }}
        />
      </div>

      <p className="text-xs text-slate-500">
        Embed mode (kiosk=tv) hides Grafana's chrome. If a panel looks empty,
        the underlying metric hasn't been written yet — most fill in after
        the agent loop has ticked a few times.
      </p>
    </div>
  );
}
