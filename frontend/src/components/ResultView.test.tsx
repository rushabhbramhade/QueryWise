import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { ResultView } from "./ResultView";
import type { QueryOut } from "../lib/types";

const base: QueryOut = {
  id: "q1",
  conversation_id: null,
  question: "Which database are you using?",
  state: "DELIVERED",
  decision: "CLEAR",
  answer: "You are currently using SQLite as your connected data source.",
  intent: null,
  result: null,
  provenance: null,
  clarification: null,
  system: null,
  records: null,
  action: null,
  answer_kind: null,
  error_code: null,
  error_message: null,
  correlation_id: "c1",
  latency_ms: { total_ms: 12 },
  created_at: "2026-05-15T10:00:00Z",
  completed_at: "2026-05-15T10:00:01Z",
};

function renderQuery(overrides: Partial<QueryOut>) {
  return render(<ResultView query={{ ...base, ...overrides }} canExport={false} />);
}

describe("ResultView", () => {
  it("renders a workspace answer as a system card, not a data answer", () => {
    renderQuery({
      answer_kind: "system_information",
      system: {
        kind: "database_information",
        title: "You are currently using SQLite as your connected data source.",
        facts: [
          { label: "Database", value: "SQLite" },
          { label: "Access", value: "live query (read-only)" },
        ],
        items: ["orders", "customers"],
        items_label: "Approved tables",
      },
    });

    expect(screen.getByText(/as your connected data source/i)).toBeInTheDocument();
    expect(screen.getByText("SQLite")).toBeInTheDocument();
    expect(screen.getByText("Approved tables")).toBeInTheDocument();
    expect(screen.getByText("orders")).toBeInTheDocument();
    expect(screen.getByText(/No query was run against your data/i)).toBeInTheDocument();
    expect(screen.getByText(/Application information/i)).toBeInTheDocument();
    expect(screen.queryByText(/Read-only query/i)).not.toBeInTheDocument();
  });

  it("distinguishes a missing metric from a missing capability", () => {
    const { unmount } = renderQuery({
      state: "UNSUPPORTED",
      decision: "UNSUPPORTED",
      answer: "Profit needs cost of goods data, which is not connected.",
    });
    expect(screen.getByText(/not part of the approved semantic catalog/i)).toBeInTheDocument();
    unmount();

    renderQuery({
      state: "NOT_SUPPORTED",
      decision: "NOT_SUPPORTED",
      answer: "Forecasting is not currently supported by this workspace.",
    });
    expect(screen.getByText(/does not exist yet, not a missing metric/i)).toBeInTheDocument();
    // The badge already names the outcome, so the alert must not repeat the same words.
    expect(screen.getAllByText("Not supported")).toHaveLength(1);
  });

  it("keeps policy refusals visually distinct", () => {
    renderQuery({
      state: "DENIED",
      decision: "DENIED",
      answer: "Payroll data is outside your permitted data scope.",
    });

    expect(screen.getAllByText("Not permitted").length).toBeGreaterThan(0);
    expect(screen.queryByText(/approved semantic catalog/i)).not.toBeInTheDocument();
  });

  it("does not render anything while a clarification is pending", () => {
    const { container } = renderQuery({ state: "CLARIFICATION_REQUIRED", decision: "AMBIGUOUS" });
    expect(container).toBeEmptyDOMElement();
  });
});
