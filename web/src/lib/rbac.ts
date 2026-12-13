// Mirror of CONTRACTS §8 (resolve/core/rbac.py). The UI only hides actions; the API enforces.
export type Role =
  | "requester"
  | "ops_manager"
  | "product_manager"
  | "engineer"
  | "eng_lead"
  | "compliance_officer"
  | "admin";

const BASE = ["case.create", "case.message", "case.read.own", "feedback.give"];

const PERMISSIONS: Record<Role, string[]> = {
  requester: [...BASE],
  ops_manager: [...BASE, "case.read.team", "approval.decide"],
  product_manager: [
    ...BASE, "case.read.all", "classification.override", "prd.edit", "ticket.write", "approval.decide",
    "conflict.resolve", "knowledge.write", "metrics.read",
  ],
  engineer: [
    ...BASE, "case.read.all", "classification.override", "ticket.write", "data.unmasked", "approval.decide",
    "knowledge.write", "metrics.read",
  ],
  eng_lead: [
    ...BASE, "case.read.all", "classification.override", "ticket.write", "data.unmasked", "approval.decide",
    "conflict.resolve", "knowledge.write", "metrics.read", "audit.read.all",
  ],
  compliance_officer: [...BASE, "case.read.all", "approval.decide", "knowledge.write", "audit.read.all"],
  admin: [
    ...BASE, "case.read.team", "case.read.all", "classification.override", "prd.edit", "ticket.write",
    "data.unmasked", "approval.decide", "conflict.resolve", "knowledge.write", "audit.read.all", "audit.verify",
    "users.manage", "metrics.read",
  ],
};

export function hasPerm(role: string | undefined | null, perm: string): boolean {
  if (!role) return false;
  return (PERMISSIONS[role as Role] ?? []).includes(perm);
}

export function canDecide(role: string | undefined | null, requiredRole: string): boolean {
  return hasPerm(role, "approval.decide") && (role === "admin" || role === requiredRole);
}

export const ROLE_LABEL: Record<string, string> = {
  requester: "Requester",
  ops_manager: "Ops manager",
  product_manager: "Product manager",
  engineer: "Engineer",
  eng_lead: "Engineering lead",
  compliance_officer: "Compliance officer",
  admin: "Admin",
};
