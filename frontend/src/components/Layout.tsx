// kept as a named export so pages can compose if needed (header lives in App.tsx)
export function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section>
      <h2 className="text-xs uppercase tracking-wider text-slate-500 mb-2 font-mono">
        {title}
      </h2>
      {children}
    </section>
  );
}
