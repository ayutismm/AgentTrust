import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Plus, Search, X } from "lucide-react";
import { api, ApiClientError } from "../api/client";
import type { AgentCard, OwnerItem } from "../types";
import {
  AgentAvatar,
  EmptyState,
  ErrorBanner,
  StatusBadge,
  VerifiedBadge,
} from "../components/ui";

const CAP_OPTIONS = [
  "",
  "data_analysis",
  "numerical_reasoning",
  "task_decomposition",
  "mathematical_validation",
  "quality_assurance",
  "fact_verification",
  "report_generation",
  "summarization",
  "structured_communication",
];

export function DirectoryPage() {
  const [agents, setAgents] = useState<AgentCard[]>([]);
  const [owners, setOwners] = useState<OwnerItem[]>([]);
  const [q, setQ] = useState("");
  const [capability, setCapability] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<{ message: string; code?: string } | null>(null);
  const [showForm, setShowForm] = useState(false);

  // Registration form state.
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [ownerId, setOwnerId] = useState("");
  const [roleTemplate, setRoleTemplate] = useState<"analyst" | "verifier" | "reporter">("analyst");
  const [submitting, setSubmitting] = useState(false);

  const load = async (searchQ = q, cap = capability) => {
    try {
      const [agRes, owRes] = await Promise.all([
        api.agents({ q: searchQ || undefined, capability: cap || undefined }),
        api.owners(),
      ]);
      setAgents(agRes.items);
      setOwners(owRes.items);
      if (!ownerId && owRes.items.length > 0) setOwnerId(owRes.items[0].id);
      setError(null);
    } catch (err) {
      if (err instanceof ApiClientError) setError({ message: err.message, code: err.code });
      else setError({ message: "Failed to load directory." });
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    const timer = window.setTimeout(() => void load(q, capability), 120);
    return () => window.clearTimeout(timer);
  }, [q, capability]);

  const handleRegister = async (e: React.FormEvent) => {
    e.preventDefault();
    setSubmitting(true);
    setError(null);
    try {
      await api.registerAgent({
        owner_id: ownerId,
        role_template: roleTemplate,
        name: name.trim(),
        description: description.trim(),
      });
      setName("");
      setDescription("");
      setShowForm(false);
      await load();
    } catch (err) {
      if (err instanceof ApiClientError) setError({ message: err.message, code: err.code });
      else setError({ message: "Registration failed." });
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-ice-50">Agent Directory</h1>
          <p className="text-sm text-ice-400">
            Verified public identities in normal scope. Private signing keys never leave local runtime custody.
          </p>
        </div>
        <button type="button" className="btn-primary" onClick={() => setShowForm((s) => !s)}>
          {showForm ? <X className="h-4 w-4" /> : <Plus className="h-4 w-4" />}
          {showForm ? "Cancel" : "Register Test Agent"}
        </button>
      </div>

      {error && <ErrorBanner message={error.message} code={error.code} onDismiss={() => setError(null)} />}

      {showForm && (
        <form onSubmit={handleRegister} className="surface-card space-y-4 p-4">
          <h2 className="text-sm font-semibold text-ice-50">Register New Test Identity (neutral reputation 50)</h2>
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="space-y-1 text-xs text-ice-200">
              <span>Display name</span>
              <input
                required
                className="input-field"
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="e.g., Nova Analyst"
              />
            </label>
            <label className="space-y-1 text-xs text-ice-200">
              <span>Role template (approved grants only)</span>
              <select
                className="input-field"
                value={roleTemplate}
                onChange={(e) => setRoleTemplate(e.target.value as "analyst" | "verifier" | "reporter")}
              >
                <option value="analyst">Analyst</option>
                <option value="verifier">Verifier</option>
                <option value="reporter">Reporter</option>
              </select>
            </label>
            <label className="space-y-1 text-xs text-ice-200">
              <span>Synthetic owner</span>
              <select className="input-field" value={ownerId} onChange={(e) => setOwnerId(e.target.value)}>
                {owners.map((o) => (
                  <option key={o.id} value={o.id}>
                    {o.display_name} ({o.id})
                  </option>
                ))}
              </select>
            </label>
            <label className="space-y-1 text-xs text-ice-200">
              <span>Description</span>
              <input
                className="input-field"
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                placeholder="Short role description"
              />
            </label>
          </div>
          <div className="flex justify-end gap-2">
            <button type="submit" disabled={submitting} className="btn-primary">
              {submitting ? "Generating Ed25519 Key…" : "Generate Key & Register"}
            </button>
          </div>
        </form>
      )}

      <div className="flex flex-wrap gap-3">
        <div className="relative flex-1 min-w-[200px]">
          <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-ice-400" aria-hidden="true" />
          <input
            aria-label="Search agents"
            className="input-field pl-9"
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="Search by name, role, description, or ID…"
          />
        </div>
        <select
          aria-label="Filter by capability"
          className="input-field w-full sm:w-56"
          value={capability}
          onChange={(e) => setCapability(e.target.value)}
        >
          {CAP_OPTIONS.map((cap) => (
            <option key={cap} value={cap}>
              {cap ? cap.replace(/_/g, " ") : "All capabilities"}
            </option>
          ))}
        </select>
        {(q || capability) && (
          <button
            type="button"
            className="btn-secondary"
            onClick={() => {
              setQ("");
              setCapability("");
            }}
          >
            Clear filters
          </button>
        )}
      </div>

      {loading ? (
        <p className="text-sm text-ice-400">Loading agents…</p>
      ) : agents.length === 0 ? (
        <EmptyState
          title="No matching agents"
          description="Adjust your search term or clear capability filters."
          action={
            <button
              type="button"
              className="btn-secondary"
              onClick={() => {
                setQ("");
                setCapability("");
              }}
            >
              Clear Filters
            </button>
          }
        />
      ) : (
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
          {agents.map((ag) => (
            <Link
              key={ag.id}
              to={`/agents/${ag.id}`}
              className="surface-card group flex flex-col justify-between p-4 transition hover:border-cyanx-400/60"
            >
              <div className="space-y-3">
                <div className="flex items-start justify-between gap-2">
                  <div className="flex items-center gap-3">
                    <AgentAvatar name={ag.name} role={ag.role_template} />
                    <div>
                      <h3 className="font-semibold text-ice-50 group-hover:text-cyanx-400">{ag.name}</h3>
                      <p className="text-xs text-ice-400 capitalize">
                        {ag.role_template} · {ag.owner_name}
                      </p>
                    </div>
                  </div>
                  <div className="text-right">
                    <div className="text-xl font-bold tabular-nums text-ice-50">{ag.reputation}</div>
                    <div className="text-[10px] uppercase tracking-wide text-ice-400">Rep</div>
                  </div>
                </div>
                <p className="text-xs text-ice-200 line-clamp-2">{ag.description || "No description provided."}</p>
                <div className="flex flex-wrap gap-1.5">
                  {ag.capabilities.map((c) => (
                    <span key={c} className="rounded bg-navy-900 px-2 py-0.5 font-mono text-[10px] text-ice-200 border border-navy-700">
                      {c}
                    </span>
                  ))}
                </div>
              </div>
              <div className="mt-4 flex flex-wrap items-center justify-between gap-2 border-t border-navy-700/70 pt-3 text-xs">
                <div className="flex items-center gap-2">
                  <VerifiedBadge verified={ag.verification_state === "verified"} />
                  <StatusBadge value={ag.status === "active" ? ag.availability : ag.status} />
                </div>
                <span className="font-mono tabular-nums text-ice-400">
                  {ag.successes}✓ / {ag.failures}✗
                </span>
              </div>
            </Link>
          ))}
        </div>
      )}
    </div>
  );
}
