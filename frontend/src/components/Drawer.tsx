import { useEffect, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";

/**
 * Drawer — bottom sheet on mobile, side panel on desktop.
 *  - ESC + backdrop click + close-X all dismiss
 *  - body scroll is locked while open
 *  - optional `explain` slot toggled by a header button (the "what do these
 *    numbers mean" pattern)
 *  - mounted via Portal so it escapes any parent overflow
 */
export function Drawer({
  open,
  onClose,
  title,
  subtitle,
  children,
  explain,
}: {
  open: boolean;
  onClose: () => void;
  title: string;
  subtitle?: ReactNode;
  children: ReactNode;
  /** Optional "Explain" panel — rendered when the toggle is on. */
  explain?: ReactNode;
}) {
  const [showExplain, setShowExplain] = useState(false);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    document.addEventListener("keydown", onKey);
    const prev = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      document.removeEventListener("keydown", onKey);
      document.body.style.overflow = prev;
    };
  }, [open, onClose]);

  // Reset explain toggle on each open so we don't surprise the user
  useEffect(() => {
    if (open) setShowExplain(false);
  }, [open]);

  if (!open) return null;

  return createPortal(
    <div className="fixed inset-0 z-50 flex md:items-center md:justify-end" role="dialog" aria-modal="true">
      <button
        aria-label="Close"
        onClick={onClose}
        className="absolute inset-0 bg-black/60 backdrop-blur-sm"
      />

      <div
        className="
          relative w-full max-w-2xl md:max-w-xl
          bg-slate-950 border border-slate-800
          md:rounded-2xl md:my-6 md:mr-6 md:max-h-[90vh]
          rounded-t-2xl
          flex flex-col
          max-h-[92vh] mt-auto md:mt-0
          shadow-2xl
        "
        style={{
          paddingBottom: "env(safe-area-inset-bottom)",
        }}
      >
        {/* mobile grab-handle */}
        <div className="md:hidden flex justify-center py-1.5">
          <div className="w-10 h-1 rounded-full bg-slate-700" />
        </div>

        <header className="flex items-center gap-3 border-b border-slate-800 px-4 py-3">
          <div className="flex-1 min-w-0">
            <div className="text-lg font-semibold text-slate-100">{title}</div>
            {subtitle && <div className="text-xs text-slate-400 mt-0.5">{subtitle}</div>}
          </div>
          {explain && (
            <button
              onClick={() => setShowExplain((s) => !s)}
              className={`text-xs px-2 py-1 rounded border ${
                showExplain
                  ? "border-amber-600 text-amber-300 bg-amber-900/20"
                  : "border-slate-700 text-slate-400 hover:text-slate-200"
              }`}
            >
              {showExplain ? "hide explain" : "what do these mean?"}
            </button>
          )}
          <button
            onClick={onClose}
            className="text-slate-400 hover:text-slate-100 w-9 h-9 grid place-items-center rounded"
            aria-label="Close"
          >
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" className="w-5 h-5">
              <path d="M6 6l12 12M18 6L6 18" />
            </svg>
          </button>
        </header>

        <div className="flex-1 overflow-y-auto px-4 py-4 space-y-4">
          {showExplain && explain && (
            <div className="rounded-lg border border-amber-700/40 bg-amber-950/20 p-3 text-[14px] text-amber-100 leading-relaxed space-y-2">
              {explain}
            </div>
          )}
          {children}
        </div>
      </div>
    </div>,
    document.body,
  );
}

/** Helper for tiny labelled rows used a lot inside drawers. */
export function KV({
  k,
  v,
  mono = true,
  tone,
}: {
  k: ReactNode;
  v: ReactNode;
  mono?: boolean;
  tone?: "good" | "bad" | "warn";
}) {
  const cls =
    tone === "good"
      ? "text-emerald-300"
      : tone === "bad"
        ? "text-red-300"
        : tone === "warn"
          ? "text-amber-300"
          : "text-slate-100";
  return (
    <div className="flex items-baseline justify-between gap-3 py-1 border-b border-slate-800/70">
      <span className="text-xs text-slate-400">{k}</span>
      <span className={`${mono ? "num" : ""} text-sm ${cls}`}>{v}</span>
    </div>
  );
}
