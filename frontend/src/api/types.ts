export type DagNode = {
  id: string;
  agent: string;
  deps: string[];
  duty: string;
  mode: "read-only" | "workspace-write";
  allowed_paths: string[];
  verify_commands: string[][];
  require_approval: boolean;
  fallback_model: string;
};

export type VerifierResult = {
  argv: string[];
  exit_code: number;
  stdout: string;
  stderr: string;
  passed: boolean;
  timed_out?: boolean;
  duration_ms: number;
};

export type TraceEvent = {
  seq: number;
  run_id: string;
  task_id: string;
  kind: string;
  body: Record<string, unknown>;
  created: string;
};

export type UsageBucket = {
  input_tokens: number;
  output_tokens: number;
  total_tokens: number;
  entries: number;
};

export type UsageRow = {
  provider?: string;
  model?: string;
  day?: string;
  measured_input_tokens: number;
  measured_output_tokens: number;
  measured_tokens: number;
  measured_entries: number;
  measured_cached_tokens?: number | null;
  measured_cache_base_tokens?: number | null;
  estimated_input_tokens: number;
  estimated_output_tokens: number;
  estimated_tokens: number;
  estimated_entries: number;
  entries: number;
};

export type UsageSummary = {
  days: number;
  since: string;
  measured: UsageBucket;
  estimated: UsageBucket;
  by_provider: (UsageRow & { provider: string })[];
  by_model: (UsageRow & { provider: string; model: string })[];
  by_day: (UsageRow & { day: string })[];
};

export type SkillManifestItem = {
  id: string;
  version: string | number;
  mode: string;
};

export type Task = {
  id: string;
  deps: string[];
  profile: string;
  name?: string;
  provider: string;
  model?: string;
  status: string;
  mode?: string;
  text?: string;
  error?: string;
  tokens?: number;
  limit?: number;
  source?: string;
  patch?: string;
  files?: string[];
  secret_hits?: string[];
  verifiers?: VerifierResult[];
  manifest?: SkillManifestItem[];
  attempts?: number;
  verify_commands?: string[][];
  setup_command?: string[];
  setup?: VerifierResult;
  verdict?: "approve" | "changes" | "unclear";
  is_review?: boolean;
  origin?: "" | "fix" | "follow_up";
  round?: number;
  picked?: Picked;
  handover?: string;
  /** Chat turns: what the user wrote, and how the tool picked up the chat. */
  message?: string;
  continued?: "session" | "history" | "";
};

export type TaskContext = {
  brief: string;
  handovers: { step: string; provider: string; text: string }[];
  direct: string;
  truncated: boolean;
};

export type Picked = {
  job: string;
  rank: number;
  skipped: { model: string; reason: string }[];
};

export type StrengthResult = {
  provider: string;
  model: string;
  steps: number;
  checks_passed: number;
  checks_failed: number;
  approved: number;
  changes_requested: number;
  avg_tokens: number | null;
};
export type StrengthResults = {
  jobs: Record<string, StrengthResult[]>;
  minimum: number;
};

export type LineComment = { file: string; line: number; text: string };

export type Issue = {
  number: number;
  title: string;
  body: string;
  url: string;
  labels: string[];
};

export type IssueList = { available: boolean; reason: string; issues: Issue[] };

export type WorkflowFile = {
  path: string;
  name: string;
  digest: string;
  valid: boolean;
  error: string;
  imported: boolean;
  steps: {
    id: string;
    agent: string;
    mode: string;
    verify_commands: string[][];
    duty?: string;
    fallback_model?: string;
  }[];
};

export type Run = {
  id: string;
  objective: string;
  target: string;
  project?: string;
  status: string;
  workspace: string;
  revision?: string;
  result: string;
  created: string;
  allow_write?: boolean;
  budget?: number;
  spent?: number;
  reviewer?: string;
  fix_rounds?: number;
  chat?: boolean;
  tasks: Task[];
};

export type Log = {
  task: string;
  status: string;
  data: unknown;
  created: string;
};

export type ProviderCapabilities = {
  read_only?: boolean;
  workspace_write?: boolean;
  streaming?: boolean;
  reasoning_effort?: boolean;
  measured_usage?: boolean;
};
export type Kind =
  "models" | "roles" | "agents" | "teams" | "skills" | "knowledge";
export type Entry = {
  id: string;
  name: string;
  [key: string]: string | number | boolean | string[];
};
export type QuotaWindow = {
  group: string;
  period: "5h" | "weekly";
  remaining: number;
  resets_at: string | null;
};
export type Quota = {
  windows: QuotaWindow[];
  source: "query" | "last_run";
  checked: string;
};
export type Provider = {
  id: string;
  installed: boolean;
  managed?: boolean;
  available: boolean;
  auth: string;
  auth_type?: "api_key" | "cloud" | "subscription" | "none" | "unknown";
  policy_blocked?: boolean;
  can_login?: boolean;
  quota?: Quota | null;
  details: string;
  models: string[];
  capabilities?: ProviderCapabilities;
};
export type Registry = Record<Kind, Entry[]> & {
  providers: Provider[];
  projects?: Entry[];
};

export type TeamPick = {
  members: string[];
  reviewer: string;
  reasons: Record<string, string>;
};

export type AppState = Registry & {
  projects: Entry[];
  policies: Entry[];
  strengths?: Entry[];
  runs: Run[];
  selected?: Run;
};

export type Preview = {
  preview_id: string;
  brief?: string;
  revision: string;
  budget: number;
  tasks: {
    id: string;
    profile: string;
    name?: string;
    provider: string;
    model: string;
    prompt: string;
    picked?: Picked;
    mode?: string;
    limit?: number;
    setup_command?: string[];
    verify_commands?: string[][];
    manifest: SkillManifestItem[];
  }[];
};
