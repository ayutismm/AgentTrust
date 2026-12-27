import React, { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import {
  FileCheck2,
  Pause,
  Play,
  RefreshCw,
  RotateCcw,
  Send,
  ShieldCheck,
  XCircle,
} from "lucide-react";
import { api, ApiClientError } from "../api/client";
import type {
  AuditEventItem,
  DatasetsCatalog,
  MessageRecord,
  TaskDetail,
  TaskReport,
  TaskSummary,
} from "../types";
import { DiscoveryTable } from "../components/DiscoveryTable";
import { VerificationDiff } from "../components/VerificationDiff";
import {
  EmptyState,
  ErrorBanner,
  EvidenceDrawer,
  StatusBadge,
  formatTime,
} from "../components/ui";

export function WorkspacePage({
  liveTick,
  stopped,
}: {
  liveTick: AuditEventItem | null;
  stopped: boolean;
}) {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();
  const [catalog, setCatalog] = useState<DatasetsCatalog | null>(null);
  const [tasks, setTasks] = useState<TaskSummary[]>([]);
  const [detail, setDetail] = useState<TaskDetail | null>(null);
  const [report, setReport] = useState<TaskReport | null>(null);
  const [liveAvailable, setLiveAvailable] = useState(false);

  // Form state (NO agent selector — discovery is strictly autonomous!).
  const [datasetId, setDatasetId] = useState("quotes-balanced-v1");
  const [description, setDescription] = useState(
    "Compare suppliers for our test batch, balancing cost, quality and delivery. Verify the result and explain the trade-off."
  );
  const [preset, setPreset] = useState("balanced");
  const [wCost, setWCost] = useState(40);
  const [wQuality, setWQuality] = useState(35);
  const [wSpeed, setWSpeed] = useState(25);
  const [qualityFloor, setQualityFloor] = useState(0);
  const [mode, setMode] = useState<"mock" | "live">("mock");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<{ message: string; code?: string } | null>(null);
  const [drawerMsg, setDrawerMsg] = useState<MessageRecord | null>(null);

  const loadCatalogAndList = async () => {
    try {
      const [cat, health, list] = await Promise.all([api.datasets(), api.health(), api.tasks()]);
      setCatalog(cat);
      setLiveAvailable(health.live_available);
      setTasks(list.items);
    } catch (err) {
      setError({ message: err instanceof Error ? err.message : "Failed to load workspace." });
    }
  };

  const loadDetail = async (taskId: string) => {
    try {
      const d = await api.task(taskId);
      setDetail(d);
      if (d.state === "completed") {
        try {
          const rep = await api.taskReport(taskId);
          setReport(rep);
        } catch {
          setReport(null);
        }
      } else {
        setReport(null);
      }
      setError(null);
    } catch (err) {
      if (err instanceof ApiClientError) setError({ message: err.message, code: err.code });
    }
  };

  useEffect(() => {
    void loadCatalogAndList();
  }, []);

  useEffect(() => {
    if (id) void loadDetail(id);
    else {
      setDetail(null);
      setReport(null);
    }
  }, [id]);

  // Refresh selected task whenever live WS emits or while active.
  useEffect(() => {
    if (!id) return;
    if (liveTick && (liveTick.task_id === id || liveTick.type.startsWith("system."))) {
      void loadDetail(id);
      void api.tasks().then((r) => setTasks(r.items)).catch(() => undefined);
    }
  }, [liveTick?.seq, id]);

  useEffect(() => {
    if (!id || !detail) return;
    if (!["queued", "analyzing", "verifying", "reporting"].includes(detail.state)) return;
    const t = window.setInterval(() => void loadDetail(id), 700);
    return () => window.clearInterval(t);
  }, [id, detail?.state]);

  const applyPreset = (key: string) => {
    setPreset(key);
    const p = catalog?.presets[key];
    if (p) {
      setWCost(p.weights.cost);
      setWQuality(p.weights.quality);
      setWSpeed(p.weights.speed);
    }
  };

  const weightSum = wCost + wQuality + wSpeed;
  const selectedDataset = catalog?.datasets.find((d) => d.id === datasetId);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (weightSum !== 100) {
      setError({ code: "VALIDATION_ERROR", message: `Weights must sum to 100% (currently ${weightSum}%).` });
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      const created = await api.createTask({
        dataset_id: datasetId,
        description: description.trim(),
        weights: { cost: wCost, quality: wQuality, speed: wSpeed },
        quality_floor: qualityFloor,
        mode,
      });
      await loadCatalogAndList();
      navigate(`/tasks/${created.id}`);
    } catch (err) {
      if (err instanceof ApiClientError) setError({ message: err.message, code: err.code });
      else setError({ message: "Task submission failed." });
    } finally {
      setSubmitting(false);
    }
  };

  const handleControl = async (action: "pause" | "resume" | "retry" | "cancel" | "correct") => {
    if (!detail) return;
    setError(null);
    try {
      if (action === "pause") await api.pauseTask(detail.id, detail.revision);
      else if (action === "resume") await api.resumeTask(detail.id, detail.revision);
      else if (action === "retry") await api.retryTask(detail.id, detail.revision);
      else if (action === "cancel") await api.cancelTask(detail.id, "Cancelled from Task Workspace.");
      else if (action === "correct") {
        const next = await api.correctTask(detail.id);
        await loadCatalogAndList();
        navigate(`/tasks/${next.id}`);
        return;
      }
      await loadDetail(detail.id);
      await loadCatalogAndList();
    } catch (err) {
      if (err instanceof ApiClientError) setError({ message: err.message, code: err.code });
      await loadDetail(detail.id);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h1 className="text-xl font-bold text-ice-50">Task Workspace</h1>
          <p className="text-sm text-ice-400">
            Submit synthetic quotes with validated weights. Collaborators are discovered autonomously — never chosen by the operator.
          </p>
        </div>
      </div>

      {error && <ErrorBanner message={error.message} code={error.code} onDismiss={() => setError(null)} />}

      <div className="grid gap-6 xl:grid-cols-12">
        {/* Left column: task composer + task history */}
        <div className="space-y-4 xl:col-span-4">
          <form onSubmit={handleSubmit} className="surface-card space-y-4 p-4">
            <h2 className="text-sm font-semibold text-ice-50">New Supplier Evaluation</h2>
            <label className="block space-y-1 text-xs text-ice-200">
              <span>Synthetic quote dataset</span>
              <select className="input-field" value={datasetId} onChange={(e) => setDatasetId(e.target.value)}>
                {catalog?.datasets.map((ds) => (
                  <option key={ds.id} value={ds.id}>
                    {ds.title}
                  </option>
                ))}
              </select>
            </label>

            {selectedDataset && (
              <div className="rounded-lg border border-navy-700 bg-navy-950 p-2.5 text-[11px]">
                <div className="mb-1 text-ice-400">
                  {selectedDataset.product} · qty {selectedDataset.quantity} · {selectedDataset.currency}
                </div>
                <table className="w-full text-left font-mono tabular-nums">
                  <thead className="text-ice-400">
                    <tr>
                      <th>ID</th>
                      <th>Supplier</th>
                      <th className="text-right">Price</th>
                      <th className="text-right">Qual</th>
                      <th className="text-right">Days</th>
                    </tr>
                  </thead>
                  <tbody>
                    {selectedDataset.quotes.map((q) => (
                      <tr key={q.quote_id} className="text-ice-200">
                        <td>{q.quote_id}</td>
                        <td className="font-sans pr-2">{q.supplier_name.split(" ")[0]}</td>
                        <td className="text-right">₹{q.price_paise / 100}</td>
                        <td className="text-right">{q.quality}</td>
                        <td className="text-right">{q.delivery_days}d</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}

            <label className="block space-y-1 text-xs text-ice-200">
              <span>Request description</span>
              <textarea
                rows={3}
                className="input-field"
                value={description}
                onChange={(e) => setDescription(e.target.value)}
              />
            </label>

            <div className="space-y-2 text-xs">
              <div className="flex flex-wrap gap-1.5">
                {Object.entries(catalog?.presets || {}).map(([key, p]) => (
                  <button
                    key={key}
                    type="button"
                    onClick={() => applyPreset(key)}
                    className={`rounded-md border px-2 py-1 text-[11px] font-medium ${
                      preset === key
                        ? "border-cyanx-400 bg-cyanx-400/20 text-cyanx-400"
                        : "border-navy-700 bg-navy-900 text-ice-200 hover:border-navy-600"
                    }`}
                  >
                    {p.label}
                  </button>
                ))}
              </div>
              <div className="grid grid-cols-3 gap-2">
                <label className="space-y-1 text-ice-200">
                  <span>Cost %</span>
                  <input
                    type="number"
                    min={0}
                    max={100}
                    className="input-field tabular-nums"
                    value={wCost}
                    onChange={(e) => {
                      setPreset("custom");
                      setWCost(Number(e.target.value));
                    }}
                  />
                </label>
                <label className="space-y-1 text-ice-200">
                  <span>Quality %</span>
                  <input
                    type="number"
                    min={0}
                    max={100}
                    className="input-field tabular-nums"
                    value={wQuality}
                    onChange={(e) => {
                      setPreset("custom");
                      setWQuality(Number(e.target.value));
                    }}
                  />
                </label>
                <label className="space-y-1 text-ice-200">
                  <span>Speed %</span>
                  <input
                    type="number"
                    min={0}
                    max={100}
                    className="input-field tabular-nums"
                    value={wSpeed}
                    onChange={(e) => {
                      setPreset("custom");
                      setWSpeed(Number(e.target.value));
                    }}
                  />
                </label>
              </div>
              <div className={`text-[11px] tabular-nums ${weightSum === 100 ? "text-emerald-300" : "text-red-300"}`}>
                Total weight: {weightSum}% (must equal 100%)
              </div>
            </div>

            <div className="grid grid-cols-2 gap-2 text-xs">
              <label className="space-y-1 text-ice-200">
                <span>Min quality floor</span>
                <input
                  type="number"
                  min={0}
                  max={100}
                  className="input-field tabular-nums"
                  value={qualityFloor}
                  onChange={(e) => setQualityFloor(Number(e.target.value))}
                />
              </label>
              <label className="space-y-1 text-ice-200">
                <span>Inference mode</span>
                <select
                  className="input-field"
                  value={mode}
                  onChange={(e) => setMode(e.target.value as "mock" | "live")}
                >
                  <option value="mock">Mock (deterministic)</option>
                  <option value="live" disabled={!liveAvailable}>
                    Live {liveAvailable ? "(configured)" : "(no key)"}
                  </option>
                </select>
              </label>
            </div>
            {!liveAvailable && (
              <p className="text-[11px] text-ice-400">
                Live mode is disabled because no authorized LLM credentials are configured. AgentTrust never silently switches modes.
              </p>
            )}

            <button
              type="submit"
              disabled={submitting || stopped || weightSum !== 100}
              className="btn-primary w-full"
            >
              <Send className="h-4 w-4" aria-hidden="true" />
              {stopped ? "System Stopped" : submitting ? "Submitting…" : "Run Autonomous Evaluation"}
            </button>
          </form>

          <div className="surface-card p-4 space-y-2">
            <h2 className="text-sm font-semibold text-ice-50">Recent Tasks ({tasks.length})</h2>
            {tasks.length === 0 ? (
              <p className="text-xs text-ice-400">No tasks submitted yet.</p>
            ) : (
              <ul className="space-y-1.5 max-h-72 overflow-y-auto">
                {tasks.map((t) => (
                  <li key={t.id}>
                    <Link
                      to={`/tasks/${t.id}`}
                      className={`block rounded-lg border px-3 py-2 text-xs transition ${
                        id === t.id
                          ? "border-cyanx-400 bg-cyanx-400/10"
                          : "border-navy-700 bg-navy-900 hover:border-cyanx-400/50"
                      }`}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-mono text-ice-200">{t.id.slice(0, 8)}</span>
                        <StatusBadge value={t.state} />
                      </div>
                      <div className="mt-1 truncate text-ice-400">{t.dataset_id} · {t.mode}</div>
                    </Link>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>

        {/* Right column: selected task timeline, discoveries, messages, validation & report */}
        <div className="space-y-4 xl:col-span-8">
          {!detail ? (
            <EmptyState
              title="Select or submit a task"
              description="After submitting, you will see autonomous Coordinator → Analyst → Verifier → Reporter discoveries, Ed25519 signed handoffs, independent math checks, and the grounded recommendation."
            />
          ) : (
            <>
              <div className="surface-card p-4 space-y-3">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div>
                    <div className="flex flex-wrap items-center gap-2">
                      <h2 className="text-base font-bold text-ice-50 font-mono">Task {detail.id.slice(0, 8)}</h2>
                      <StatusBadge value={detail.state} />
                      <span className="rounded bg-navy-900 px-2 py-0.5 text-[11px] font-mono text-ice-200 border border-navy-700">
                        {detail.mode} · rev {detail.revision}
                      </span>
                    </div>
                    <p className="mt-1 text-xs text-ice-200">{detail.description}</p>
                    <p className="mt-1 font-mono text-[11px] text-ice-400">
                      checkpoint: {detail.checkpoint} · digest: {detail.input_digest.slice(0, 16)}… · weights: {detail.weights.cost}/{detail.weights.quality}/{detail.weights.speed} · floor: {detail.quality_floor}
                    </p>
                  </div>

                  <div className="flex flex-wrap gap-2">
                    {["queued", "analyzing", "verifying", "reporting"].includes(detail.state) && (
                      <button type="button" onClick={() => handleControl("pause")} className="btn-secondary text-xs">
                        <Pause className="h-3.5 w-3.5" /> Pause
                      </button>
                    )}
                    {detail.state === "paused" && (
                      <button type="button" disabled={stopped} onClick={() => handleControl("resume")} className="btn-primary text-xs">
                        <Play className="h-3.5 w-3.5" /> Resume
                      </button>
                    )}
                    {detail.state === "blocked" && (
                      <button type="button" disabled={stopped} onClick={() => handleControl("retry")} className="btn-primary text-xs">
                        <RefreshCw className="h-3.5 w-3.5" /> Retry
                      </button>
                    )}
                    {detail.state === "needs_correction" && (
                      <button type="button" disabled={stopped} onClick={() => handleControl("correct")} className="btn-primary text-xs">
                        <RotateCcw className="h-3.5 w-3.5" /> Start Correction Task
                      </button>
                    )}
                    {!["completed", "cancelled"].includes(detail.state) && (
                      <button type="button" onClick={() => handleControl("cancel")} className="btn-danger text-xs">
                        <XCircle className="h-3.5 w-3.5" /> Cancel Task
                      </button>
                    )}
                  </div>
                </div>

                {detail.reason && (
                  <p className="rounded border border-amber-400/30 bg-amber-500/10 px-3 py-2 text-xs text-amber-100">
                    {detail.reason_code && <span className="mr-1.5 font-mono font-semibold">[{detail.reason_code}]</span>}
                    {detail.reason}
                    {detail.cancelled_by && (
                      <span className="ml-2 text-amber-200">
                        (by {detail.cancelled_by} at {formatTime(detail.cancelled_at)})
                      </span>
                    )}
                  </p>
                )}

                <div className="flex flex-wrap gap-2 border-t border-navy-700/70 pt-3">
                  {detail.participants.map((p) => (
                    <Link
                      key={p.agent_id}
                      to={`/agents/${p.agent_id}`}
                      className="inline-flex items-center gap-2 rounded-lg border border-navy-700 bg-navy-900 px-3 py-1.5 text-xs hover:border-cyanx-400"
                    >
                      <span className="uppercase text-[10px] font-semibold text-cyanx-400">{p.role}</span>
                      <span className="font-medium text-ice-50">{p.name}</span>
                      <span className="font-mono tabular-nums text-ice-400">rep {p.reputation}</span>
                    </Link>
                  ))}
                </div>
              </div>

              {/* Autonomous Discovery Decisions */}
              {detail.discoveries.length > 0 && (
                <div className="space-y-3">
                  <h3 className="text-sm font-semibold text-ice-50">Autonomous Discovery Decisions ({detail.discoveries.length})</h3>
                  {detail.discoveries.map((disc) => (
                    <DiscoveryTable key={disc.id} discovery={disc} />
                  ))}
                </div>
              )}

              {/* Signed Handoff Messages */}
              {detail.messages.length > 0 && (
                <div className="surface-card p-4 space-y-2">
                  <h3 className="text-sm font-semibold text-ice-50">Signed Handoff Envelopes ({detail.messages.length})</h3>
                  <div className="grid gap-2 sm:grid-cols-2">
                    {detail.messages.map((m) => (
                      <button
                        key={m.id}
                        type="button"
                        onClick={() => setDrawerMsg(m)}
                        className="rounded-lg border border-navy-700 bg-navy-900 p-3 text-left text-xs hover:border-cyanx-400"
                      >
                        <div className="flex items-center justify-between">
                          <span className="font-mono font-semibold text-cyanx-400">{m.kind}</span>
                          <span className="inline-flex items-center gap-1 text-emerald-300">
                            <ShieldCheck className="h-3.5 w-3.5" /> Ed25519 OK
                          </span>
                        </div>
                        <div className="mt-1 font-mono text-[11px] text-ice-400">
                          nonce: {m.nonce.slice(0, 14)}… · digest: {m.digest.slice(0, 12)}…
                        </div>
                      </button>
                    ))}
                  </div>
                </div>
              )}

              {/* Independent Verification */}
              {detail.validations.length > 0 && (
                <div className="surface-card p-4 space-y-3">
                  <div className="flex items-center justify-between">
                    <h3 className="text-sm font-semibold text-ice-50">Independent Mathematical Verification</h3>
                    <StatusBadge value={detail.validations[detail.validations.length - 1].decision} />
                  </div>
                  <p className="text-xs text-ice-200">{detail.validations[detail.validations.length - 1].explanation}</p>
                  <VerificationDiff discrepancies={detail.validations[detail.validations.length - 1].discrepancies} />
                </div>
              )}

              {/* Grounded Final Report */}
              {report && (
                <div className="surface-card border-emerald-500/30 p-5 space-y-4">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <FileCheck2 className="h-5 w-5 text-emerald-400" aria-hidden="true" />
                      <h3 className="text-base font-bold text-ice-50">Verified Report</h3>
                    </div>
                    <span className="font-mono text-[11px] text-ice-400">
                      snapshot: {report.report.approved_snapshot_digest.slice(0, 14)}…
                    </span>
                  </div>

                  <div className="rounded-lg border border-emerald-500/30 bg-emerald-500/10 p-3 space-y-1">
                    <div className="text-sm font-semibold text-emerald-200">{report.report.recommendation.headline}</div>
                    <p className="text-xs text-ice-100">{report.report.recommendation.runner_up_loss_reason}</p>
                  </div>

                  <div className="overflow-x-auto rounded-lg border border-navy-700">
                    <table className="w-full min-w-[540px] text-left text-xs tabular-nums">
                      <thead className="bg-navy-900 text-ice-400">
                        <tr>
                          <th className="px-3 py-2">Rank</th>
                          <th className="px-3 py-2">Supplier</th>
                          <th className="px-3 py-2 text-right">Price</th>
                          <th className="px-3 py-2 text-right">Quality</th>
                          <th className="px-3 py-2 text-right">Days</th>
                          <th className="px-3 py-2 text-right">Cost pts</th>
                          <th className="px-3 py-2 text-right">Speed pts</th>
                          <th className="px-3 py-2 text-right">Total</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-navy-700/60">
                        {report.report.comparison_table.map((row) => (
                          <tr key={row.quote_id} className={row.quote_id === report.report.winner_id ? "bg-emerald-500/10" : ""}>
                            <td className="px-3 py-2 font-mono">{row.rank}</td>
                            <td className="px-3 py-2 font-medium text-ice-50">
                              {row.supplier_name} ({row.quote_id})
                            </td>
                            <td className="px-3 py-2 text-right font-mono">{row.price_display}</td>
                            <td className="px-3 py-2 text-right font-mono">{row.quality}</td>
                            <td className="px-3 py-2 text-right font-mono">{row.delivery_days}d</td>
                            <td className="px-3 py-2 text-right font-mono">{row.cost_points}</td>
                            <td className="px-3 py-2 text-right font-mono">{row.speed_points}</td>
                            <td className="px-3 py-2 text-right font-mono font-bold text-cyanx-400">{row.score_display}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>

                  {report.report.excluded.length > 0 && (
                    <div className="text-xs text-amber-200">
                      Excluded below quality floor {report.report.quality_floor}:{" "}
                      {report.report.excluded.map((e) => `${e.supplier_name} (${e.quote_id}, q=${e.quality})`).join(", ")}
                    </div>
                  )}

                  <div className="text-xs text-ice-200">
                    <strong className="text-ice-50">Narrative ({report.report.mode}):</strong> {report.report.narrative}
                  </div>
                  <ul className="list-disc pl-4 text-[11px] text-ice-400 space-y-0.5">
                    {report.report.caveats_and_limitations.map((c, i) => (
                      <li key={i}>{c}</li>
                    ))}
                  </ul>
                </div>
              )}
            </>
          )}
        </div>
      </div>

      <EvidenceDrawer
        open={drawerMsg !== null}
        title={`Signed Envelope · ${drawerMsg?.kind || ""}`}
        subtitle={drawerMsg?.id}
        onClose={() => setDrawerMsg(null)}
      >
        {drawerMsg && (
          <div className="space-y-4">
            <div className="grid grid-cols-2 gap-2">
              {Object.entries(drawerMsg.verification).map(([k, v]) =>
                k === "reason_code" ? null : (
                  <div key={k} className="rounded-lg border border-navy-700 bg-navy-950 p-2.5 text-xs">
                    <div className="text-ice-400 capitalize">{k}</div>
                    <div className={`font-semibold ${v ? "text-emerald-300" : "text-red-300"}`}>
                      {v ? "Verified" : "Failed"}
                    </div>
                  </div>
                )
              )}
            </div>
            <div className="space-y-2 rounded-lg border border-navy-700 bg-navy-950 p-3 font-mono text-[11px] break-all">
              <div><span className="text-ice-400">sender_id:</span> {drawerMsg.sender_id}</div>
              <div><span className="text-ice-400">recipient_id:</span> {drawerMsg.recipient_id}</div>
              <div><span className="text-ice-400">task_id:</span> {drawerMsg.task_id}</div>
              <div><span className="text-ice-400">signed_at:</span> {drawerMsg.signed_at}</div>
              <div><span className="text-ice-400">nonce:</span> {drawerMsg.nonce}</div>
              <div><span className="text-ice-400">digest:</span> {drawerMsg.digest}</div>
              <div><span className="text-ice-400">signature (Ed25519 b64):</span> {drawerMsg.signature}</div>
            </div>
            <div>
              <h4 className="mb-1 text-xs font-semibold text-ice-400">Safe Payload</h4>
              <pre className="overflow-x-auto rounded-lg border border-navy-700 bg-navy-950 p-3 font-mono text-[11px] text-ice-200">
                {JSON.stringify(drawerMsg.payload, null, 2)}
              </pre>
            </div>
          </div>
        )}
      </EvidenceDrawer>
    </div>
  );
}
