import type {
  AgentCard,
  AgentProfile,
  ApiErrorBody,
  AuditEventItem,
  DatasetsCatalog,
  DiscoveryRecord,
  HealthInfo,
  LabRun,
  MessageRecord,
  NetworkOverview,
  OwnerItem,
  ReputationEventItem,
  ReviewAttemptItem,
  SecurityIncidentItem,
  SessionInfo,
  TaskDetail,
  TaskReport,
  TaskSummary,
  TrustPassport,
} from "../types";

export class ApiClientError extends Error {
  code: string;
  status: number;
  requestId?: string;
  retryable: boolean;
  fieldErrors: Record<string, string>;

  constructor(status: number, body: ApiErrorBody) {
    super(body.message || `HTTP ${status}`);
    this.status = status;
    this.code = body.code || "ERROR";
    this.requestId = body.request_id;
    this.retryable = Boolean(body.retryable);
    this.fieldErrors = body.field_errors || {};
  }
}

let csrfToken = "";

export function setCsrfToken(token: string) {
  csrfToken = token;
}

export function getCsrfToken(): string {
  return csrfToken;
}

export function makeIdempotencyKey(prefix: string): string {
  return `${prefix}-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
}

async function request<T>(
  path: string,
  options: RequestInit & { idempotencyKey?: string; skipCsrf?: boolean } = {}
): Promise<T> {
  const { idempotencyKey, skipCsrf, headers, ...rest } = options;
  const method = (rest.method || "GET").toUpperCase();
  const finalHeaders: Record<string, string> = {
    ...(headers as Record<string, string> | undefined),
  };
  if (rest.body !== undefined && !finalHeaders["Content-Type"]) {
    finalHeaders["Content-Type"] = "application/json";
  }
  if (!skipCsrf && ["POST", "PUT", "PATCH", "DELETE"].includes(method) && csrfToken) {
    finalHeaders["X-CSRF-Token"] = csrfToken;
  }
  if (idempotencyKey) {
    finalHeaders["Idempotency-Key"] = idempotencyKey;
  }

  const resp = await fetch(`/api/v1${path}`, {
    credentials: "include",
    ...rest,
    method,
    headers: finalHeaders,
  });

  if (!resp.ok) {
    let body: ApiErrorBody = { code: "HTTP_ERROR", message: `Request failed (${resp.status}).` };
    try {
      body = (await resp.json()) as ApiErrorBody;
    } catch {
      // Keep default safe error body.
    }
    throw new ApiClientError(resp.status, body);
  }
  return (await resp.json()) as T;
}

export const api = {
  health: () => request<HealthInfo>("/health"),
  getSession: () => request<SessionInfo>("/session"),
  startSession: async (code: string, operatorLabel = "local-operator") => {
    const res = await request<SessionInfo>("/session", {
      method: "POST",
      skipCsrf: true,
      body: JSON.stringify({ code, operator_label: operatorLabel }),
    });
    if (res.csrf_token) {
      setCsrfToken(res.csrf_token);
    }
    return res;
  },
  endSession: async () => {
    const res = await request<{ authenticated: boolean }>("/session", { method: "DELETE" });
    setCsrfToken("");
    return res;
  },
  network: () => request<NetworkOverview>("/network"),
  datasets: () => request<DatasetsCatalog>("/datasets"),
  owners: () => request<{ items: OwnerItem[] }>("/owners"),
  agents: (params?: { q?: string; capability?: string; status?: string }) => {
    const qs = new URLSearchParams();
    if (params?.q) qs.set("q", params.q);
    if (params?.capability) qs.set("capability", params.capability);
    if (params?.status) qs.set("status", params.status);
    qs.set("limit", "100");
    return request<{ items: AgentCard[]; total: number }>(`/agents?${qs.toString()}`);
  },
  agent: (id: string) => request<AgentProfile>(`/agents/${encodeURIComponent(id)}`),
  agentReputation: (id: string) =>
    request<{ agent_id: string; current_reputation: number; rebuilt_score: number; items: ReputationEventItem[] }>(
      `/agents/${encodeURIComponent(id)}/reputation?limit=100`
    ),
  agentPassport: (id: string) => request<TrustPassport>(`/agents/${encodeURIComponent(id)}/passport`),
  registerAgent: (body: {
    owner_id: string;
    role_template: "analyst" | "verifier" | "reporter";
    name: string;
    description: string;
    capabilities?: string[];
    allowed_operations?: string[];
    denied_operations?: string[];
    availability?: "available" | "busy";
  }) =>
    request<AgentCard>("/agents", {
      method: "POST",
      idempotencyKey: makeIdempotencyKey("reg"),
      body: JSON.stringify(body),
    }),
  disableAgent: (id: string, reason: string) =>
    request<{ agent_id: string; status: string; affected_task_ids: string[] }>(
      `/agents/${encodeURIComponent(id)}/disable`,
      {
        method: "POST",
        idempotencyKey: makeIdempotencyKey("dis"),
        body: JSON.stringify({ reason }),
      }
    ),
  tasks: (params?: { state?: string }) => {
    const qs = new URLSearchParams({ limit: "50" });
    if (params?.state) qs.set("state", params.state);
    return request<{ items: TaskSummary[]; total: number }>(`/tasks?${qs.toString()}`);
  },
  task: (id: string) => request<TaskDetail>(`/tasks/${encodeURIComponent(id)}`),
  taskDiscoveries: (id: string) =>
    request<{ task_id: string; items: DiscoveryRecord[] }>(`/tasks/${encodeURIComponent(id)}/discoveries`),
  taskMessages: (id: string) =>
    request<{ task_id: string; items: MessageRecord[] }>(`/tasks/${encodeURIComponent(id)}/messages`),
  taskReport: (id: string) => request<TaskReport>(`/tasks/${encodeURIComponent(id)}/report`),
  createTask: (body: {
    dataset_id: string;
    description: string;
    weights: { cost: number; quality: number; speed: number };
    quality_floor: number;
    mode: "mock" | "live";
  }) =>
    request<{ id: string; state: string; revision: number; input_digest: string }>("/tasks", {
      method: "POST",
      idempotencyKey: makeIdempotencyKey("task"),
      body: JSON.stringify(body),
    }),
  pauseTask: (id: string, expectedRevision: number, reason?: string) =>
    request<{ id: string; state: string; revision: number }>(`/tasks/${encodeURIComponent(id)}/pause`, {
      method: "POST",
      idempotencyKey: makeIdempotencyKey("pause"),
      body: JSON.stringify({ expected_revision: expectedRevision, reason }),
    }),
  resumeTask: (id: string, expectedRevision: number) =>
    request<{ id: string; state: string; revision: number }>(`/tasks/${encodeURIComponent(id)}/resume`, {
      method: "POST",
      idempotencyKey: makeIdempotencyKey("resume"),
      body: JSON.stringify({ expected_revision: expectedRevision }),
    }),
  retryTask: (id: string, expectedRevision: number) =>
    request<{ id: string; state: string; revision: number }>(`/tasks/${encodeURIComponent(id)}/retry`, {
      method: "POST",
      idempotencyKey: makeIdempotencyKey("retry"),
      body: JSON.stringify({ expected_revision: expectedRevision }),
    }),
  cancelTask: (id: string, reason: string) =>
    request<{ id: string; state: string; revision: number }>(`/tasks/${encodeURIComponent(id)}/cancel`, {
      method: "POST",
      idempotencyKey: makeIdempotencyKey("cancel"),
      body: JSON.stringify({ reason }),
    }),
  correctTask: (id: string) =>
    request<{ id: string; state: string }>(`/tasks/${encodeURIComponent(id)}/correct`, {
      method: "POST",
      idempotencyKey: makeIdempotencyKey("correct"),
    }),
  startLabRun: (scenario: "impersonation" | "fake-reviews" | "bad-work") =>
    request<{ run_id: string; scope_id: string; scenario: string; execution_state: string }>("/lab/runs", {
      method: "POST",
      idempotencyKey: makeIdempotencyKey(`lab-${scenario}`),
      body: JSON.stringify({ scenario }),
    }),
  labRuns: () => request<{ items: LabRun[] }>("/lab/runs?limit=25"),
  labRun: (id: string) => request<LabRun>(`/lab/runs/${encodeURIComponent(id)}`),
  incidents: (params?: { run_id?: string; scope?: string }) => {
    const qs = new URLSearchParams({ limit: "50" });
    if (params?.run_id) qs.set("run_id", params.run_id);
    if (params?.scope) qs.set("scope", params.scope);
    return request<{ items: SecurityIncidentItem[] }>(`/incidents?${qs.toString()}`);
  },
  reviewAttempts: (scope: string) =>
    request<{ items: ReviewAttemptItem[] }>(`/review-attempts?scope=${encodeURIComponent(scope)}&limit=50`),
  audit: (params: {
    after?: number;
    task_id?: string;
    agent_id?: string;
    run_id?: string;
    type?: string;
    severity?: string;
    q?: string;
    scope?: string;
    order?: "asc" | "desc";
    limit?: number;
  }) => {
    const qs = new URLSearchParams();
    if (params.after) qs.set("after", String(params.after));
    if (params.task_id) qs.set("task_id", params.task_id);
    if (params.agent_id) qs.set("agent_id", params.agent_id);
    if (params.run_id) qs.set("run_id", params.run_id);
    if (params.type) qs.set("type", params.type);
    if (params.severity) qs.set("severity", params.severity);
    if (params.q) qs.set("q", params.q);
    if (params.scope) qs.set("scope", params.scope);
    qs.set("order", params.order || "desc");
    qs.set("limit", String(params.limit || 50));
    return request<{ items: AuditEventItem[]; next_cursor: number | null; has_more: boolean; high_watermark: number }>(
      `/audit?${qs.toString()}`
    );
  },
  systemStop: (reason: string, idempotencyKey: string) =>
    request<{
      stopped: boolean;
      epoch: number;
      operator_id: string;
      changed_at: string;
      cancelled_task_count: number;
      aborted_run_count: number;
    }>("/system/stop", {
      method: "POST",
      idempotencyKey,
      body: JSON.stringify({ reason }),
    }),
  systemResume: (expectedEpoch: number, reason: string) =>
    request<{ stopped: boolean; epoch: number; operator_id: string; changed_at: string }>("/system/resume", {
      method: "POST",
      idempotencyKey: makeIdempotencyKey("sys-resume"),
      body: JSON.stringify({ confirm: true, expected_epoch: expectedEpoch, reason }),
    }),
};
