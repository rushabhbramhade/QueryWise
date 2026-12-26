import { useState } from "react";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ActionPreviewCard } from "./ActionPreviewCard";
import { ToastProvider } from "./Toast";
import type { ActionInfo } from "../lib/types";

const preview: ActionInfo = {
  id: "a1",
  source_id: "s1",
  source_name: "Commerce database",
  object_name: "customers",
  object_label: "customers",
  operation: "update",
  status: "PREVIEW",
  key: { id: 42 },
  changes: [{ field: "country", before: "Spain", after: "Germany" }],
  affected_rows: 0,
  verified: null,
  warnings: [],
  error_code: null,
  error_message: null,
  requires_confirmation_text: null,
  confirmation_token: null,
  expires_at: new Date(Date.now() + 10 * 60_000).toISOString(),
  executed_at: null,
  undone_at: null,
  undo_available: false,
  correlation_id: "c1",
  created_at: new Date().toISOString(),
};

function Harness({ initial }: { initial: ActionInfo }) {
  const [action, setAction] = useState(initial);
  return <ActionPreviewCard action={action} onChange={setAction} />;
}

function jsonResponse(body: unknown, status = 200) {
  return Promise.resolve(
    new Response(JSON.stringify(body), {
      status,
      headers: { "Content-Type": "application/json" },
    }),
  );
}

function renderCard(initial: ActionInfo = preview) {
  return render(
    <ToastProvider>
      <Harness initial={initial} />
    </ToastProvider>,
  );
}

describe("ActionPreviewCard", () => {
  const fetchMock = vi.fn();

  beforeEach(() => {
    vi.stubGlobal("fetch", fetchMock);
    fetchMock.mockReset();
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("shows the change as a preview and states that nothing is written", () => {
    renderCard();

    expect(screen.getByText("Preview only")).toBeInTheDocument();
    expect(screen.getByText("Spain")).toBeInTheDocument();
    expect(screen.getByText("Germany")).toBeInTheDocument();
    expect(screen.getByText(/Nothing has been written/i)).toBeInTheDocument();
  });

  it("fetches a token at confirmation time and shows the applied result", async () => {
    fetchMock
      .mockImplementationOnce(() => jsonResponse({ token: "tok-1", expires_at: preview.expires_at }))
      .mockImplementationOnce(() =>
        jsonResponse({
          ...preview,
          status: "EXECUTED",
          affected_rows: 1,
          verified: true,
          executed_at: new Date().toISOString(),
        }),
      );

    renderCard();
    await userEvent.click(screen.getByRole("button", { name: /confirm update/i }));

    await waitFor(() => expect(screen.getByText("Applied")).toBeInTheDocument());
    expect(fetchMock).toHaveBeenCalledTimes(2);
    const confirmCall = fetchMock.mock.calls[1];
    expect(String(confirmCall[0])).toContain("/actions/a1/confirm");
    expect(JSON.parse(String((confirmCall[1] as RequestInit).body))).toMatchObject({ token: "tok-1" });
    expect(screen.getByText(/read back and verified/i)).toBeInTheDocument();
  });

  it("requires the typed phrase before a delete can be confirmed", async () => {
    const deleteAction: ActionInfo = {
      ...preview,
      operation: "delete",
      changes: [],
      requires_confirmation_text: "DELETE",
    };
    renderCard(deleteAction);

    const confirm = screen.getByRole("button", { name: /confirm delete/i });
    expect(confirm).toBeDisabled();

    await userEvent.type(screen.getByLabelText(/type the confirmation phrase/i), "DELETE");
    expect(confirm).toBeEnabled();
  });

  it("offers undo for a confirmed delete and reports the restore", async () => {
    const deleted: ActionInfo = {
      ...preview,
      operation: "delete",
      changes: [],
      status: "EXECUTED",
      affected_rows: 1,
      verified: true,
      undo_available: true,
      executed_at: new Date().toISOString(),
    };
    fetchMock.mockImplementationOnce(() =>
      jsonResponse({ ...deleted, undo_available: false, undone_at: new Date().toISOString() }),
    );

    renderCard(deleted);
    await userEvent.click(screen.getByRole("button", { name: /undo delete/i }));

    await waitFor(() => expect(screen.getByText("Restored")).toBeInTheDocument());
    expect(String(fetchMock.mock.calls[0][0])).toContain("/actions/a1/undo");
    expect(screen.queryByRole("button", { name: /undo delete/i })).not.toBeInTheDocument();
  });

  it("shows why a change failed instead of a bare error", () => {
    const failed: ActionInfo = {
      ...preview,
      status: "FAILED",
      error_code: "CONCURRENT_MODIFICATION",
      error_message: "This record changed after the preview was created. Preview the change again.",
    };
    renderCard(failed);

    expect(screen.getByText(/changed after the preview was created/i)).toBeInTheDocument();
  });

  it("discards a preview without writing anything", async () => {
    fetchMock.mockImplementationOnce(() => jsonResponse({ ...preview, status: "CANCELLED" }));

    renderCard();
    await userEvent.click(screen.getByRole("button", { name: /discard/i }));

    await waitFor(() => expect(screen.queryByRole("button", { name: /discard/i })).not.toBeInTheDocument());
    expect(String(fetchMock.mock.calls[0][0])).toContain("/actions/a1/cancel");
  });
});
