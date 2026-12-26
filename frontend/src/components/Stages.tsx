const STAGES = [
  "Understanding",
  "Checking data",
  "Clarification",
  "Validating",
  "Querying",
  "Preparing answer",
];

function stageIndex(state: string): { active: number; complete: number; stopped: boolean } {
  switch (state) {
    case "RECEIVED":
    case "AUTHORIZED":
      return { active: 0, complete: 0, stopped: false };
    case "CONTEXT_RETRIEVED":
    case "INTENT_READY":
      return { active: 1, complete: 1, stopped: false };
    case "CLARIFICATION_REQUIRED":
      return { active: 2, complete: 1, stopped: true };
    case "CLARIFICATION_RECEIVED":
      return { active: 2, complete: 2, stopped: false };
    case "PLAN_READY":
    case "SQL_CANDIDATE":
    case "VALIDATING":
      return { active: 3, complete: 3, stopped: false };
    case "READY_TO_EXECUTE":
    case "RUNNING":
      return { active: 4, complete: 4, stopped: false };
    case "SUCCEEDED":
    case "PARTIAL":
    case "RESULT_VALIDATED":
    case "ANSWER_READY":
      return { active: 5, complete: 5, stopped: false };
    case "DELIVERED":
      return { active: 6, complete: 6, stopped: false };
    case "UNSUPPORTED":
    case "DENIED":
    case "REJECTED":
    case "FAILED":
    case "TIMED_OUT":
    case "CANCELLED":
      return { active: -1, complete: 0, stopped: true };
    default:
      return { active: 0, complete: 0, stopped: false };
  }
}

export function Stages({ state }: { state: string }) {
  const { active, complete, stopped } = stageIndex(state);
  return (
    <div className="stages" role="status" aria-live="polite">
      {STAGES.map((stage, index) => {
        const isDone = !stopped && index < complete;
        const isActive = !stopped && index === active;
        return (
          <span
            key={stage}
            className={`stage ${isDone ? "done" : ""} ${isActive ? "active" : ""}`}
          >
            <span className="stage-dot" aria-hidden />
            {stage}
          </span>
        );
      })}
    </div>
  );
}
