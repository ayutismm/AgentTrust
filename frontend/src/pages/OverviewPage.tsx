import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Activity, ArrowRight, Bot, CheckCircle2, PlayCircle, ShieldAlert } from "lucide-react";
import { api } from "../api/client";
import type { AuditEventItem, NetworkOverview } from "../types";
import { NetworkGraph } from "../components/NetworkGraph";
import { EmptyState, ErrorBanner, StatusBadge, formatTime } from "../components/ui";

export function OverviewPage({ liveTick }: { liveTick: AuditEventItem | null }) {
  const [data, setData] = useState<NetworkOverview | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const load = async () => {
    try {
      const res = await api.network();
      setData(res);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load network overview.");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void load();
  }, [liveTick?.seq]);

  if (loading && !data) {
    return <p className="text-sm text-ice-400">Loading network overview…</p>;
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-ice-50">Network Overview</h1>
          <p className="text-sm text-ice-400">
            Normal scope summary · Real-time state strictly backed by SQLite audit records.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Link to="/tasks" className="btn-primary">
            <PlayCircle className="h-4 w-4" aria-hidden="true" />
            New Evaluation Task
          </Link>
          <Link to="/lab" className="btn-secondary">
            <ShieldAlert className="h-4 w-4" aria-hidden="true" />
            Security Lab
          </Link>
        </div>
      </div>

      {error && <ErrorBanner message={error} onDismiss={() => setError(null)} />}

      {data && (
        <>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <div className="surface-card p-4">
              <div className="flex items-center justify-between text-xs text-ice-400">
                <span>Registered / Active Agents</span>
                <Bot className="h-4 w-4 text-cyanx-400" aria-hidden="true" />
              </div>
              <div className="mt-2 text-2xl font-bold tabular-nums text-ice-50">
                {data.counts.agents_active} <span className="text-sm font-normal text-ice-400">/ {data.counts.agents_total}</span>
              </div>
            </div>
            <div className="surface-card p-4">
              <div className="flex items-center justify-between text-xs text-ice-400">
                <span>Running Tasks</span>
                <Activity className="h-4 w-4 text-cyanx-400" aria-hidden="true" />
              </div>
              <div className="mt-2 text-2xl font-bold tabular-nums text-ice-50">{data.counts.tasks_running}</div>
            </div>
            <div className="surface-card p-4">
              <div className="flex items-center justify-between text-xs text-ice-400">
                <span>Completed Tasks</span>
                <CheckCircle2 className="h-4 w-4 text-emerald-400" aria-hidden="true" />
              </div>
              <div className="mt-2 text-2xl font-bold tabular-nums text-ice-50">{data.counts.tasks_completed}</div>
            </div>
            <div className="surface-card p-4">
              <div className="flex items-center justify-between text-xs text-ice-400">
                <span>Normal-Scope Incidents</span>
                <ShieldAlert className="h-4 w-4 text-amber-400" aria-hidden="true" />
              </div>
              <div className="mt-2 text-2xl font-bold tabular-nums text-ice-50">{data.counts.incidents_total}</div>
            </div>
          </div>

          <section className="surface-card p-4 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h2 className="text-base font-semibold text-ice-50">Collaboration Graph</h2>
                <p className="text-xs text-ice-400">
                  {data.focus_task_id ? (
                    <>
                      Showing latest task{" "}
                      <Link to={`/tasks/${data.focus_task_id}`} className="font-mono text-cyanx-400 hover:underline">
                        {data.focus_task_id.slice(0, 8)}
                      </Link>{" "}
                      ({data.focus_task_state}). Click a node for its profile or an edge for task evidence.
                    </>
                  ) : (
                    "Click any agent node to inspect its identity, keys, permissions, and reputation ledger."
                  )}
                </p>
              </div>
              {data.focus_task_state && <StatusBadge value={data.focus_task_state} />}
            </div>
            <NetworkGraph network={data} />
          </section>

          <section className="surface-card p-4">
            <div className="mb-3 flex items-center justify-between">
              <h2 className="text-base font-semibold text-ice-50">Latest Activity</h2>
              <Link to="/audit" className="inline-flex items-center gap-1 text-xs font-medium text-cyanx-400 hover:underline">
                Full Audit Log <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
              </Link>
            </div>
            {data.latest_activity.length === 0 ? (
              <EmptyState
                title="No activity yet"
                description="Submit a synthetic supplier comparison task to watch autonomous discovery, signed handoffs, and independent verification."
                action={
                  <Link to="/tasks" className="btn-primary">
                    Submit First Task
                  </Link>
                }
              />
            ) : (
              <ul className="divide-y divide-navy-700/70">
                {data.latest_activity.map((ev) => (
                  <li key={ev.seq} className="flex flex-wrap items-start justify-between gap-2 py-2.5 text-xs">
                    <div className="space-y-0.5">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-mono text-ice-400">#{ev.seq}</span>
                        <StatusBadge value={ev.severity} />
                        <span className="font-mono text-cyanx-400">{ev.type}</span>
                      </div>
                      <p className="text-ice-200">{ev.summary}</p>
                    </div>
                    <span className="whitespace-nowrap text-[11px] text-ice-400">{formatTime(ev.at)}</span>
                  </li>
                ))}
              </ul>
            )}
          </section>
        </>
      )}
    </div>
  );
}
