import { PairsTable } from "../components/PairsTable";

export default function Pairs() {
  return (
    <div className="space-y-4">
      <h1 className="text-xl font-mono">pairs</h1>
      <p className="text-sm text-slate-400">
        Toggle which pairs the agent trades. Add new pairs with OANDA-style
        symbols (e.g. <span className="font-mono">EUR_GBP</span>).
      </p>
      <PairsTable />
    </div>
  );
}
