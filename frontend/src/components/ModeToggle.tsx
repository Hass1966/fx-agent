import { useEffect, useState } from "react";
import { api } from "../api/client";

export function ModeToggle() {
  const [mode, setMode] = useState<"supervised" | "autonomous" | "?">("?");
  useEffect(() => {
    api.mode().then((m) => setMode(m.mode as any));
  }, []);
  const toggle = async () => {
    const next = mode === "autonomous" ? "supervised" : "autonomous";
    const m = await api.setMode(next);
    setMode(m.mode as any);
  };
  const dot =
    mode === "autonomous"
      ? "bg-emerald-500"
      : mode === "supervised"
        ? "bg-amber-400"
        : "bg-slate-500";
  return (
    <button
      onClick={toggle}
      className="text-xs font-mono px-2 py-1 rounded border border-slate-700 hover:border-slate-500 flex items-center gap-2"
    >
      <span className={`h-2 w-2 rounded-full ${dot}`} />
      {mode}
    </button>
  );
}
