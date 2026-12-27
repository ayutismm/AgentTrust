export interface HealthInfo {
  status: string;
  database: { ready: boolean; foreign_keys: boolean; schema_version: string | null };
  default_mode: "mock" | "live";
  live_available: boolean;
  lab_enabled: boolean;
  stopped: boolean;
  epoch: number;
  policy_version: string;
}

export interface SessionInfo {
  authenticated: boolean;
  operator_id?: string;
  csrf_token?: string;
  ttl_seconds?: number;
}

export interface ApiErrorBody {
  code: string;
  message: string;
  request_id?: string;
  retryable?: boolean;
  field_errors?: Record<string, string>;
  event_ref?: string;
}

export interface AgentCard {
  id: string;
  scope_id: string;
  owner_id: string;
  owner_name: string;
  name: string;
  description: string;
  role_template: "analyst" | "verifier" | "reporter";
  key_fingerprint: string;
  key_fingerprint_short: string;
  verification_state: string;
  status: string;
  availability: string;
  reputation: number;
  successes: number;
  failures: number;
  capabilities: string[];
  allowed_operations: string[];
  denied_operations: string[];
  registered_at: string;
  version: number;
  disabled_reason?: string | null;
}

export interface ReputationEventItem {
  id: string;
  agent_id: string;
  before: number;
  requested_delta: number;
  applied_delta: number;
  after: number;
  reason_code: string;
  summary: string;
  task_id?: string | null;
  incident_id?: string | null;
  evidence_ref?: string | null;
  policy_version: string;
  effect_key: string;
  created_at: string;
}

export interface VerifiedReviewItem {
  id: string;
  task_id: string;
  reviewer_id: string;
  subject_id: string;
  contribution_id: string;
  rating: number;
  comment: string;
  evidence: Record<string, unknown>;
  award_applied: number;
  award_reason: string;
  created_at: string;
}

export interface AgentProfile extends AgentCard {
  public_key: string;
  collaborations: Array<{
    task_id: string;
    role: string;
    assigned_at: string;
    contribution_ref?: string | null;
  }>;
  reputation_history: ReputationEventItem[];
  reviews_received: VerifiedReviewItem[];
  incidents: Array<{
    id: string;
    category: string;
    severity: string;
    reason_code: string;
    summary: string;
    disposition: string;
    relationship: string;
    created_at: string;
  }>;
}

export interface OwnerItem {
  id: string;
  scope_id: string;
  display_name: string;
  created_at: string;
}

export interface QuoteRow {
  quote_id: string;
  supplier_name: string;
  product: string;
  quantity: number;
  price_paise: number;
  quality: number;
  delivery_days: number;
}

export interface DatasetSpec {
  id: string;
  title: string;
  description: string;
  product: string;
  quantity: number;
  currency: string;
  synthetic: boolean;
  quotes: QuoteRow[];
}

export interface DatasetsCatalog {
  schema_version: number;
  currency: string;
  bounds: { min_quotes: number; max_quotes: number; min_quality: number; max_quality: number };
  presets: Record<string, { label: string; description: string; weights: { cost: number; quality: number; speed: number } }>;
  datasets: DatasetSpec[];
  role_templates: Record<
    string,
    { label: string; capabilities: string[]; operations: string[]; restricted_operations: string[] }
  >;
  policy_version: string;
}

export interface AuditEventItem {
  seq: number;
  at: string;
  scope_id: string;
  task_id?: string | null;
  run_id?: string | null;
  actor_kind: string;
  actor_id: string;
  type: string;
  severity: "info" | "warning" | "security";
  reason_code: string;
  summary: string;
  evidence_ref?: string | null;
  correlation_id?: string | null;
  details?: Record<string, unknown> | null;
}

export interface NetworkOverview {
  scope_id: string;
  mode: "mock" | "live";
  live_available: boolean;
  stopped: boolean;
  epoch: number;
  stopped_reason?: string | null;
  stopped_by?: string | null;
  stopped_at?: string | null;
  counts: {
    agents_total: number;
    agents_active: number;
    tasks_total: number;
    tasks_running: number;
    tasks_completed: number;
    tasks_cancelled: number;
    tasks_blocked: number;
    incidents_total: number;
  };
  focus_task_id?: string | null;
  focus_task_state?: string | null;
  edges: Array<{
    task_id: string;
    message_id?: string;
    from_id: string;
    to_id: string;
    kind: string;
    label: string;
    status: string;
  }>;
  agents: Array<{
    id: string;
    name: string;
    role_template: string;
    status: string;
    availability: string;
    reputation: number;
    owner_id: string;
  }>;
  latest_activity: AuditEventItem[];
  event_cursor: number;
}

export interface DiscoveryCandidate {
  agent_id: string;
  name: string;
  owner_id: string;
  owner_name: string;
  role_template: string;
  reputation: number;
  status: string;
  availability: string;
  verification_state: string;
  eligible: boolean;
  exclusion_reasons: string[];
  matched_preferred_capabilities: string[];
  preferred_coverage_display: string;
  breakdown: {
    reputation: number;
    preferred_coverage_num: number;
    preferred_coverage_den: number;
    preferred_coverage_display: string;
    availability_fit: number;
    permission_fit: number;
  };
  rank_hundredths: number | null;
  rank_display: string | null;
  potential_rank_display: string;
  selected: boolean;
}

export interface DiscoveryRecord {
  id: string;
  task_id: string;
  initiator: string;
  initiator_agent_id?: string | null;
  target_role: string;
  policy_version: string;
  request: {
    target_role: string;
    mandatory_capabilities: string[];
    preferred_capabilities: string[];
    required_operations: string[];
    min_reputation: number;
  };
  candidates: DiscoveryCandidate[];
  chosen_id: string | null;
  tie_break: string;
  created_at: string;
}

