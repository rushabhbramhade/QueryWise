import { describe, expect, it } from "vitest";
import { STATE_LABELS, TERMINAL_STATES, decisionLabel } from "./format";

describe("decision and state labels", () => {
  it("keeps unsupported and not-supported readable and distinct", () => {
    expect(decisionLabel("UNSUPPORTED")).toBe("Unsupported");
    expect(decisionLabel("NOT_SUPPORTED")).toBe("Not supported");
    expect(STATE_LABELS.UNSUPPORTED).toBe("Unsupported");
    expect(STATE_LABELS.NOT_SUPPORTED).toBe("Not supported");
  });

  it("treats a missing capability as a finished question", () => {
    expect(TERMINAL_STATES.has("NOT_SUPPORTED")).toBe(true);
    expect(TERMINAL_STATES.has("UNSUPPORTED")).toBe(true);
  });

  it("labels denials and in-flight states", () => {
    expect(decisionLabel("DENIED")).toBe("Not permitted");
    expect(decisionLabel(null)).toBe("In progress");
    expect(STATE_LABELS.RUNNING).toBe("Querying the source");
  });
});
