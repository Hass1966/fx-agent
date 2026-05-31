import { useEffect, useState } from "react";
import { api } from "../api/client";

export function ModeToggle() {
  const [mode, setMode] = useState<"supervised" | "autonomous" | "?">("?");
  const [signalMode, setSignalMode] = useState<string>("?");
  useEffect(() => {
    api.mode().then((m: any) => {
      setMode(m.mode as any);
      if (m.signal_mode) setSignalMode(m.signal_mode);
    });
  }, []);
  const toggle = async () => {
    const next = mode === "autonomous" ? "supervised" : "autonomous";
    const m: any = await api.setMode(next);
    setMode(m.mode as any);
    if (m.signal_mode) setSignalMode(m.signal_mode);
  };
  const dot =
    mode === "autonomous"
      ? "bg-emerald-500"
      : mode === "supervised"
        ? "bg-amber-400"
        : "bg-slate-500";
  const signalLabel =
    signalMode === "baseline_ai" ? "AI" : signalMode === "ensemble" ? "ens" : "?";
  const signalColor =
    signalMode === "baseline_ai"
      ? "text-purple-300 border-purple-700"
      : "text-slate-400 border-slate-700";
  return (
    <div className="flex items-center gap-2">
      <span
        title={`signal source: ${signalMode}`}
        className={`text-[10px] font-mono px-1.5 py-0.5 rounded border ${signalColor}`}
      >
        {signalLabel}
      </span>
      <button
        onClick={toggle}
        className="text-xs font-mono px-2 py-1 rounded border border-slate-700 hover:border-slate-500 flex items-center gap-2"
      >
        <span className={`h-2 w-2 rounded-full ${dot}`} />
        {mode}
      </button>
    </div>
  );
}
