/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  darkMode: "class",
  theme: {
    extend: {
      fontFamily: {
        // Numbers, tickers, code — tabular, slab-clean.
        mono: [
          "JetBrains Mono",
          "ui-monospace",
          "SFMono-Regular",
          "Menlo",
          "monospace",
        ],
        // Body text — modern sans, system-first so no font load.
        sans: [
          "system-ui",
          "-apple-system",
          "BlinkMacSystemFont",
          "Segoe UI",
          "Roboto",
          "Helvetica Neue",
          "Arial",
          "sans-serif",
        ],
      },
      fontSize: {
        // A touch larger baseline — body 15px not 14, numbers easier to read.
        base: ["15px", { lineHeight: "1.55" }],
        sm: ["13px", { lineHeight: "1.5" }],
        xs: ["12px", { lineHeight: "1.45" }],
      },
      colors: {
        // Reusable accent shades so the same blue means the same thing
        // across tiles. Names match the category, not the hex.
        accent: {
          equity: "#10b981",     // emerald
          pnl_up: "#34d399",     // brighter emerald (positive P&L)
          pnl_dn: "#f87171",     // soft red (negative P&L)
          positions: "#3b82f6",  // blue
          decisions: "#a855f7",  // purple
          risk: "#f59e0b",       // amber
          danger: "#ef4444",     // hard red
          mode_auto: "#10b981",
          mode_super: "#f59e0b",
        },
      },
      boxShadow: {
        tile: "0 1px 0 rgba(255,255,255,0.04) inset, 0 4px 16px -8px rgba(0,0,0,0.5)",
      },
    },
  },
  plugins: [],
};
