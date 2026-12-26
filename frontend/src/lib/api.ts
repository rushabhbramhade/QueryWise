import {
  ApiError,
  type ActionInfo,
  type AuditEvent,
  type Catalog,
  type Conversation,
  type ConversationSummary,
  type DataObject,
  type DataTable,
  type DataTableRows,
  type Job,
  type Overview,
  type QueryOut,
  type QuerySummary,
  type Report,
  type Session,
  type Source,
  type User,
} from "./types";

const BASE = (import.meta.env.VITE_API_BASE_URL as string | undefined)?.replace(/\/$/, "") || "/api/v1";
const TOKEN_KEY = "qw_token";

export function getToken(): string | null {
  return localStorage.getItem(TOKEN_KEY);
}

export function setToken(token: string | null) {
  if (token) localStorage.setItem(TOKEN_KEY, token);
  else localStorage.removeItem(TOKEN_KEY);
}

export const authEvents = new EventTarget();

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const token = getToken();
  const headers = new Headers(init.headers);
  if (token) headers.set("Authorization", `Bearer ${token}`);
  if (init.body && !(init.body instanceof FormData)) {
    headers.set("Content-Type", "application/json");
  }
  const response = await fetch(`${BASE}${path}`, { ...init, headers });
  if (response.status === 401) {
    setToken(null);
    authEvents.dispatchEvent(new Event("unauthorized"));
  }
  if (!response.ok) {
    let code = `HTTP_${response.status}`;
    let message = "Something went wrong. Try again.";
    try {
      const payload = await response.json();
      const detail = payload?.detail;
      if (typeof detail === "string") message = detail;
      else if (detail) {
        code = detail.code ?? code;
        message = detail.message ?? message;
      }
    } catch {
      /* non-JSON error body */
    }
    throw new ApiError(response.status, code, message);
  }
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

