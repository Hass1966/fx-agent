import type { ReactNode } from "react";

export type TileTone =
  | "neutral" | "equity" | "pnl_up" | "pnl_dn" | "positions"
  | "decisions" | "mode_auto" | "mode_super" | "warn" | "alarm" | "healthy";

const TONE_BG: Record<TileTone, string> = {
  neutral:   "from-slate-800/40 to-slate-900/60 border-slate-700/60",
  equity:    "from-emerald-900/30 to-slate-900/60 border-emerald-700/40",
  pnl_up:    "from-emerald-900/40 to-slate-900/60 border-emerald-600/60",
  pnl_dn:    "from-red-900/30 to-slate-900/60 border-red-700/50",
  positions: "from-blue-900/30 to-slate-900/60 border-blue-700/40",
  decisions: "from-purple-900/30 to-slate-900/60 border-purple-700/40",
  mode_auto: "from-emerald-900/30 to-slate-900/60 border-emerald-700/40",
  mode_super:"from-amber-900/30 to-slate-900/60 border-amber-700/40",
  warn:      "from-amber-900/30 to-slate-900/60 border-amber-700/50",
  alarm:     "from-red-950/40 to-slate-900/60 border-red-600/70",
  healthy:   "from-emerald-900/30 to-slate-900/60 border-emerald-700/40",
};

const TONE_STRIPE: Record<TileTone, string> = {
  neutral:   "bg-slate-500",
  equity:    "bg-emerald-400",
  pnl_up:    "bg-emerald-400",
  pnl_dn:    "bg-red-400",
  positions: "bg-blue-400",
  decisions: "bg-purple-400",
  mode_auto: "bg-emerald-400",
  mode_super:"bg-amber-400",
  warn:      "bg-amber-400",
  alarm:     "bg-red-400",
  healthy:   "bg-emerald-400",
};

const TONE_NUMBER: Record<TileTone, string> = {
  neutral:   "text-slate-100",
  equity:    "text-emerald-100",
  pnl_up:    "text-emerald-200",
  pnl_dn:    "text-red-200",
  positions: "text-blue-100",
  decisions: "text-purple-100",
  mode_auto: "text-emerald-200",
  mode_super:"text-amber-200",
  warn:      "text-amber-100",
  alarm:     "text-red-200",
  healthy:   "text-emerald-200",
};

export function KpiTile({
  label, value, sub, tone = "neutral", icon, accent,
}: {
  label: string;
  value: ReactNode;
  sub?: ReactNode;
  tone?: TileTone;
  icon?: ReactNode;
  accent?: ReactNode;
}) {
  return (
    <div
      className={`relative overflow-hidden rounded-xl border bg-gradient-to-br ${TONE_BG[tone]} shadow-tile px-4 py-3 sm:py-4 flex flex-col gap-1 min-w-0`}
    >
      <span className={`absolute left-0 top-0 bottom-0 w-1 ${TONE_STRIPE[tone]}`} />
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-1.5 min-w-0">
          {icon && <span className="text-slate-400 opacity-80">{icon}</span>}
          <span className="text-[11px] uppercase tracking-wider text-slate-400 truncate">
            {label}
          </span>
        </div>
        {accent}
      </div>
      <div className={`num text-2xl sm:text-3xl font-bold leading-tight ${TONE_NUMBER[tone]}`}>
        {value}
      </div>
      {sub != null && <div className="text-xs text-slate-400 truncate">{sub}</div>}
    </div>
  );
}
