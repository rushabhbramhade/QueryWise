export function formatDateTime(value: string | null | undefined): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString(undefined, {
    day: "2-digit",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function formatDate(value: string | null | undefined): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleDateString(undefined, { day: "2-digit", month: "short", year: "numeric" });
}

export function relativeTime(value: string | null | undefined): string {
  if (!value) return "unknown";
  const date = new Date(value);
  const seconds = Math.round((Date.now() - date.getTime()) / 1000);
  if (Number.isNaN(seconds)) return "unknown";
  if (seconds < 60) return "just now";
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours} hr ago`;
  const days = Math.round(hours / 24);
  return `${days} day${days === 1 ? "" : "s"} ago`;
}

export function formatValue(value: unknown, unit = "number"): string {
  if (value === null || value === undefined) return "—";
  if (typeof value === "number") {
    if (unit === "currency") {
      return new Intl.NumberFormat(undefined, {
        style: "currency",
        currency: "GBP",
        maximumFractionDigits: 2,
      }).format(value);
    }
    return new Intl.NumberFormat(undefined, { maximumFractionDigits: 2 }).format(value);
  }
  return String(value);
}

export function formatPercent(value: number): string {
  return `${Math.round(value * 100)}%`;
}

export function freshnessTone(mode: string): "live" | "snapshot" | "sync" | "neutral" {
  if (mode === "live") return "live";
  if (mode === "uploaded_snapshot") return "snapshot";
  if (mode === "synced") return "sync";
  return "neutral";
}

export const STATE_LABELS: Record<string, string> = {
  RECEIVED: "Received",
  AUTHORIZED: "Checking access",
  CONTEXT_RETRIEVED: "Reading approved definitions",
  INTENT_READY: "Understanding the question",
  CLARIFICATION_REQUIRED: "Clarification needed",
  CLARIFICATION_RECEIVED: "Clarification received",
  UNSUPPORTED: "Unsupported",
  NOT_SUPPORTED: "Not supported",
  DENIED: "Not permitted",
  PLAN_READY: "Building a plan",
  SQL_CANDIDATE: "Preparing the query",
  VALIDATING: "Validating safety rules",
  REJECTED: "Blocked by policy",
  READY_TO_EXECUTE: "Ready to query",
  RUNNING: "Querying the source",
  SUCCEEDED: "Query complete",
  PARTIAL: "Partial result",
  FAILED: "Failed",
  TIMED_OUT: "Timed out",
  CANCELLED: "Cancelled",
  RESULT_VALIDATED: "Checking the result",
  ANSWER_READY: "Preparing the answer",
  DELIVERED: "Answer ready",
};

export const TERMINAL_STATES = new Set([
  "DELIVERED",
  "UNSUPPORTED",
  "NOT_SUPPORTED",
  "DENIED",
  "REJECTED",
  "FAILED",
  "TIMED_OUT",
  "CANCELLED",
  "CLARIFICATION_REQUIRED",
  "ACTION_REQUIRED",
]);

export function decisionLabel(decision: string | null): string {
  switch (decision) {
    case "CLEAR":
      return "Clear question";
    case "AMBIGUOUS":
      return "Needs clarification";
    case "UNSUPPORTED":
      return "Unsupported";
    case "NOT_SUPPORTED":
      return "Not supported";
    case "DENIED":
      return "Not permitted";
    default:
      return "In progress";
  }
}

export function downloadCsv(filename: string, rows: Record<string, unknown>[]) {
  if (!rows.length) return;
  const headers = Object.keys(rows[0]);
  const escape = (value: unknown) => {
    const text = value === null || value === undefined ? "" : String(value);
    return /[",\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
  };
  const csv = [headers.join(","), ...rows.map((row) => headers.map((h) => escape(row[h])).join(","))].join(
    "\n",
  );
  const blob = new Blob([csv], { type: "text/csv;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.click();
  URL.revokeObjectURL(url);
}

export function titleCase(value: string): string {
  return value
    .replace(/_/g, " ")
    .replace(/\b\w/g, (character) => character.toUpperCase());
}
