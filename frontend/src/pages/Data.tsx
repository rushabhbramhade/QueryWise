import { useCallback, useEffect, useMemo, useState } from "react";
import { api } from "../lib/api";
import { ActionPreviewCard } from "../components/ActionPreviewCard";
import { Modal } from "../components/Modal";
import { useToast } from "../components/Toast";
import { PlusIcon, RefreshIcon } from "../components/Icons";
import { formatDateTime, formatValue, titleCase } from "../lib/format";
import type { ActionInfo, DataTable, DataTableRows } from "../lib/types";

const PAGE = 25;

const ISO_TIMESTAMP = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}/;

function cellText(type: string | undefined, value: unknown): string {
  if (value === null || value === undefined) return "—";
  const kind = (type ?? "").toLowerCase();
  const looksTemporal = typeof value === "string" && ISO_TIMESTAMP.test(value);
  if (typeof value === "string" && (looksTemporal || kind.includes("date") || kind.includes("time"))) {
    return formatDateTime(value);
  }
  if (typeof value === "boolean") return value ? "yes" : "no";
  if (typeof value === "object") return JSON.stringify(value);
  return formatValue(value);
}

type Draft = { mode: "create" } | { mode: "update"; row: Record<string, unknown> };

export function DataPage() {
  const toast = useToast();
  const [tables, setTables] = useState<DataTable[]>([]);
  const [active, setActive] = useState<string | null>(null);
  const [page, setPage] = useState<DataTableRows | null>(null);
  const [offset, setOffset] = useState(0);
  const [loading, setLoading] = useState(true);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [values, setValues] = useState<Record<string, string>>({});
  const [action, setAction] = useState<ActionInfo | null>(null);
  const [busy, setBusy] = useState(false);

  function columnType(table: DataTable | null, name: string) {
  return table?.columns.find((column) => column.name === name)?.data_type;
}

const table = useMemo(() => tables.find((item) => item.name === active) ?? null, [tables, active]);
  const canWrite = Boolean(table?.writable_operations.includes("update"));

  const loadTables = useCallback(async () => {
    try {
      const list = await api.dataObjects();
      setTables(list);
      setActive((current) => current ?? list[0]?.name ?? null);
    } catch (err) {
      toast(err instanceof Error ? err.message : "Could not load the tables.", "error");
    } finally {
      setLoading(false);
    }
  }, [toast]);

  const loadRows = useCallback(async () => {
    if (!active) return;
    try {
      setPage(await api.dataRows(active, { limit: PAGE, offset }));
    } catch (err) {
      toast(err instanceof Error ? err.message : "Could not read those rows.", "error");
    }
  }, [active, offset, toast]);

  useEffect(() => {
    void loadTables();
  }, [loadTables]);

  useEffect(() => {
    void loadRows();
  }, [loadRows]);

  const openCreate = () => {
    setValues({});
    setAction(null);
    setDraft({ mode: "create" });
  };

  const openUpdate = (row: Record<string, unknown>) => {
    const initial: Record<string, string> = {};
    for (const column of table?.columns ?? []) {
      if (column.primary_key) continue;
      initial[column.name] = row[column.name] === null || row[column.name] === undefined ? "" : String(row[column.name]);
    }
    setValues(initial);
    setAction(null);
    setDraft({ mode: "update", row });
  };

  const propose = async (operation: "create" | "update") => {
    if (!table) return;
    const filled = Object.fromEntries(
      Object.entries(values).filter(([, value]) => value.trim() !== ""),
    );
    if (operation === "create" && Object.keys(filled).length === 0) {
      toast("Fill in at least one field before previewing the change.", "error");
      return;
    }
    setBusy(true);
    try {
      const key =
        operation === "update" && table.primary_key && draft && "row" in draft
          ? { [table.primary_key]: draft.row[table.primary_key] }
          : undefined;
      const preview = await api.previewAction({
        object: table.name,
        operation,
        key,
        values: filled,
      });
      setAction(preview);
    } catch (err) {
      toast(err instanceof Error ? err.message : "The change could not be previewed.", "error");
    } finally {
      setBusy(false);
    }
  };

  const closeDraft = () => {
    const applied = action?.status === "EXECUTED";
    setDraft(null);
    setAction(null);
    if (applied) void loadRows();
  };

  const proposeDelete = async (row: Record<string, unknown>) => {
    if (!table?.primary_key) return;
    try {
      setAction(
        await api.previewAction({
          object: table.name,
          operation: "delete",
          key: { [table.primary_key]: row[table.primary_key] },
        }),
      );
      setDraft({ mode: "update", row });
    } catch (err) {
      toast(err instanceof Error ? err.message : "The delete could not be previewed.", "error");
    }
  };

  return (
    <div className="stack" style={{ gap: 20 }}>
      <div className="page-head" style={{ marginBottom: 0 }}>
        <div>
          <div className="eyebrow">Data management</div>
          <h1>Browse data</h1>
          <p>
            Every approved table with the rows your role may read. Edits and deletes are previewed
            first and only applied when you confirm them.
          </p>
        </div>
        <div className="row" style={{ gap: 8 }}>
          <button className="btn btn-secondary" onClick={() => void loadRows()}>
            <RefreshIcon width={16} height={16} /> Refresh
          </button>
          {canWrite && (
            <button className="btn btn-primary" onClick={openCreate}>
              <PlusIcon width={16} height={16} /> New row
            </button>
          )}
        </div>
      </div>

      <div style={{ display: "grid", gridTemplateColumns: "minmax(0, 260px) minmax(0, 1fr)", gap: 16, alignItems: "start" }}>
        <div className="card stack" style={{ gap: 8 }}>
          <div className="card-title">Tables</div>
          {loading && <p className="muted small">Loading tables…</p>}
          {!loading && tables.length === 0 && (
            <p className="muted small">No approved tables yet. Connect a source first.</p>
          )}
          {tables.map((item) => (
            <button
              key={item.name}
              className={`object-item${item.name === active ? " object-item-active" : ""}`}
              aria-pressed={item.name === active}
              onClick={() => {
                setActive(item.name);
                setOffset(0);
              }}
            >
              <span className="object-item-name">{item.label}</span>
              <span className="tiny muted">
                {item.columns.length} columns · {item.row_estimate ?? "?"} rows
                {item.writable_operations.length > 0 ? " · writable" : ""}
              </span>
            </button>
          ))}
        </div>

        <div className="card stack" style={{ gap: 12 }}>
          {!table && <p className="muted small">Choose a table to see its rows.</p>}
          {table && page && (
            <>
              <div className="row-between">
                <div>
                  <div className="card-title">{table.label}</div>
                  <p className="tiny muted">
                    {table.primary_key ? `Key: ${table.primary_key}` : "No primary key, so rows cannot be changed."}
                  </p>
                </div>
                <span className="tiny muted">
                  rows {page.offset + 1}–{page.offset + page.rows.length}
                </span>
              </div>

              <div className="table-wrap">
                <table className="data">
                  <thead>
                    <tr>
                      {page.columns.map((name) => (
                        <th key={name}>{page.labels[name] ?? titleCase(name)}</th>
                      ))}
                      <th aria-label="Row actions" />
                    </tr>
                  </thead>
                  <tbody>
                    {page.rows.map((row, index) => (
                      <tr key={String(row[table.primary_key ?? ""] ?? index)}>
                        {page.columns.map((name) => (
                          <td key={name}>
                            {cellText(columnType(table, name), row[name])}
                          </td>
                        ))}
                        <td className="row" style={{ gap: 6, justifyContent: "flex-end" }}>
                          {table.writable_operations.includes("update") && (
                            <button className="btn btn-secondary btn-sm" onClick={() => openUpdate(row)}>
                              Edit
                            </button>
                          )}
                          {table.writable_operations.includes("delete") && (
                            <button className="btn btn-danger btn-sm" onClick={() => void proposeDelete(row)}>
                              Delete
                            </button>
                          )}
                        </td>
                      </tr>
                    ))}
                    {page.rows.length === 0 && (
                      <tr>
                        <td colSpan={page.columns.length + 1} className="muted small">
                          No rows on this page.
                        </td>
                      </tr>
                    )}
                  </tbody>
                </table>
              </div>

              <div className="row-between">
                <button
                  className="btn btn-secondary"
                  disabled={offset === 0}
                  onClick={() => setOffset(Math.max(0, offset - PAGE))}
                >
                  Previous
                </button>
                <button
                  className="btn btn-secondary"
                  disabled={!page.has_more}
                  onClick={() => setOffset(offset + PAGE)}
                >
                  Next
                </button>
              </div>
            </>
          )}
        </div>
      </div>

      <Modal
        open={Boolean(draft)}
        title={
          action?.operation === "delete"
            ? "Confirm delete"
            : draft?.mode === "create"
              ? "New record"
              : "Change a record"
        }
        description={table ? `${table.label} · preview, then confirm` : undefined}
        onClose={closeDraft}
        wide
      >
        {action ? (
          <ActionPreviewCard
            action={action}
            onChange={(next) => {
              setAction(next);
              if (next.status === "EXECUTED") void loadRows();
            }}
          />
        ) : (
          draft && (
            <div className="stack" style={{ gap: 12 }}>
              {(table?.columns ?? [])
                .filter((column) => !column.primary_key && column.name !== "created_at")
                .map((column) => (
                  <label key={column.name} className="field">
                    <span>
                      {column.label}
                      {column.nullable ? "" : " *"}
                    </span>
                    <input
                      value={values[column.name] ?? ""}
                      placeholder={column.data_type}
                      onChange={(event) =>
                        setValues((current) => ({ ...current, [column.name]: event.target.value }))
                      }
                    />
                  </label>
                ))}
              <div className="row" style={{ gap: 8 }}>
                <button
                  className="btn btn-primary"
                  disabled={busy}
                  onClick={() => void propose(draft.mode === "create" ? "create" : "update")}
                >
                  Preview change
                </button>
                <button className="btn btn-secondary" onClick={closeDraft}>
                  Cancel
                </button>
              </div>
            </div>
          )
        )}
      </Modal>
    </div>
  );
}
