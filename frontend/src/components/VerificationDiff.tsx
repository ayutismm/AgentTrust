import type { Discrepancy } from "../types";

export function VerificationDiff({ discrepancies }: { discrepancies: Discrepancy[] }) {
  if (discrepancies.length === 0) {
    return (
      <p className="rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-3 py-2 text-xs text-emerald-200">
        Independent integer recomputation confirmed zero discrepancies against frozen input data.
      </p>
    );
  }
  return (
    <div className="overflow-x-auto rounded-lg border border-red-500/40 bg-red-950/30">
      <table className="w-full min-w-[520px] text-left text-xs">
        <thead className="bg-red-950/60 text-red-200">
          <tr>
            <th className="px-3 py-2">Quote</th>
            <th className="px-3 py-2">Field</th>
            <th className="px-3 py-2">Submitted</th>
            <th className="px-3 py-2">Expected</th>
            <th className="px-3 py-2">Rule</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-red-500/20 font-mono">
          {discrepancies.map((d, idx) => (
            <tr key={idx}>
              <td className="px-3 py-2 text-red-100">{d.quote_id ?? "—"}</td>
              <td className="px-3 py-2 text-red-100">{d.field}</td>
              <td className="px-3 py-2 text-red-300 font-semibold">{JSON.stringify(d.submitted)}</td>
              <td className="px-3 py-2 text-emerald-300 font-semibold">{JSON.stringify(d.expected)}</td>
              <td className="px-3 py-2 text-amber-300">{d.rule}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
