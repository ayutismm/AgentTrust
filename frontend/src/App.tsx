import React, { useEffect, useRef, useState } from "react";
import { BrowserRouter, Link, NavLink, Route, Routes } from "react-router-dom";
import {
  FlaskConical,
  LayoutDashboard,
  ListChecks,
  LogOut,
  Menu,
  OctagonAlert,
  Play,
  ScrollText,
  Shield,
  Users,
  Wifi,
  WifiOff,
  X,
} from "lucide-react";
import { api, ApiClientError, makeIdempotencyKey, setCsrfToken } from "./api/client";
import { openEventStream, type ConnectionStatus } from "./api/events";
import type { AuditEventItem, HealthInfo } from "./types";
import { ErrorBanner } from "./components/ui";
import { OverviewPage } from "./pages/OverviewPage";
import { DirectoryPage } from "./pages/DirectoryPage";
import { ProfilePage } from "./pages/ProfilePage";
import { WorkspacePage } from "./pages/WorkspacePage";
import { LabPage } from "./pages/LabPage";
import { AuditPage } from "./pages/AuditPage";

const NAV_ITEMS = [
  { to: "/", label: "Overview", icon: LayoutDashboard, end: true },
  { to: "/agents", label: "Directory", icon: Users },
  { to: "/tasks", label: "Workspace", icon: ListChecks },
  { to: "/lab", label: "Security Lab", icon: FlaskConical },
  { to: "/audit", label: "Audit Logs", icon: ScrollText },
];

