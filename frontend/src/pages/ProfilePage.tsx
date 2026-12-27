import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { ArrowLeft, Ban, Download, KeyRound } from "lucide-react";
import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { api, ApiClientError } from "../api/client";
import type { AgentProfile, TrustPassport } from "../types";
import {
  AgentAvatar,
  ErrorBanner,
  ScoreDelta,
  StatusBadge,
  VerifiedBadge,
  formatTime,
} from "../components/ui";

export function ProfilePage() {
  const { id } = useParams<{ id: string }>();
  const [profile, setProfile] = useState<AgentProfile | null>(null);
  const [passport, setPassport] = useState<TrustPassport | null>(null);
  const [showPubKey, setShowPubKey] = useState(false);
  const [showDisable, setShowDisable] = useState(false);
  const [disableReason, setDisableReason] = useState("Operator safety hold.");
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const load = async () => {
    if (!id) return;
    try {
      const p = await api.agent(id);
      setProfile(p);
      setError(null);
      try {
        const pp = await api.agentPassport(id);
        setPassport(pp);
      } catch {
        // Optional Phase 9 endpoint may not be present until shipped.
        setPassport(null);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load profile.");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void load();
  }, [id]);

  const handleDisable = async () => {
    if (!id) return;
    try {
      const res = await api.disableAgent(id, disableReason);
      setNotice(`Agent disabled. Affected unfinished tasks blocked: ${res.affected_task_ids.length}.`);
      setShowDisable(false);
      await load();
    } catch (err) {
      if (err instanceof ApiClientError) setError(err.message);
      else setError("Disable failed.");
    }
  };

  const handleDownloadPassport = () => {
    if (!passport) return;
    const blob = new Blob([JSON.stringify(passport, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `trust-passport-${passport.agent_id.slice(0, 8)}.json`;
    a.click();
    URL.revokeObjectURL(url);
  };

  if (loading) return <p className="text-sm text-ice-400">Loading agent profile…</p>;
  if (!profile) {
    return (
      <div className="space-y-3">
        {error && <ErrorBanner message={error} />}
        <Link to="/agents" className="btn-secondary">
          <ArrowLeft className="h-4 w-4" /> Back to Directory
        </Link>
      </div>
    );
  }

  const chartData = [
    { label: "Start", score: 50 },
    ...[...profile.reputation_history]
      .reverse()
      .map((ev, i) => ({
        label: `#${i + 1}`,
        score: ev.after,
        reason: ev.reason_code,
      })),
  ];

  return (
    <div className="space-y-5">
      <Link to="/agents" className="inline-flex items-center gap-1.5 text-xs text-cyanx-400 hover:underline">
        <ArrowLeft className="h-3.5 w-3.5" /> Back to Directory
      </Link>

      {error && <ErrorBanner message={error} onDismiss={() => setError(null)} />}
      {notice && (
        <div role="status" className="rounded-lg border border-amber-400/40 bg-amber-500/15 px-4 py-2.5 text-sm text-amber-100">
          {notice}
        </div>
      )}

      <div className="surface-card p-5 space-y-4">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="flex items-start gap-3">
            <AgentAvatar name={profile.name} role={profile.role_template} />
            <div>
              <h1 className="text-xl font-bold text-ice-50">{profile.name}</h1>
              <p className="text-xs text-ice-400 font-mono">{profile.id}</p>
              <div className="mt-2 flex flex-wrap items-center gap-2">
                <VerifiedBadge verified={profile.verification_state === "verified"} />
                <StatusBadge value={profile.status} />
                <StatusBadge value={profile.availability} />
                <span className="text-xs text-ice-400">
                  Owner: <strong className="text-ice-200">{profile.owner_name}</strong> ({profile.owner_id})
                </span>
              </div>
            </div>
          </div>

          <div className="flex items-center gap-4">
            <div className="text-right">
              <div className="text-3xl font-bold tabular-nums text-cyanx-400">{profile.reputation}</div>
              <div className="text-[11px] uppercase tracking-wide text-ice-400">Trust Score (0–100)</div>
            </div>
            <div className="flex flex-col gap-2">
              {passport && (
                <button type="button" onClick={handleDownloadPassport} className="btn-secondary text-xs">
                  <Download className="h-3.5 w-3.5" /> Trust Passport JSON
                </button>
              )}
              {profile.status === "active" && (
                <button type="button" onClick={() => setShowDisable((v) => !v)} className="btn-danger text-xs">
                  <Ban className="h-3.5 w-3.5" /> Disable Agent
                </button>
              )}
            </div>
          </div>
        </div>

        <p className="text-sm text-ice-200">{profile.description || "No description."}</p>
        {profile.disabled_reason && (
          <p className="rounded border border-red-500/30 bg-red-950/50 px-3 py-2 text-xs text-red-200">
            Unavailable reason: {profile.disabled_reason}
          </p>
        )}

        {showDisable && (
          <div className="rounded-lg border border-red-500/40 bg-red-950/40 p-4 space-y-3">
            <p className="text-xs text-red-100">
              <strong>Consequence preview:</strong> Disabling increments version to v{profile.version + 1}, excludes this identity from future discovery and signing, and blocks any unfinished dependent tasks without silent substitution.
            </p>
            <input
              className="input-field"
              value={disableReason}
              onChange={(e) => setDisableReason(e.target.value)}
              aria-label="Reason for disabling agent"
            />
            <div className="flex gap-2">
              <button type="button" className="btn-danger text-xs" onClick={handleDisable}>
                Confirm Disable
              </button>
              <button type="button" className="btn-secondary text-xs" onClick={() => setShowDisable(false)}>
                Cancel
              </button>
            </div>
          </div>
        )}

        <div className="grid gap-3 border-t border-navy-700/70 pt-3 sm:grid-cols-3 text-xs">
          <div>
            <span className="text-ice-400">Registered:</span> <span className="text-ice-200">{formatTime(profile.registered_at)}</span>
          </div>
          <div>
            <span className="text-ice-400">Success / Failure:</span>{" "}
            <span className="font-mono tabular-nums text-ice-200">
              {profile.successes} / {profile.failures}
            </span>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <KeyRound className="h-3.5 w-3.5 text-cyanx-400" aria-hidden="true" />
            <span className="font-mono text-ice-200">{profile.key_fingerprint_short}</span>
            <button type="button" className="text-cyanx-400 hover:underline" onClick={() => setShowPubKey((s) => !s)}>
              {showPubKey ? "Hide key" : "Expand key"}
            </button>
          </div>
        </div>
        {showPubKey && (
          <div className="space-y-1 rounded-lg border border-navy-700 bg-navy-950 p-3 font-mono text-[11px] break-all">
            <div><span className="text-ice-400">SHA-256 fingerprint:</span> {profile.key_fingerprint}</div>
            <div><span className="text-ice-400">Ed25519 public key (raw b64):</span> {profile.public_key}</div>
          </div>
        )}
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <div className="surface-card p-4 space-y-2">
          <h2 className="text-sm font-semibold text-ice-50">Allowed Operations</h2>
          <div className="flex flex-wrap gap-1.5">
            {profile.allowed_operations.map((op) => (
              <span key={op} className="rounded border border-emerald-500/30 bg-emerald-500/10 px-2 py-0.5 font-mono text-xs text-emerald-300">
                {op}
              </span>
            ))}
          </div>
        </div>
        <div className="surface-card p-4 space-y-2">
          <h2 className="text-sm font-semibold text-ice-50">Restricted / Denied Operations</h2>
          <div className="flex flex-wrap gap-1.5">
            {profile.denied_operations.map((op) => (
              <span key={op} className="rounded border border-red-500/30 bg-red-500/10 px-2 py-0.5 font-mono text-xs text-red-300">
                {op}
              </span>
            ))}
          </div>
        </div>
      </div>

      <div className="surface-card p-4 space-y-3">
        <h2 className="text-base font-semibold text-ice-50">Reputation History &amp; Evidence Ledger</h2>
        <div className="h-48 w-full">
          <ResponsiveContainer width="100%" height="100%">
            <LineChart data={chartData}>
              <CartesianGrid strokeDasharray="3 3" stroke="#204066" />
              <XAxis dataKey="label" stroke="#7DA3C9" fontSize={11} />
              <YAxis domain={[0, 100]} stroke="#7DA3C9" fontSize={11} />
              <Tooltip contentStyle={{ backgroundColor: "#0C1B2E", borderColor: "#204066", color: "#EAF4FF" }} />
              <Line type="monotone" dataKey="score" stroke="#50DFF2" strokeWidth={2.5} dot={{ r: 3 }} />
            </LineChart>
          </ResponsiveContainer>
        </div>

        {profile.reputation_history.length === 0 ? (
          <p className="text-xs text-ice-400">Neutral starting reputation (50). No reputation-changing events recorded yet.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[560px] text-left text-xs">
              <thead className="bg-navy-900 text-ice-400">
                <tr>
                  <th className="px-3 py-2">Change</th>
                  <th className="px-3 py-2">Reason</th>
                  <th className="px-3 py-2">Summary</th>
                  <th className="px-3 py-2">Time</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-navy-700/60">
                {profile.reputation_history.map((ev) => (
                  <tr key={ev.id}>
                    <td className="px-3 py-2 whitespace-nowrap"><ScoreDelta before={ev.before} after={ev.after} /></td>
                    <td className="px-3 py-2 font-mono text-cyanx-400">{ev.reason_code}</td>
                    <td className="px-3 py-2 text-ice-200">{ev.summary}</td>
                    <td className="px-3 py-2 whitespace-nowrap text-ice-400">{formatTime(ev.created_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {passport && (
        <div className="surface-card p-4 space-y-2 border-cyanx-400/30">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="text-sm font-semibold text-ice-50">Local Trust Passport (Unsigned Projection)</h2>
              <p className="text-xs text-ice-400">{passport.provenance_note}</p>
            </div>
            <span className="rounded border border-amber-400/40 bg-amber-500/15 px-2 py-0.5 text-[11px] text-amber-200">
              {passport.label}
            </span>
          </div>
        </div>
      )}
    </div>
  );
}
