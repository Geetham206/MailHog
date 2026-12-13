// TanStack Query hooks. Query keys are grouped per case so SSE events can invalidate precisely.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, ApiError } from "./client";
import type {
  Approval, AuditEvent, AuditVerify, BusinessRule, Case, Classification, Conflict, Decision, DecisionResult,
  FollowUp, Investigation, KnowledgeItem, Message, Metrics, Notification, Prd, PrdComment, PrdDiff, PrdVersion,
  Ticket, ToolCall, Understanding, Usage, User, ValidationRow,
} from "./types";

export const qk = {
  users: ["users"] as const,
  cases: (f: object) => ["cases", f] as const,
  case: (id: string) => ["case", id] as const,
  messages: (id: string) => ["case", id, "messages"] as const,
  understanding: (id: string) => ["case", id, "understanding"] as const,
  classifications: (id: string) => ["case", id, "classifications"] as const,
  investigation: (id: string) => ["case", id, "investigation"] as const,
  prd: (id: string) => ["case", id, "prd"] as const,
  tickets: (f: object) => ["tickets", f] as const,
  audit: (id: string) => ["case", id, "audit"] as const,
  usage: (id: string) => ["case", id, "usage"] as const,
  toolCalls: (id: string) => ["case", id, "tool-calls"] as const,
  followUps: (id: string) => ["case", id, "follow-ups"] as const,
  validations: (id: string) => ["case", id, "validations"] as const,
  approvals: (f: object) => ["approvals", f] as const,
  notifications: ["notifications"] as const,
  prdVersions: (prdId: string) => ["prd", prdId, "versions"] as const,
  prdVersion: (prdId: string, v: number) => ["prd", prdId, "version", v] as const,
  prdDiff: (prdId: string, a: number, b: number) => ["prd", prdId, "diff", a, b] as const,
  prdComments: (prdId: string) => ["prd", prdId, "comments"] as const,
  knowledge: (f: object) => ["knowledge", f] as const,
  rules: ["business-rules"] as const,
  metrics: (f: object) => ["metrics", f] as const,
  auditVerify: ["audit-verify"] as const,
};

const notFoundIsNull = <T,>(p: Promise<T>): Promise<T | null> =>
  p.catch((e) => {
    if (e instanceof ApiError && e.status === 404) return null;
    throw e;
  });

export const useUsers = () =>
  useQuery({ queryKey: qk.users, queryFn: () => api.get<User[]>("/users"), staleTime: 5 * 60_000 });

export const useCases = (f: { scope?: string; status?: string; type?: string }) =>
  useQuery({ queryKey: qk.cases(f), queryFn: () => api.get<Case[]>("/cases", { ...f, limit: 500 }), refetchInterval: 30_000 });

export const useCase = (id: string) => useQuery({ queryKey: qk.case(id), queryFn: () => api.get<Case>(`/cases/${id}`) });

export const useMessages = (id: string) =>
  useQuery({ queryKey: qk.messages(id), queryFn: () => api.get<Message[]>(`/cases/${id}/messages`, { limit: 500 }) });

export const useUnderstanding = (id: string) =>
  useQuery({ queryKey: qk.understanding(id), queryFn: () => api.get<Understanding>(`/cases/${id}/understanding`) });

export const useClassifications = (id: string) =>
  useQuery({ queryKey: qk.classifications(id), queryFn: () => api.get<Classification[]>(`/cases/${id}/classifications`) });

export const useInvestigation = (id: string) =>
  useQuery({ queryKey: qk.investigation(id), queryFn: () => api.get<Investigation>(`/cases/${id}/investigation`) });

export const usePrd = (caseId: string) =>
  useQuery({ queryKey: qk.prd(caseId), queryFn: () => notFoundIsNull(api.get<Prd>(`/cases/${caseId}/prd`)) });

export const usePrdVersions = (prdId?: string) =>
  useQuery({
    queryKey: qk.prdVersions(prdId ?? ""),
    queryFn: () => api.get<PrdVersion[]>(`/prds/${prdId}/versions`),
    enabled: !!prdId,
  });

export const usePrdVersion = (prdId: string | undefined, v: number | undefined) =>
  useQuery({
    queryKey: qk.prdVersion(prdId ?? "", v ?? 0),
    queryFn: () => api.get<PrdVersion>(`/prds/${prdId}/versions/${v}`),
    enabled: !!prdId && !!v,
  });

export const usePrdDiff = (prdId: string | undefined, a: number, b: number, enabled = true) =>
  useQuery({
    queryKey: qk.prdDiff(prdId ?? "", a, b),
    queryFn: () => api.get<PrdDiff>(`/prds/${prdId}/diff`, { from: a, to: b }),
    enabled: enabled && !!prdId && a > 0 && b > 0 && a !== b,
  });

export const usePrdComments = (prdId?: string) =>
  useQuery({
    queryKey: qk.prdComments(prdId ?? ""),
    queryFn: () => api.get<PrdComment[]>(`/prds/${prdId}/comments`),
    enabled: !!prdId,
  });

export const useTickets = (f: { case_id?: string; status?: string }) =>
  useQuery({ queryKey: qk.tickets(f), queryFn: () => api.get<Ticket[]>("/tickets", f), refetchInterval: 30_000 });

export const useAudit = (id: string) =>
  useQuery({ queryKey: qk.audit(id), queryFn: () => api.get<AuditEvent[]>(`/cases/${id}/audit`, { limit: 1000 }) });

export const useAuditVerify = (enabled: boolean) =>
  useQuery({ queryKey: qk.auditVerify, queryFn: () => api.get<AuditVerify>("/audit/verify"), enabled });

