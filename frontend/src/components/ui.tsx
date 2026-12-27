import React from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  PauseCircle,
  ShieldAlert,
  ShieldCheck,
  X,
  XCircle,
} from "lucide-react";

export function StatusBadge({ value }: { value: string }) {
  const v = value.toLowerCase();
  let cls = "border-navy-700 bg-navy-900 text-ice-200";
  let Icon = Clock;

  if (["completed", "approved", "verified", "contained", "active", "available", "accepted", "ok"].includes(v)) {
    cls = "border-emerald-500/40 bg-emerald-500/15 text-emerald-300";
    Icon = CheckCircle2;
  } else if (["analyzing", "verifying", "reporting", "queued", "running", "pending"].includes(v)) {
    cls = "border-cyanx-400/40 bg-cyanx-400/15 text-cyanx-400";
    Icon = Clock;
  } else if (["paused", "blocked", "warning", "busy", "inconclusive", "interrupted"].includes(v)) {
    cls = "border-amber-400/40 bg-amber-400/15 text-amber-300";
    Icon = v === "paused" ? PauseCircle : AlertTriangle;
  } else if (
    [
      "cancelled",
      "rejected",
      "needs_correction",
      "escaped",
      "security",
      "disabled",
      "unavailable",
      "quarantined",
      "aborted",
      "failed",
    ].includes(v)
  ) {
    cls = "border-red-500/40 bg-red-500/15 text-red-300";
    Icon = v === "security" || v === "escaped" ? ShieldAlert : XCircle;
  }

  return (
    <span className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-medium ${cls}`}>
      <Icon className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
      <span>{value.replace(/_/g, " ")}</span>
    </span>
  );
}

export function ScoreDelta({ before, after }: { before: number; after: number }) {
  const delta = after - before;
  const cls =
    delta > 0 ? "text-emerald-300" : delta < 0 ? "text-red-300" : "text-ice-400";
  return (
    <span className="inline-flex items-center gap-1.5 font-mono text-xs tabular-nums">
      <span className="text-ice-200">{before}</span>
      <span aria-hidden="true" className="text-ice-400">→</span>
      <span className="font-semibold text-ice-50">{after}</span>
      <span className={`font-semibold ${cls}`}>({delta >= 0 ? `+${delta}` : delta})</span>
    </span>
  );
}

export function AgentAvatar({ name, role }: { name: string; role: string }) {
  const initials = name
    .split(/\s+/)
    .slice(0, 2)
    .map((p) => p[0]?.toUpperCase() || "")
    .join("");
  const bg =
    role === "analyst"
      ? "bg-cyanx-400/20 text-cyanx-400 border-cyanx-400/40"
      : role === "verifier"
      ? "bg-emerald-500/20 text-emerald-300 border-emerald-500/40"
      : "bg-indigo-400/20 text-indigo-300 border-indigo-400/40";
  return (
    <div
      aria-hidden="true"
      className={`flex h-10 w-10 shrink-0 items-center justify-center rounded-xl border text-sm font-bold ${bg}`}
    >
      {initials || "AG"}
    </div>
  );
}

export function VerifiedBadge({ verified }: { verified: boolean }) {
  return verified ? (
    <span className="inline-flex items-center gap-1 text-xs font-medium text-emerald-300">
      <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />
      <span>Key verified</span>
    </span>
  ) : (
    <span className="inline-flex items-center gap-1 text-xs font-medium text-amber-300">
      <AlertTriangle className="h-3.5 w-3.5" aria-hidden="true" />
      <span>Unverified</span>
    </span>
  );
}

export function ErrorBanner({
  message,
  code,
  onDismiss,
}: {
  message: string;
  code?: string;
  onDismiss?: () => void;
}) {
  return (
    <div
      role="alert"
      className="flex items-start justify-between gap-3 rounded-lg border border-red-500/40 bg-red-950/60 px-4 py-3 text-sm text-red-100"
    >
      <div className="flex items-start gap-2.5">
        <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-red-400" aria-hidden="true" />
        <div>
          {code && <span className="mr-2 font-mono text-xs font-semibold text-red-300">[{code}]</span>}
          <span>{message}</span>
        </div>
      </div>
      {onDismiss && (
        <button
          type="button"
          onClick={onDismiss}
          className="rounded p-1 text-red-200 hover:bg-red-900/50"
          aria-label="Dismiss error"
        >
          <X className="h-4 w-4" />
        </button>
      )}
    </div>
  );
}

export function EmptyState({
  title,
  description,
  action,
}: {
  title: string;
  description: string;
  action?: React.ReactNode;
}) {
  return (
    <div className="surface-card flex flex-col items-center justify-center px-6 py-10 text-center">
      <h3 className="text-base font-semibold text-ice-50">{title}</h3>
      <p className="mt-1.5 max-w-md text-sm text-ice-400">{description}</p>
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}

export function EvidenceDrawer({
  open,
  title,
  subtitle,
  onClose,
  children,
}: {
  open: boolean;
  title: string;
  subtitle?: string;
  onClose: () => void;
  children: React.ReactNode;
}) {
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-black/60" role="dialog" aria-modal="true" aria-label={title}>
      <div className="flex h-full w-full max-w-xl flex-col border-l border-navy-700 bg-navy-900 shadow-2xl">
        <div className="flex items-start justify-between border-b border-navy-700 px-5 py-4">
          <div>
            <h2 className="text-base font-semibold text-ice-50">{title}</h2>
            {subtitle && <p className="mt-0.5 text-xs text-ice-400 font-mono">{subtitle}</p>}
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-ice-400 hover:bg-navy-800 hover:text-ice-50"
            aria-label="Close drawer"
          >
            <X className="h-5 w-5" />
          </button>
        </div>
        <div className="flex-1 overflow-y-auto px-5 py-4 text-sm text-ice-200">{children}</div>
      </div>
    </div>
  );
}

export function formatTime(iso: string | undefined | null): string {
  if (!iso) return "—";
  try {
    return new Date(iso).toLocaleString();
  } catch {
    return iso;
  }
}
