import { usePolling } from "../hooks/usePolling";
import { api } from "../api/client";

export function KillSwitchBadge() {
  const { data } = usePolling(api.killSwitch, 5000);
  if (!data) return null;
  const active = data.active;
  const toggle = async () => {
    if (active) {
      if (confirm("Reset kill switch? trading will resume")) {
        await api.killSwitchAction("reset", "ui reset");
      }
    } else if (confirm("Trip kill switch and pause trading?")) {
      await api.killSwitchAction("trip", "ui trip");
    }
  };
  return (
    <button
      onClick={toggle}
      className={`text-xs font-mono px-2 py-1 rounded border ${
        active
          ? "border-red-600 text-red-400 bg-red-950/40"
          : "border-slate-700 text-slate-400 hover:border-slate-500"
      }`}
    >
      kill: {active ? "ACTIVE" : "off"}
    </button>
  );
}
