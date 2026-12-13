// Type aliases over the generated OpenAPI schema, plus hand-written shapes for the S3 endpoints
// that return untyped dicts (their serializers live in resolve/pm, resolve/integrations/tracker.py, …).
import type { components } from "./schema";

type S = components["schemas"];

export type User = S["UserOut"];
export type LoginOut = S["LoginOut"];
export type Case = S["CaseOut"];
export type Message = S["MessageOut"];
export type AuditEvent = S["AuditEventOut"];
export type AuditVerify = S["AuditVerifyOut"];
export type Approval = S["ApprovalOut"];
export type DecisionResult = S["DecisionOut"];
export type KnowledgeItem = S["KnowledgeItemOut"];
export type BusinessRule = S["BusinessRuleOut"];
export type Understanding = S["UnderstandingOut"];
export type Fact = S["FactOut"];
export type Question = S["QuestionOut"];
export type Assumption = S["AssumptionOut"];
export type Classification = S["ClassificationOut"];
export type Investigation = S["InvestigationOut"];
export type Hypothesis = S["HypothesisOut"];
export type Evidence = S["EvidenceOut"];
export type FixAttempt = S["FixAttemptOut"];
export type Escalation = S["EscalationOut"];
export type ToolCall = S["ToolCallOut"];
export type Usage = S["UsageOut"];
export type Metrics = S["MetricsOut"];

// ---- S3 shapes (untyped in OpenAPI) ------------------------------------------------------
export interface PrdVersion {
  id: string;
  prd_id: string;
  version: number;
  change_reason: string | null;
  author_type: string;
  author_id: string | null;
  created_at: string | null;
  content?: Record<string, unknown>;
  markdown?: string;
}

export interface Decision {
  id: string;
  prd_id: string;
  code: string;
  section: string | null;
  statement: string;
  status: "proposed" | "agreed" | "contested" | "superseded";
  proposed_by_user_id: string | null;
  proposed_by: string | null;
  agreed_by: string[];
  agreed_by_names: (string | null)[];
  agreed_at: string | null;
  approval_id: string | null;
  supersedes: string | null;
  superseded_by: string | null;
  created_at: string | null;
}

export interface ConflictOption {
  key: string;
  title: string;
  description: string;
  pros: string[];
  cons: string[];
  compliance_impact?: string;
  keeps_decision?: boolean;
  new_decision_statement?: string | null;
  recommended?: boolean;
}

export interface Conflict {
  id: string;
  label: string;
  prd_id: string;
  decision_id: string;
  decision_code: string | null;
  conflicting_statement: string;
  raised_by_user_id: string;
  raised_by: string | null;
  parties: string[];
  evidence: Record<string, unknown>[];
  options: ConflictOption[];
  recommendation_rationale: string | null;
  status: "open" | "resolved";
  resolution: string | null;
  resolution_decision_code: string | null;
  resolved_by_user_id: string | null;
  created_at: string | null;
  resolved_at: string | null;
}

export interface Prd {
  id: string;
  case_id: string;
  title: string;
  status: string;
  current_version: number;
  approved_version: number | null;
  created_at: string | null;
  version: PrdVersion | null;
  decisions: Decision[];
  locked_sections: string[] | Record<string, unknown>;
  conflicts: Conflict[];
}

export interface PrdDiff {
  prd_id: string;
  from: number;
  to: number;
  changed_sections: string[];
  sections: { section: string; change: string; [k: string]: unknown }[];
  markdown_diff: string;
}

export interface PrdComment {
  id: string;
  version: number;
  section: string;
  user_id: string;
  body: string;
  created_at: string | null;
}

export interface TicketLink {
  direction: "in" | "out";
  kind: "blocks" | "depends_on" | "relates";
  ticket: string;
}

export interface Ticket {
  id: string;
  key: string;
  case_id: string;
  prd_id: string | null;
  kind: "epic" | "story" | "task" | "bug";
  title: string;
  description: string;
  acceptance_criteria: unknown[];
  status: TicketStatus;
  assignee_id: string | null;
  parent_id: string | null;
  prd_section: string | null;
  created_at: string | null;
  updated_at: string | null;
  links?: TicketLink[];
}

export type TicketStatus = "todo" | "in_progress" | "in_review" | "blocked" | "done" | "wont_do";

export interface Notification {
  id: string;
  user_id: string;
  case_id: string | null;
  title: string;
  body: string;
  channel: string;
  read_at: string | null;
  created_at: string | null;
}

export interface FollowUp {
  id: string;
  case_id: string;
  target_user_id: string;
  target: string | null;
  kind: string;
  reason: string;
  next_run_at: string;
  attempts: number;
  status: string;
  created_at: string | null;
}

export interface ValidationRow {
  id: string;
  kind: string;
  result: string;
  details: Record<string, unknown>;
  created_at: string | null;
}
