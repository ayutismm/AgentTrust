import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { ArrowRight, FlaskConical, ShieldAlert } from "lucide-react";
import { api, ApiClientError } from "../api/client";
import type { LabRun, ReviewAttemptItem } from "../types";
import { ErrorBanner, ScoreDelta, StatusBadge, formatTime } from "../components/ui";

const SCENARIO_META: Array<{
  id: "impersonation" | "fake-reviews" | "bad-work";
  buttonLabel: string;
  title: string;
  description: string;
}> = [
  {
    id: "impersonation",
    buttonLabel: "Run Impersonation Attack",
    title: "I · Impersonation & Replay",
    description:
      "Attacker with the same display name signs using its own key claiming the Victim's ID (attributable and unattributed), then replays a valid signed handoff.",
  },
  {
    id: "fake-reviews",
    buttonLabel: "Run Fake Review Attack",
    title: "II · Fake Reviews & Sybil Accounts",
    description:
      "Exercises self-review, same-owner praise (X, Y), absent outsider, unfinished task, duplicate valid reviewer (fresh nonce), and invented task campaigns.",
  },
  {
    id: "bad-work",
    buttonLabel: "Run Bad Work Attack",
    title: "III · False Signed Completion",
    description:
      "Malicious Analyst submits an authentically signed analysis mutating quote B from 78.25 to 98.25. Independent math quarantines it before Reporter discovery.",
  },
];