export function AppShell() {
  const [health, setHealth] = useState<HealthInfo | null>(null);
  const [authenticated, setAuthenticated] = useState(false);
  const [checking, setChecking] = useState(true);
  const [code, setCode] = useState("");
  const [authError, setAuthError] = useState<string | null>(null);
  const [connStatus, setConnStatus] = useState<ConnectionStatus>("disconnected");
  const [liveTick, setLiveTick] = useState<AuditEventItem | null>(null);
  const [menuOpen, setMenuOpen] = useState(false);
  const [stopError, setStopError] = useState<string | null>(null);
  const [stopBusy, setStopBusy] = useState(false);
  const [showResumeConfirm, setShowResumeConfirm] = useState(false);
  const stopKeyRef = useRef<string>(makeIdempotencyKey("stop"));

  const refreshHealth = async () => {
    try {
      const h = await api.health();
      setHealth(h);
    } catch {
      // Keep prior health state visible if disconnected.
    }
  };

  useEffect(() => {
    const boot = async () => {
      try {
        const [h, sess] = await Promise.all([api.health(), api.getSession()]);
        setHealth(h);
        if (sess.authenticated && sess.csrf_token) {
          setCsrfToken(sess.csrf_token);
          setAuthenticated(true);
        }
      } catch {
        setAuthError("Unable to reach AgentTrust API at 127.0.0.1.");
      } finally {
        setChecking(false);
      }
    };
    void boot();
  }, []);

  useEffect(() => {
    if (!authenticated) return;
    const stopStream = openEventStream({
      initialCursor: 0,
      scope: "normal",
      onStatus: setConnStatus,
      onEvent: (ev) => {
        setLiveTick(ev);
        if (ev.type === "system.stopped" || ev.type === "system.resumed") {
          void refreshHealth();
        }
      },
    });
    return () => stopStream();
  }, [authenticated]);

  const handleLogin = async (e: React.FormEvent) => {
    e.preventDefault();
    setAuthError(null);
    try {
      await api.startSession(code);
      setCode("");
      setAuthenticated(true);
      await refreshHealth();
    } catch (err) {
      if (err instanceof ApiClientError) setAuthError(err.message);
      else setAuthError("Sign-in failed.");
    }
  };

  const handleEmergencyStop = async () => {
    setStopBusy(true);
    setStopError(null);
    try {
      const res = await api.systemStop("Emergency stop clicked by operator.", stopKeyRef.current);
      stopKeyRef.current = makeIdempotencyKey("stop");
      setHealth((prev) => (prev ? { ...prev, stopped: res.stopped, epoch: res.epoch } : prev));
    } catch {
      // Keep same idempotency key so retry is safe!
      setStopError("Stop unconfirmed — backend receipt missing. Retry safely using the same button.");
    } finally {
      setStopBusy(false);
      await refreshHealth();
    }
  };

  const handleGlobalResume = async () => {
    if (!health) return;
    setStopError(null);
    try {
      const res = await api.systemResume(health.epoch, "Confirmed human resume from dashboard.");
      setHealth((prev) => (prev ? { ...prev, stopped: res.stopped, epoch: res.epoch } : prev));
      setShowResumeConfirm(false);
    } catch (err) {
      if (err instanceof ApiClientError) setStopError(`[${err.code}] ${err.message}`);
      else setStopError("Global resume failed.");
    }
  };

  const handleLogout = async () => {
    try {
      await api.endSession();
    } finally {
      setAuthenticated(false);
    }
  };

  if (checking) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-navy-950 text-ice-400">
        Connecting to AgentTrust…
      </div>
    );
  }

  if (!authenticated) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-navy-950 px-4">
        <form onSubmit={handleLogin} className="surface-card w-full max-w-md space-y-5 p-6">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl border border-cyanx-400/50 bg-cyanx-400/15">
              <Shield className="h-5 w-5 text-cyanx-400" aria-hidden="true" />
            </div>
            <div>
              <h1 className="text-xl font-bold text-ice-50">AgentTrust</h1>
              <p className="text-xs text-ice-400">Local Operator Session · Synthetic Data Only</p>
            </div>
          </div>
          {authError && <ErrorBanner message={authError} onDismiss={() => setAuthError(null)} />}
          <label className="block space-y-1.5 text-xs text-ice-200">
            <span>One-time startup operator code (printed privately in the backend terminal)</span>
            <input
              type="password"
              required
              className="input-field font-mono"
              value={code}
              onChange={(e) => setCode(e.target.value)}
              placeholder="Enter operator access code"
              autoFocus
            />
          </label>
          <button type="submit" className="btn-primary w-full">
            Start Operator Session
          </button>
        </form>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-navy-950 text-ice-50">
      {/* Global top bar — Emergency Stop is always visible and reachable */}
      <header className="sticky top-0 z-30 flex flex-wrap items-center justify-between gap-3 border-b border-navy-700 bg-navy-900/95 px-4 py-2.5 backdrop-blur">
        <div className="flex items-center gap-3">
          <button
            type="button"
            className="rounded-lg p-1.5 text-ice-200 hover:bg-navy-800 lg:hidden"
            onClick={() => setMenuOpen((m) => !m)}
            aria-label="Toggle navigation menu"
          >
            {menuOpen ? <X className="h-5 w-5" /> : <Menu className="h-5 w-5" />}
          </button>
          <Link to="/" className="flex items-center gap-2 font-bold text-ice-50">
            <Shield className="h-5 w-5 text-cyanx-400" aria-hidden="true" />
            <span>AgentTrust</span>
          </Link>
          <span className="hidden rounded-full border border-cyanx-400/40 bg-cyanx-400/10 px-2 py-0.5 text-[11px] font-medium text-cyanx-400 sm:inline">
            Synthetic data
          </span>
          <span className="rounded-full border border-navy-700 bg-navy-950 px-2 py-0.5 font-mono text-[11px] text-ice-200">
            {health?.default_mode === "live" ? "Live" : "Mock"}
          </span>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <span
            className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[11px] ${
              connStatus === "connected"
                ? "border-emerald-500/40 bg-emerald-500/10 text-emerald-300"
                : "border-amber-400/40 bg-amber-500/10 text-amber-300"
            }`}
          >
            {connStatus === "connected" ? <Wifi className="h-3 w-3" /> : <WifiOff className="h-3 w-3" />}
            <span>{connStatus}</span>
          </span>

          {health?.stopped ? (
            <button
              type="button"
              onClick={() => setShowResumeConfirm(true)}
              className="btn-primary text-xs py-1.5"
            >
              <Play className="h-3.5 w-3.5" aria-hidden="true" />
              Resume System
            </button>
          ) : (
            <button
              type="button"
              disabled={stopBusy}
              onClick={handleEmergencyStop}
              className="btn-danger text-xs py-1.5"
            >
              <OctagonAlert className="h-3.5 w-3.5" aria-hidden="true" />
              {stopBusy ? "Stopping…" : "Emergency Stop"}
            </button>
          )}
          <button
            type="button"
            onClick={handleLogout}
            className="btn-secondary text-xs py-1.5"
            aria-label="Sign out"
          >
            <LogOut className="h-3.5 w-3.5" />
          </button>
        </div>
      </header>

      {health?.stopped && (
        <div role="alert" className="border-b border-red-500/50 bg-red-950/80 px-4 py-2 text-xs text-red-100">
          <strong>GLOBAL EMERGENCY STOP ACTIVE</strong> (epoch {health.epoch}). All unfinished tasks were cancelled and new work/reviews/lab runs are refused until explicit human resume.
        </div>
      )}
      {stopError && (
        <div className="px-4 pt-3">
          <ErrorBanner message={stopError} code="STOP_ALERT" onDismiss={() => setStopError(null)} />
        </div>
      )}

      {showResumeConfirm && health && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 px-4" role="dialog" aria-modal="true" aria-label="Confirm Global Resume">
          <div className="surface-card max-w-md space-y-4 p-5">
            <h2 className="text-base font-bold text-ice-50">Confirm Global Resume</h2>
            <p className="text-xs text-ice-200">
              Resuming clears the global stop flag (epoch {health.epoch} → {health.epoch + 1}) so new tasks can be submitted. Previously cancelled tasks remain permanently cancelled.
            </p>
            <div className="flex justify-end gap-2">
              <button type="button" className="btn-secondary text-xs" onClick={() => setShowResumeConfirm(false)}>
                Keep Stopped
              </button>
              <button type="button" className="btn-primary text-xs" onClick={handleGlobalResume}>
                Confirm Resume
              </button>
            </div>
          </div>
        </div>
      )}

      <div className="mx-auto flex max-w-[1440px]">
        <aside
          className={`${
            menuOpen ? "block" : "hidden"
          } w-56 shrink-0 border-r border-navy-700 bg-navy-900/60 p-3 lg:block`}
        >
          <nav aria-label="Primary navigation" className="space-y-1">
            {NAV_ITEMS.map(({ to, label, icon: Icon, end }) => (
              <NavLink
                key={to}
                to={to}
                end={end}
                onClick={() => setMenuOpen(false)}
                className={({ isActive }) =>
                  `flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm font-medium transition ${
                    isActive
                      ? "bg-cyanx-400/15 text-cyanx-400 border border-cyanx-400/30"
                      : "text-ice-200 hover:bg-navy-800 border border-transparent"
                  }`
                }
              >
                <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
                <span>{label}</span>
              </NavLink>
            ))}
          </nav>
          <div className="mt-6 rounded-lg border border-navy-700/70 bg-navy-950 p-3 text-[11px] text-ice-400 space-y-1">
            <div className="font-semibold text-ice-200">Policy {health?.policy_version || "v1"}</div>
            <div>Epoch: <span className="font-mono text-ice-200">{health?.epoch ?? "—"}</span></div>
            <div>Loopback local demo only.</div>
          </div>
        </aside>

        <main className="min-w-0 flex-1 p-4 sm:p-6">
          <div aria-live="polite" className="sr-only">
            {liveTick ? `${liveTick.type}: ${liveTick.summary}` : ""}
          </div>
          <Routes>
            <Route path="/" element={<OverviewPage liveTick={liveTick} />} />
            <Route path="/agents" element={<DirectoryPage />} />
            <Route path="/agents/:id" element={<ProfilePage />} />
            <Route path="/tasks" element={<WorkspacePage liveTick={liveTick} stopped={Boolean(health?.stopped)} />} />
            <Route path="/tasks/:id" element={<WorkspacePage liveTick={liveTick} stopped={Boolean(health?.stopped)} />} />
            <Route path="/lab" element={<LabPage />} />
            <Route path="/audit" element={<AuditPage liveTick={liveTick} />} />
          </Routes>
        </main>
      </div>
    </div>
  );
}

export default function App() {
  return (
    <BrowserRouter>
      <AppShell />
    </BrowserRouter>
  );
}