export const api = {
  login: (email: string, password: string) =>
    request<Session>("/auth/login", {
      method: "POST",
      body: JSON.stringify({ email, password }),
    }),
  me: () => request<Session>("/auth/me"),
  overview: () => request<Overview>("/overview"),
  sources: () => request<Source[]>("/sources"),
  createSource: (payload: Record<string, unknown>) =>
    request<Source>("/sources", { method: "POST", body: JSON.stringify(payload) }),
  testSource: (id: string) =>
    request<{ ok: boolean; message: string; detail: Record<string, unknown> }>(
      `/sources/${id}/test`,
      { method: "POST" },
    ),
  sourceObjects: (id: string) => request<DataObject[]>(`/sources/${id}/objects`),
  updateScope: (id: string, allowed: string[], excluded: string[]) =>
    request<Source>(`/sources/${id}/scope`, {
      method: "PUT",
      body: JSON.stringify({ allowed_objects: allowed, excluded_columns: excluded }),
    }),
  refreshSchema: (id: string) =>
    request<Job>(`/sources/${id}/refresh-schema`, { method: "POST" }),
  disconnectSource: (id: string) =>
    request<Source>(`/sources/${id}`, { method: "DELETE" }),
  catalog: (sourceId?: string) =>
    request<Catalog>(`/semantic-models${sourceId ? `?source_id=${sourceId}` : ""}`),
  setMetricStatus: (id: string, status: string) =>
    request(`/semantic-models/metrics/${id}/status`, {
      method: "PATCH",
      body: JSON.stringify({ status }),
    }),
  updateMetric: (id: string, payload: Record<string, unknown>) =>
    request(`/semantic-models/metrics/${id}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),
  deleteMetric: (id: string) =>
    request(`/semantic-models/metrics/${id}`, { method: "DELETE" }),
  setGlossaryStatus: (id: string, status: string) =>
    request(`/semantic-models/glossary/${id}/status`, {
      method: "PATCH",
      body: JSON.stringify({ status }),
    }),
  createTerm: (payload: Record<string, unknown>) =>
    request("/semantic-models/glossary", { method: "POST", body: JSON.stringify(payload) }),
  updateTerm: (id: string, payload: Record<string, unknown>) =>
    request(`/semantic-models/glossary/${id}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),
  deleteTerm: (id: string) => request(`/semantic-models/glossary/${id}`, { method: "DELETE" }),
  setRelationshipStatus: (id: string, status: string) =>
    request(`/semantic-models/relationships/${id}/status`, {
      method: "PATCH",
      body: JSON.stringify({ status }),
    }),
  createRelationship: (payload: Record<string, unknown>) =>
    request("/semantic-models/relationships", { method: "POST", body: JSON.stringify(payload) }),
  deleteRelationship: (id: string) =>
    request(`/semantic-models/relationships/${id}`, { method: "DELETE" }),
  createMetric: (payload: Record<string, unknown>) =>
    request("/semantic-models/metrics", { method: "POST", body: JSON.stringify(payload) }),
  ask: (payload: { question: string; conversation_id?: string | null; source_id?: string | null }) =>
    request<QueryOut>("/queries", { method: "POST", body: JSON.stringify(payload) }),
  getQuery: (id: string) => request<QueryOut>(`/queries/${id}`),
  answerClarification: (id: string, optionId: string | null, freeText?: string) =>
    request<QueryOut>(`/queries/${id}/clarifications`, {
      method: "POST",
      body: JSON.stringify(
        optionId ? { option_id: optionId } : { free_text: freeText ?? "" },
      ),
    }),
  cancelQuery: (id: string) => request<QueryOut>(`/queries/${id}/cancel`, { method: "POST" }),
  actionToken: (id: string) =>
    request<{ token: string; expires_at: string }>(`/actions/${id}/token`),
  confirmAction: (id: string, token: string, confirmText?: string) =>
    request<ActionInfo>(`/actions/${id}/confirm`, {
      method: "POST",
      body: JSON.stringify({ token, confirm_text: confirmText ?? null }),
    }),
  cancelAction: (id: string) =>
    request<ActionInfo>(`/actions/${id}/cancel`, { method: "POST" }),
  undoAction: (id: string) =>
    request<ActionInfo>(`/actions/${id}/undo`, { method: "POST" }),
  previewAction: (payload: Record<string, unknown>) =>
    request<ActionInfo>("/actions/previews", { method: "POST", body: JSON.stringify(payload) }),
  actionHistory: () => request<ActionInfo[]>("/actions"),
  dataObjects: () => request<DataTable[]>("/data/objects"),
  dataRows: (name: string, params: { limit?: number; offset?: number } = {}) => {
    const search = new URLSearchParams();
    if (params.limit) search.set("limit", String(params.limit));
    if (params.offset) search.set("offset", String(params.offset));
    const suffix = search.toString() ? `?${search.toString()}` : "";
    return request<DataTableRows>(`/data/objects/${encodeURIComponent(name)}/rows${suffix}`);
  },
  reports: () => request<Report[]>("/reports"),
  createReport: (payload: { query_id: string; title: string; description?: string }) =>
    request<Report>("/reports", { method: "POST", body: JSON.stringify(payload) }),
  updateReport: (id: string, payload: { title?: string; description?: string }) =>
    request<Report>(`/reports/${id}`, { method: "PATCH", body: JSON.stringify(payload) }),
  deleteReport: (id: string) => request(`/reports/${id}`, { method: "DELETE" }),
  resetDemoSource: (id: string) =>
    request<Source>(`/sources/${id}/reset-demo`, { method: "POST" }),
  history: (params: { limit?: number; search?: string; state?: string } = {}) => {
    const search = new URLSearchParams();
    if (params.limit) search.set("limit", String(params.limit));
    if (params.search) search.set("search", params.search);
    if (params.state) search.set("state", params.state);
    const suffix = search.toString() ? `?${search.toString()}` : "";
    return request<QuerySummary[]>(`/history${suffix}`);
  },
  conversations: () => request<ConversationSummary[]>("/conversations"),
  conversation: (id: string) => request<Conversation>(`/conversations/${id}`),
  feedback: (queryId: string, verdict: "correct" | "incorrect", comment?: string) =>
    request("/feedback", {
      method: "POST",
      body: JSON.stringify({ query_id: queryId, verdict, comment }),
    }),
  team: () => request<User[]>("/team"),
  auditEvents: (limit = 50) => request<AuditEvent[]>(`/audit-events?limit=${limit}`),
  job: (id: string) => request<Job>(`/jobs/${id}`),
  importFile: (file: File) => {
    const form = new FormData();
    form.append("file", file);
    return request<Job>("/files/imports", { method: "POST", body: form });
  },
};