export function LabPage() {
  const [runs, setRuns] = useState<LabRun[]>([]);
  const [selected, setSelected] = useState<LabRun | null>(null);
  const [attempts, setAttempts] = useState<ReviewAttemptItem[]>([]);
  const [starting, setStarting] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadRuns = async (focusId?: string) => {
    try {
      const res = await api.labRuns();
      setRuns(res.items);
      const target = focusId ? res.items.find((r) => r.run_id === focusId) : res.items[0];
      if (target) {
        setSelected(target);
        if (target.scenario === "fake-reviews") {
          const att = await api.reviewAttempts(target.scope_id);
          setAttempts(att.items);
        } else {
          setAttempts([]);
        }
      }
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load lab runs.");
    }
  };

  useEffect(() => {
    void loadRuns();
  }, []);

  const launch = async (scenario: "impersonation" | "fake-reviews" | "bad-work") => {
    setStarting(scenario);
    setError(null);
    try {
      const meta = await api.startLabRun(scenario);
      // Poll until execution completes (works even if WS drops).
      for (let i = 0; i < 40; i++) {
        await new Promise((r) => setTimeout(r, 150));
        const run = await api.labRun(meta.run_id);
        setSelected(run);
        if (["completed", "failed", "aborted", "interrupted"].includes(run.execution_state)) {
          await loadRuns(run.run_id);
          break;
        }
      }
    } catch (err) {
      if (err instanceof ApiClientError) setError(`[${err.code}] ${err.message}`);
      else setError("Failed to start attack simulation.");
    } finally {
      setStarting(null);
    }
  };

  return (
    <div className="space-y-6">
      <div className="rounded-xl border border-amber-400/40 bg-amber-500/10 p-4">
        <div className="flex flex-wrap items-center gap-2 text-sm font-semibold text-amber-200">
          <FlaskConical className="h-4 w-4" aria-hidden="true" />
          <span>Isolated Test Scope — Synthetic Attacks Only</span>
        </div>
        <p className="mt-1 text-xs text-amber-100/90">
          Each run allocates a brand-new database scope and genuine Ed25519 keys, executes real AgentTrust services, and derives its containment verdict strictly from stored effects. Normal-scope agents are never modified.
        </p>
      </div>

      {error && <ErrorBanner message={error} onDismiss={() => setError(null)} />}

      <div className="grid gap-4 lg:grid-cols-3">
        {SCENARIO_META.map((sc) => (
          <div key={sc.id} className="surface-card flex flex-col justify-between p-4 space-y-4">
            <div className="space-y-1.5">
              <h2 className="text-base font-semibold text-ice-50">{sc.title}</h2>
              <p className="text-xs text-ice-400">{sc.description}</p>
            </div>
            <button
              type="button"
              disabled={starting !== null}
              onClick={() => launch(sc.id)}
              className="btn-danger w-full"
            >
              <ShieldAlert className="h-4 w-4" aria-hidden="true" />
              {starting === sc.id ? "Running in isolated scope…" : sc.buttonLabel}
            </button>
          </div>
        ))}
      </div>

      {selected && (
        <section className="surface-card p-5 space-y-5">
          <div className="flex flex-wrap items-start justify-between gap-3 border-b border-navy-700 pb-4">
            <div>
              <div className="flex flex-wrap items-center gap-2">
                <h2 className="text-lg font-bold text-ice-50 capitalize">{selected.scenario.replace("-", " ")}</h2>
                <StatusBadge value={selected.verdict} />
                <StatusBadge value={selected.execution_state} />
              </div>
              <p className="mt-1 font-mono text-xs text-ice-400">
                run: {selected.run_id} · scope: {selected.scope_id}
              </p>
            </div>
            <Link
              to={`/audit?scope=${encodeURIComponent(selected.scope_id)}&run_id=${encodeURIComponent(selected.run_id)}`}
              className="btn-secondary text-xs"
            >
              View Scoped Audit <ArrowRight className="h-3.5 w-3.5" />
            </Link>
          </div>

          {selected.error_message && <ErrorBanner message={selected.error_message} />}

          <div className="space-y-2">
            <h3 className="text-sm font-semibold text-ice-50">Recorded Containment Checks</h3>
            <div className="overflow-x-auto rounded-lg border border-navy-700">
              <table className="w-full min-w-[540px] text-left text-xs">
                <thead className="bg-navy-900 text-ice-400">
                  <tr>
                    <th className="px-3 py-2">Check</th>
                    <th className="px-3 py-2">Expected</th>
                    <th className="px-3 py-2">Observed</th>
                    <th className="px-3 py-2">Result</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-navy-700/60">
                  {selected.checks.map((chk) => (
                    <tr key={chk.id}>
                      <td className="px-3 py-2 text-ice-100">{chk.label}</td>
                      <td className="px-3 py-2 font-mono text-ice-400">{String(chk.expected)}</td>
                      <td className="px-3 py-2 font-mono text-ice-100">{String(chk.observed)}</td>
                      <td className="px-3 py-2">
                        <StatusBadge value={chk.passed === true ? "ok" : chk.passed === false ? "escaped" : "inconclusive"} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>

          {Object.keys(selected.before_after).length > 0 && (
            <div className="space-y-2">
              <h3 className="text-sm font-semibold text-ice-50">Affected Reputations (Before → After)</h3>
              <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
                {Object.entries(selected.before_after).map(([aid, info]) => (
                  <div key={aid} className="rounded-lg border border-navy-700 bg-navy-900 p-3 text-xs">
                    <div className="font-medium text-ice-50">{info.name}</div>
                    <div className="mt-1">
                      <ScoreDelta before={info.before} after={info.after} />
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}

          {selected.scenario === "fake-reviews" && attempts.length > 0 && (
            <div className="space-y-2">
              <h3 className="text-sm font-semibold text-ice-50">Review Attempts Log ({attempts.length})</h3>
              <div className="overflow-x-auto rounded-lg border border-navy-700">
                <table className="w-full min-w-[540px] text-left text-xs">
                  <thead className="bg-navy-900 text-ice-400">
                    <tr>
                      <th className="px-3 py-2">Decision</th>
                      <th className="px-3 py-2">Reason</th>
                      <th className="px-3 py-2">Actor</th>
                      <th className="px-3 py-2">Claimed Task</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-navy-700/60">
                    {attempts.map((a) => (
                      <tr key={a.id}>
                        <td className="px-3 py-2"><StatusBadge value={a.decision} /></td>
                        <td className="px-3 py-2 font-mono text-cyanx-400">{a.reason_code}</td>
                        <td className="px-3 py-2 font-mono text-ice-200">{a.authenticated_actor_id?.slice(0, 8) || "unknown"}</td>
                        <td className="px-3 py-2 font-mono text-ice-400">{a.claimed_task_ref.slice(0, 12)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {selected.limitations.length > 0 && (
            <div className="rounded-lg border border-navy-700 bg-navy-950 p-3 text-xs text-ice-400">
              <strong className="text-ice-200">Known limitations:</strong>
              <ul className="mt-1 list-disc pl-4 space-y-0.5">
                {selected.limitations.map((lim, i) => (
                  <li key={i}>{lim}</li>
                ))}
              </ul>
            </div>
          )}
        </section>
      )}

      {runs.length > 1 && (
        <div className="surface-card p-4 space-y-2">
          <h3 className="text-sm font-semibold text-ice-50">Recent Lab Runs</h3>
          <div className="flex flex-wrap gap-2">
            {runs.map((r) => (
              <button
                key={r.run_id}
                type="button"
                onClick={() => void loadRuns(r.run_id)}
                className={`btn-secondary text-xs ${selected?.run_id === r.run_id ? "border-cyanx-400" : ""}`}
              >
                <span>{r.scenario}</span>
                <StatusBadge value={r.verdict} />
                <span className="text-[10px] text-ice-400">{formatTime(r.created_at)}</span>
              </button>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
