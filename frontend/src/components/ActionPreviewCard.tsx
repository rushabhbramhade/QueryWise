import { useState } from "react";
import { api } from "../lib/api";
import { formatValue } from "../lib/format";
import type { ActionInfo } from "../lib/types";
import { useToast } from "./Toast";
import { CheckIcon, ShieldIcon } from "./Icons";

const OPERATION_LABEL: Record<string, string> = {
  create: "Create",
  update: "Update",
  delete: "Delete",
};

function valueText(value: unknown): string {
  if (value === null || value === undefined) return "—";
  if (typeof value === "number" || typeof value === "string") return formatValue(value);
  return JSON.stringify(value);
}

/**
 * A change request is shown as a preview and only applied when the person confirms it.
 * The confirmation token is fetched at the moment of confirmation, never stored in the page.
 */
export function ActionPreviewCard({
  action,
  onChange,
}: {
  action: ActionInfo;
  onChange: (action: ActionInfo) => void;
}) {
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const [typed, setTyped] = useState("");

  const setAction = onChange;
  const needsPhrase = action.requires_confirmation_text;
  const canConfirm = !needsPhrase || typed.trim().toUpperCase() === needsPhrase.toUpperCase();

  const confirm = async () => {
    setBusy(true);
    try {
      const { token } = await api.actionToken(action.id);
      const done = await api.confirmAction(action.id, token, needsPhrase ? typed : undefined);
      setAction(done);
      if (done.status === "EXECUTED") {
        toast(
          done.verified
            ? `${OPERATION_LABEL[done.operation]} applied and read back from the source.`
            : `${OPERATION_LABEL[done.operation]} applied. Verification was not possible.`,
          "success",
        );
      } else {
        toast(done.error_message ?? "The change could not be applied.", "error");
      }
    } catch (err) {
      toast(err instanceof Error ? err.message : "The change could not be applied.", "error");
    } finally {
      setBusy(false);
    }
  };

  const cancel = async () => {
    setBusy(true);
    try {
      setAction(await api.cancelAction(action.id));
      toast("Change discarded. Nothing was written.", "success");
    } catch (err) {
      toast(err instanceof Error ? err.message : "The change could not be discarded.", "error");
    } finally {
      setBusy(false);
    }
  };

  const undo = async () => {
    setBusy(true);
    try {
      setAction(await api.undoAction(action.id));
      toast("The deleted record was restored.", "success");
    } catch (err) {
      toast(err instanceof Error ? err.message : "The change could not be undone.", "error");
    } finally {
      setBusy(false);
    }
  };

  const pending = action.status === "PREVIEW";
  const executed = action.status === "EXECUTED";

  return (
    <div className="action-card">
      <div className="row-between" style={{ marginBottom: 8 }}>
        <div className="row" style={{ gap: 8 }}>
          <span className="badge badge-warning">
            {OPERATION_LABEL[action.operation] ?? action.operation}
          </span>
          <strong>{action.object_label}</strong>
          <span className="tiny muted">
            {Object.entries(action.key)
              .map(([field, value]) => `${field} ${valueText(value)}`)
              .join(" · ")}
          </span>
        </div>
        <span className={`badge ${executed ? "badge-live" : pending ? "badge-neutral" : "badge-warning"}`}>
          {pending ? "Preview only" : executed ? "Applied" : action.status.toLowerCase()}
        </span>
      </div>

      {action.changes.length > 0 && (
        <table className="data" style={{ marginBottom: 10 }}>
          <thead>
            <tr>
              <th>Field</th>
              <th>Before</th>
              <th>After</th>
            </tr>
          </thead>
          <tbody>
            {action.changes.map((change) => (
              <tr key={change.field}>
                <td>{change.field}</td>
                <td className="muted">{valueText(change.before)}</td>
                <td>
                  <strong>{valueText(change.after)}</strong>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}

      {action.warnings.length > 0 && (
        <ul className="small" style={{ margin: "0 0 10px", paddingLeft: 18 }}>
          {action.warnings.map((warning) => (
            <li key={warning}>{warning}</li>
          ))}
        </ul>
      )}

      {pending && (
        <div className="stack" style={{ gap: 8 }}>
          <p className="tiny muted" style={{ margin: 0 }}>
            <ShieldIcon width={12} height={12} /> Nothing has been written. Confirm to apply this
            change to {action.source_name}. It expires{" "}
            {new Date(action.expires_at).toLocaleTimeString()}.
          </p>
          {needsPhrase && (
            <label className="small">
              Type {needsPhrase} to confirm a delete
              <input
                className="input"
                value={typed}
                onChange={(event) => setTyped(event.target.value)}
                placeholder={needsPhrase}
                aria-label="Type the confirmation phrase"
              />
            </label>
          )}
          <div className="row" style={{ gap: 8 }}>
            <button
              className="btn btn-primary btn-sm"
              onClick={confirm}
              disabled={busy || !canConfirm}
            >
              <CheckIcon /> Confirm {OPERATION_LABEL[action.operation]?.toLowerCase()}
            </button>
            <button className="btn btn-ghost btn-sm" onClick={cancel} disabled={busy}>
              Discard
            </button>
          </div>
        </div>
      )}

      {executed && (
        <div className="row-between">
          <p className="tiny" style={{ margin: 0 }}>
            {action.affected_rows} record affected
            {action.verified ? " · read back and verified" : " · verification unavailable"}.
            Recorded in the audit trail.
          </p>
          {action.undo_available && (
            <button className="btn btn-ghost btn-sm" onClick={undo} disabled={busy}>
              Undo delete
            </button>
          )}
          {action.undone_at && <span className="badge badge-live">Restored</span>}
        </div>
      )}

      {!pending && !executed && action.error_message && (
        <p className="small" style={{ margin: 0, color: "#a23f3f" }}>
          {action.error_message}
        </p>
      )}
    </div>
  );
}