export const useUsage = (id: string) => useQuery({ queryKey: qk.usage(id), queryFn: () => api.get<Usage>(`/cases/${id}/usage`) });

export const useToolCalls = (id: string) =>
  useQuery({ queryKey: qk.toolCalls(id), queryFn: () => api.get<ToolCall[]>(`/cases/${id}/tool-calls`, { limit: 300 }) });

export const useFollowUps = (id: string) =>
  useQuery({ queryKey: qk.followUps(id), queryFn: () => api.get<FollowUp[]>(`/cases/${id}/follow-ups`) });

export const useValidations = (id: string) =>
  useQuery({ queryKey: qk.validations(id), queryFn: () => api.get<ValidationRow[]>(`/cases/${id}/validations`) });

export const useApprovals = (f: { status?: string; mine?: boolean; case_id?: string }) =>
  useQuery({ queryKey: qk.approvals(f), queryFn: () => api.get<Approval[]>("/approvals", f), refetchInterval: 30_000 });

export const useNotifications = (enabled: boolean) =>
  useQuery({
    queryKey: qk.notifications,
    queryFn: () => api.get<Notification[]>("/notifications", { limit: 50 }),
    refetchInterval: 20_000,
    enabled,
  });

export const useKnowledge = (f: { kind?: string; q?: string; as_of?: string }) =>
  useQuery({ queryKey: qk.knowledge(f), queryFn: () => api.get<KnowledgeItem[]>("/knowledge", { ...f, k: 50 }) });

export const useBusinessRules = () =>
  useQuery({ queryKey: qk.rules, queryFn: () => api.get<BusinessRule[]>("/business-rules") });

export const useMetrics = (f: { from?: string; to?: string }) =>
  useQuery({ queryKey: qk.metrics(f), queryFn: () => api.get<Metrics>("/metrics", f), refetchInterval: 60_000 });

// ---- mutations -------------------------------------------------------------------------------
export function useInvalidateCase(caseId: string) {
  const qc = useQueryClient();
  return () => qc.invalidateQueries({ queryKey: ["case", caseId] });
}

export const useCreateCase = () => useMutation({ mutationFn: (text: string) => api.post<Case>("/cases", { text }) });

export function useSendMessage(caseId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: string) => api.post<Message>(`/cases/${caseId}/messages`, { body }),
    onSuccess: () => qc.invalidateQueries({ queryKey: qk.messages(caseId) }),
  });
}

export function useOverride(caseId: string) {
  const inv = useInvalidateCase(caseId);
  return useMutation({
    mutationFn: (b: { label: string; reason: string }) =>
      api.post<Classification>(`/cases/${caseId}/classifications/override`, b),
    onSuccess: inv,
  });
}

export function useDecideApproval() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (b: { id: string; decision: "approve" | "reject"; comment: string }) =>
      api.post<DecisionResult>(`/approvals/${b.id}/decision`, { decision: b.decision, comment: b.comment }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["approvals"] });
      qc.invalidateQueries({ queryKey: ["case"] });
    },
  });
}

export function usePatchTicket() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (b: { id: string; status?: string; assignee_id?: string | null; comment?: string }) => {
      const { id, ...rest } = b;
      return api.patch<Ticket>(`/tickets/${id}`, rest);
    },
    onSettled: () => qc.invalidateQueries({ queryKey: ["tickets"] }),
  });
}

export function useResolveConflict(caseId: string) {
  const inv = useInvalidateCase(caseId);
  return useMutation({
    mutationFn: (b: { id: string; option: string; rationale: string; new_statement?: string | null }) => {
      const { id, ...rest } = b;
      return api.post<Record<string, unknown>>(`/conflicts/${id}/resolve`, rest);
    },
    onSuccess: inv,
  });
}

export function usePatchPrdSection(caseId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (b: { prdId: string; section: string; value: unknown; change_reason: string }) =>
      api.patch<Record<string, unknown>>(`/prds/${b.prdId}/sections/${b.section}`, {
        value: b.value,
        change_reason: b.change_reason,
      }),
    onSettled: (_d, _e, b) => {
      qc.invalidateQueries({ queryKey: ["case", caseId] });
      qc.invalidateQueries({ queryKey: ["prd", b.prdId] });
    },
  });
}

export function useAddPrdComment() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (b: { prdId: string; section: string; body: string; version?: number }) =>
      api.post<Record<string, unknown>>(`/prds/${b.prdId}/comments`, {
        section: b.section,
        body: b.body,
        version: b.version,
      }),
    onSuccess: (_d, b) => qc.invalidateQueries({ queryKey: qk.prdComments(b.prdId) }),
  });
}

export function useMarkRead() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api.post<Notification>(`/notifications/${id}/read`),
    onSuccess: () => qc.invalidateQueries({ queryKey: qk.notifications }),
  });
}

export function useFeedback() {
  return useMutation({
    mutationFn: (b: { case_id?: string; target_type: string; target_id?: string; verdict: string; correction?: string }) =>
      api.post<Record<string, unknown>>("/feedback", b),
  });
}

export function useConfirmResolution(caseId: string) {
  const inv = useInvalidateCase(caseId);
  return useMutation({
    mutationFn: (b: { resolved: boolean; comment?: string }) =>
      api.post<Record<string, unknown>>(`/cases/${caseId}/confirm-resolution`, b),
    onSuccess: inv,
  });
}

export function useUploadKnowledge() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (file: File) => {
      const form = new FormData();
      form.append("file", file);
      return api.upload<{ job_id: string; status: string }>("/knowledge", form);
    },
    onSuccess: () => setTimeout(() => qc.invalidateQueries({ queryKey: ["knowledge"] }), 4000),
  });
}

export type { Decision, Conflict };
