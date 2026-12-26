import type { ReactNode } from "react";

const TONES: Record<string, string> = {
  live: "badge badge-live",
  synced: "badge badge-sync",
  uploaded_snapshot: "badge badge-snapshot",
  connected: "badge badge-live",
  attention: "badge badge-warning",
  disconnected: "badge badge-neutral",
  error: "badge badge-error",
  approved: "badge badge-approved",
  draft: "badge badge-draft",
  pending: "badge badge-pending",
  retired: "badge badge-retired",
  success: "badge badge-success",
  failed: "badge badge-error",
  running: "badge badge-sync",
  queued: "badge badge-info",
  denied: "badge badge-denied",
  unsupported: "badge badge-warning",
  ambiguous: "badge badge-pending",
  clear: "badge badge-approved",
};

export function Badge({
  tone,
  children,
  dot = false,
}: {
  tone: string;
  children: ReactNode;
  dot?: boolean;
}) {
  return (
    <span className={TONES[tone] ?? "badge badge-neutral"}>
      {dot && <span className="dot" aria-hidden />}
      {children}
    </span>
  );
}

export function FreshnessBadge({ mode }: { mode: string }) {
  if (mode === "live") {
    return (
      <Badge tone="live" dot>
        Live
      </Badge>
    );
  }
  if (mode === "uploaded_snapshot") {
    return <Badge tone="uploaded_snapshot">Uploaded snapshot</Badge>;
  }
  if (mode === "synced") {
    return <Badge tone="synced">Synchronized</Badge>;
  }
  return <Badge tone="disconnected">Not connected</Badge>;
}

const DECISION_LABELS: Record<string, string> = {
  CLEAR: "Clear",
  AMBIGUOUS: "Clarification",
  UNSUPPORTED: "Unsupported",
  NOT_SUPPORTED: "Not supported",
  DENIED: "Not permitted",
};

export function decisionLabel(decision: string | null): string {
  if (!decision) return "In progress";
  return DECISION_LABELS[decision] ?? decision;
}

export function stateLabel(state: string): string {
  return STATE_TEXT[state] ?? state.replace(/_/g, " ");
}

export function DecisionBadge({ decision }: { decision: string | null }) {
  if (!decision) return <Badge tone="neutral">In progress</Badge>;
  const map: Record<string, string> = {
    CLEAR: "clear",
    AMBIGUOUS: "ambiguous",
    UNSUPPORTED: "unsupported",
    NOT_SUPPORTED: "not_supported",
    DENIED: "denied",
  };
  return <Badge tone={map[decision] ?? "neutral"}>{decisionLabel(decision)}</Badge>;
}

const STATE_TONES: Record<string, string> = {
  DELIVERED: "success",
  PARTIAL: "warning",
  CLARIFICATION_REQUIRED: "pending",
  UNSUPPORTED: "unsupported",
  NOT_SUPPORTED: "not_supported",
  DENIED: "denied",
  REJECTED: "rejected",
  FAILED: "failed",
  TIMED_OUT: "failed",
  CANCELLED: "neutral",
  RUNNING: "running",
};

const STATE_TEXT: Record<string, string> = {
  DELIVERED: "Delivered",
  PARTIAL: "Partial",
  CLARIFICATION_REQUIRED: "Clarification",
  UNSUPPORTED: "Unsupported",
  NOT_SUPPORTED: "Not supported",
  DENIED: "Not permitted",
  REJECTED: "Blocked",
  FAILED: "Failed",
  TIMED_OUT: "Timed out",
  CANCELLED: "Cancelled",
  RUNNING: "Running",
};

const ACTION_TONES: Record<string, string> = {
  EXECUTED: "success",
  PREVIEW: "warning",
  CANCELLED: "neutral",
  EXPIRED: "neutral",
  FAILED: "failed",
};

const ACTION_TEXT: Record<string, string> = {
  EXECUTED: "Change applied",
  PREVIEW: "Waits for confirmation",
  CANCELLED: "Discarded",
  EXPIRED: "Preview expired",
  FAILED: "Change failed",
};

/** A write shows the state of its action, because the query stays at "action required" forever. */
export function ActionStatusBadge({ status, undone = false }: { status: string; undone?: boolean }) {
  if (undone) return <Badge tone="live">Deleted, then restored</Badge>;
  return <Badge tone={ACTION_TONES[status] ?? "neutral"}>{ACTION_TEXT[status] ?? status.toLowerCase()}</Badge>;
}

export function QueryStateBadge({ state }: { state: string }) {
  return <Badge tone={STATE_TONES[state] ?? "neutral"}>{stateLabel(state)}</Badge>;
}

export function StatusBadge({ status }: { status: string }) {
  return (
    <Badge tone={status} dot={status === "connected" || status === "running"}>
      {status.replace(/_/g, " ")}
    </Badge>
  );
}
