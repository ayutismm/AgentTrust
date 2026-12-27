import { CheckCircle2, XCircle } from "lucide-react";
import type { DiscoveryRecord } from "../types";

export function DiscoveryTable({ discovery }: { discovery: DiscoveryRecord }) {
  return (
    <div className="surface-card overflow-hidden">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-navy-700 px-4 py-3">
        <div>
          <h4 className="text-sm font-semibold text-ice-50">
            Search for <span className="capitalize text-cyanx-400">{discovery.target_role}</span>{" "}
            <span className="text-xs font-normal text-ice-400">(initiated by {discovery.initiator})</span>
          </h4>
          <p className="mt-0.5 text-xs text-ice-400">
            Required ops: <span className="font-mono">{discovery.request.required_operations.join(", ")}</span> · Min rep:{" "}
            <span className="tabular-nums font-semibold text-ice-200">{discovery.request.min_reputation}</span>
            {discovery.tie_break !== "none" && ` · Tie-break: ${discovery.tie_break}`}
          </p>
        </div>
      </div>
      <div className="overflow-x-auto">
        <table className="w-full min-w-[600px] text-left text-xs">
          <thead className="bg-navy-900 text-ice-400">
            <tr>
              <th className="px-4 py-2">Candidate</th>
              <th className="px-3 py-2">Rep</th>
              <th className="px-3 py-2">Pref Cov</th>
              <th className="px-3 py-2">Rank Score</th>
              <th className="px-4 py-2">Decision &amp; Reason</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-navy-700/60">
            {discovery.candidates.map((c) => (
              <tr key={c.agent_id} className={c.selected ? "bg-emerald-500/10" : ""}>
                <td className="px-4 py-2.5">
                  <div className="font-medium text-ice-50">{c.name}</div>
                  <div className="font-mono text-[11px] text-ice-400">{c.owner_name}</div>
                </td>
                <td className="px-3 py-2.5 tabular-nums font-semibold text-ice-50">{c.reputation}</td>
                <td className="px-3 py-2.5 tabular-nums text-ice-200">{c.preferred_coverage_display}%</td>
                <td className="px-3 py-2.5 tabular-nums font-mono text-ice-200">
                  {c.eligible ? c.rank_display : <span className="text-ice-400 line-through">{c.potential_rank_display}</span>}
                </td>
                <td className="px-4 py-2.5">
                  {c.selected ? (
                    <span className="inline-flex items-center gap-1 font-semibold text-emerald-300">
                      <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" /> Selected
                    </span>
                  ) : c.eligible ? (
                    <span className="text-ice-200">Eligible (runner-up)</span>
                  ) : (
                    <div className="flex flex-wrap gap-1">
                      {c.exclusion_reasons.map((reason) => (
                        <span
                          key={reason}
                          className="inline-flex items-center gap-1 rounded border border-red-500/30 bg-red-500/10 px-1.5 py-0.5 font-mono text-[10px] text-red-300"
                        >
                          <XCircle className="h-3 w-3" aria-hidden="true" />
                          {reason}
                        </span>
                      ))}
                    </div>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
