import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Search } from "lucide-react";
import { api } from "../api/client";
import type { AuditEventItem } from "../types";
import { EmptyState, ErrorBanner, EvidenceDrawer, StatusBadge, formatTime } from "../components/ui";

export function AuditPage({ liveTick }: { liveTick: AuditEventItem | null }) {
  const [searchParams, setSearchParams] = useSearchParams();
  const [items, setItems] = useState<AuditEventItem[]>([]);
  const [severity, setSeverity] = useState(searchParams.get("severity") || "");
  const [eventType, setEventType] = useState(searchParams.get("type") || "");
  const [q, setQ] = useState(searchParams.get("q") || "");
  const [scope, setScope] = useState(searchParams.get("scope") || "normal");
  const [runId, setRunId] = useState(searchParams.get("run_id") || "");
  const [selected, setSelected] = useState<AuditEventItem | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const load = async () => {
    try {
      const res = await api.audit({
        severity: severity || undefined,
        type: eventType || undefined,
        q: q || undefined,
        scope: scope || "normal",
        run_id: runId || undefined,
        order: "desc",
        limit: 100,
      });
      setItems(res.items);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load audit events.");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    const t = window.setTimeout(() => void load(), 120);
    return () => window.clearTimeout(t);
  }, [severity, eventType, q, scope, runId]);

  useEffect(() => {
    if (liveTick && scope === "normal") {
      void load();
    }
  }, [liveTick?.seq]);

  const clearFilters = () => {
    setSeverity("");
    setEventType("");
    setQ("");
    setScope("normal");
    setRunId("");
    setSearchParams({});
  };

  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-xl font-bold text-ice-50">Audit Logs</h1>
        <p className="text-sm text-ice-400">
          Application append-only ordered record. Redacted of secrets, private keys, and session tokens.
        </p>
      </div>

      {error && <ErrorBanner message={error} onDismiss={() => setError(null)} />}

      <div className="flex flex-wrap gap-3">
        <div className="relative flex-1 min-w-[200px]">
          <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-ice-400" aria-hidden="true" />
          <input
            aria-label="Search audit events"
            className="input-field pl-9"
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="Search summary, reason code, actor…"
          />
        </div>
        <select
          aria-label="Filter by severity"
          className="input-field w-full sm:w-40"
          value={severity}
          onChange={(e) => setSeverity(e.target.value)}
        >
          <option value="">All severities</option>
          <option value="info">info</option>
          <option value="warning">warning</option>
          <option value="security">security</option>
        </select>
        <input
          aria-label="Filter by event type"
          className="input-field w-full sm:w-48"
          value={eventType}
          onChange={(e) => setEventType(e.target.value)}
          placeholder="Event type (e.g. task.)"
        />
        <button type="button" className="btn-secondary" onClick={clearFilters}>
          Clear filters
        </button>
      </div>

      {scope !== "normal" && (
        <div className="rounded-lg border border-amber-400/30 bg-amber-500/10 px-3 py-2 text-xs text-amber-200">
          Viewing isolated lab scope: <span className="font-mono">{scope}</span>
        </div>
      )}

      {loading ? (
        <p className="text-sm text-ice-400">Loading audit events…</p>
      ) : items.length === 0 ? (
        <EmptyState
          title="No matching audit events"
          description="Try clearing search or severity filters."
          action={
            <button type="button" className="btn-secondary" onClick={clearFilters}>
              Clear Filters
            </button>
          }
        />
      ) : (
        <div className="surface-card overflow-x-auto">
          <table className="w-full min-w-[680px] text-left text-xs">
            <thead className="bg-navy-900 text-ice-400">
              <tr>
                <th className="px-3 py-2.5">Seq</th>
                <th className="px-3 py-2.5">Severity</th>
                <th className="px-3 py-2.5">Type</th>
                <th className="px-3 py-2.5">Reason</th>
                <th className="px-3 py-2.5">Summary</th>
                <th className="px-3 py-2.5">Time</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-navy-700/60">
              {items.map((ev) => (
                <tr
                  key={ev.seq}
                  className="cursor-pointer hover:bg-navy-800/70"
                  onClick={() => setSelected(ev)}
                >
                  <td className="px-3 py-2 font-mono text-ice-400">#{ev.seq}</td>
                  <td className="px-3 py-2"><StatusBadge value={ev.severity} /></td>
                  <td className="px-3 py-2 font-mono text-cyanx-400">{ev.type}</td>
                  <td className="px-3 py-2 font-mono text-ice-200">{ev.reason_code}</td>
                  <td className="px-3 py-2 text-ice-100 max-w-md truncate">{ev.summary}</td>
                  <td className="px-3 py-2 whitespace-nowrap text-ice-400">{formatTime(ev.at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <EvidenceDrawer
        open={selected !== null}
        title={`Audit Event #${selected?.seq || ""}`}
        subtitle={selected?.type}
        onClose={() => setSelected(null)}
      >
        {selected && (
          <div className="space-y-3 text-xs">
            <div className="flex flex-wrap gap-2">
              <StatusBadge value={selected.severity} />
              <span className="rounded bg-navy-950 px-2 py-0.5 font-mono text-ice-200 border border-navy-700">
                {selected.reason_code}
              </span>
            </div>
            <p className="text-sm text-ice-100">{selected.summary}</p>
            <div className="space-y-1 rounded-lg border border-navy-700 bg-navy-950 p-3 font-mono text-[11px] break-all">
              <div><span className="text-ice-400">scope_id:</span> {selected.scope_id}</div>
              <div><span className="text-ice-400">actor:</span> {selected.actor_kind} / {selected.actor_id}</div>
              <div><span className="text-ice-400">task_id:</span> {selected.task_id || "—"}</div>
              <div><span className="text-ice-400">evidence_ref:</span> {selected.evidence_ref || "—"}</div>
              <div><span className="text-ice-400">at:</span> {selected.at}</div>
            </div>
            {selected.details && (
              <div>
                <h4 className="mb-1 text-ice-400">Redacted Details</h4>
                <pre className="overflow-x-auto rounded-lg border border-navy-700 bg-navy-950 p-3 font-mono text-[11px] text-ice-200">
                  {JSON.stringify(selected.details, null, 2)}
                </pre>
              </div>
            )}
          </div>
        )}
      </EvidenceDrawer>
    </div>
  );
}