export interface MessageRecord {
  id: string;
  task_id: string;
  sender_id: string;
  recipient_id: string;
  kind: string;
  payload: Record<string, unknown>;
  signature: string;
  nonce: string;
  signed_at: string;
  digest: string;
  verification: {
    identity: boolean;
    freshness: boolean;
    replay: boolean;
    authorization: boolean;
    reason_code: string;
  };
  accepted_at: string;
}

export interface Discrepancy {
  quote_id: string | null;
  field: string;
  submitted: unknown;
  expected: unknown;
  source_ref: string;
  rule: string;
}

export interface TaskSummary {
  id: string;
  scope_id: string;
  parent_task_id?: string | null;
  dataset_id: string;
  description: string;
  weights: { cost: number; quality: number; speed: number };
  quality_floor: number;
  policy_version: string;
  mode: "mock" | "live";
  state: string;
  checkpoint: string;
  revision: number;
  result_ref?: string | null;
  reason?: string | null;
  reason_code?: string | null;
  model_calls_used: number;
  cancelled_by?: string | null;
  cancelled_at?: string | null;
  created_at: string;
  updated_at: string;
}

export interface TaskDetail extends TaskSummary {
  frozen_dataset: DatasetSpec;
  input_digest: string;
  participants: Array<{
    role: string;
    agent_id: string;
    name: string;
    reputation: number | null;
    status: string | null;
    assigned_at: string;
    contribution_ref?: string | null;
  }>;
  contributions: Array<{
    id: string;
    actor_id: string;
    kind: string;
    status: string;
    artifact_digest: string;
    source_message_id?: string | null;
    payload: Record<string, unknown>;
    created_at: string;
  }>;
  validations: Array<{
    id: string;
    contribution_id: string;
    verifier_id: string;
    decision: string;
    discrepancies: Discrepancy[];
    approved_snapshot_ref?: string | null;
    approved_snapshot_digest?: string | null;
    explanation: string;
    created_at: string;
  }>;
  discoveries: DiscoveryRecord[];
  messages: MessageRecord[];
  event_cursor: number;
}

export interface TaskReport {
  task_id: string;
  report_id: string;
  artifact_digest: string;
  created_at: string;
  report: {
    winner_id: string | null;
    mode: string;
    weights: { cost: number; quality: number; speed: number };
    quality_floor: number;
    approved_snapshot_ref: string;
    approved_snapshot_digest: string;
    source_facts: Array<Record<string, unknown>>;
    comparison_table: Array<{
      rank: number;
      quote_id: string;
      supplier_name: string;
      price_paise: number;
      price_display: string;
      quality: number;
      delivery_days: number;
      cost_points: string;
      speed_points: string;
      score_hundredths: number;
      score_display: string;
      tie_break_reason: string;
    }>;
    excluded: Array<{ quote_id: string; supplier_name: string; quality: number; quality_floor: number; reason_code: string }>;
    recommendation: {
      winner_id: string | null;
      winner_name: string | null;
      winner_score_display: string | null;
      headline: string;
      runner_up_loss_reason: string;
      limited_comparison: boolean;
      no_eligible_quotes: boolean;
    };
    narrative: string;
    cited_fact_refs: string[];
    caveats_and_limitations: string[];
  };
}

export interface LabCheck {
  id: string;
  label: string;
  expected: unknown;
  observed: unknown;
  passed: boolean | null;
}

export interface LabRun {
  run_id: string;
  scope_id: string;
  scenario: "impersonation" | "fake-reviews" | "bad-work";
  execution_state: string;
  actor_ids: string[];
  target_ids: string[];
  checks: LabCheck[];
  observations: Record<string, unknown>;
  before_after: Record<string, { name: string; before: number; after: number }>;
  reputation_changes: Array<{
    id: string;
    agent_id: string;
    agent_name: string;
    before: number;
    requested_delta: number;
    applied_delta: number;
    after: number;
    reason_code: string;
    evidence_ref?: string | null;
  }>;
  evidence_refs: string[];
  limitations: string[];
  verdict: "contained" | "escaped" | "inconclusive";
  error_message?: string | null;
  created_at: string;
  updated_at: string;
}

export interface SecurityIncidentItem {
  id: string;
  scope_id: string;
  run_id?: string | null;
  task_id?: string | null;
  claimed_id_text?: string | null;
  attributed_actor_id?: string | null;
  category: string;
  severity: string;
  reason_code: string;
  summary: string;
  evidence: Record<string, unknown>;
  disposition: string;
  created_at: string;
}

export interface ReviewAttemptItem {
  id: string;
  scope_id: string;
  run_id?: string | null;
  authenticated_actor_id?: string | null;
  claimed_task_ref: string;
  target_ref: string;
  contribution_ref?: string | null;
  rating?: number | null;
  decision: string;
  reason_code: string;
  accepted_review_id?: string | null;
  created_at: string;
}

export interface TrustPassport {
  passport_version: number;
  label: string;
  signed: boolean;
  generated_at: string;
  agent_id: string;
  name: string;
  role_template: string;
  owner: { id: string; display_name: string };
  verification_state: string;
  status: string;
  key_fingerprint: string;
  public_key: string;
  current_reputation: number;
  statistics: { successes: number; failures: number; verified_reviews_count: number; incidents_count: number };
  capabilities: string[];
  allowed_operations: string[];
  restricted_operations: string[];
  recent_ledger: ReputationEventItem[];
  provenance_note: string;
}
