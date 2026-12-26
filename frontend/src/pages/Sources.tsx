import { useCallback, useEffect, useState } from "react";
import { useAuth } from "../AuthContext";
import { api } from "../lib/api";
import type { DataObject, Job, Source } from "../lib/types";
import { formatDateTime, relativeTime, titleCase } from "../lib/format";
import { Badge, FreshnessBadge, StatusBadge } from "../components/Badge";
import { DatabaseIcon, PlusIcon, RefreshIcon, UploadIcon } from "../components/Icons";
import { Modal } from "../components/Modal";
import { useToast } from "../components/Toast";

const sleep = (ms: number) => new Promise((resolve) => window.setTimeout(resolve, ms));

export function SourcesPage() {
  const { can } = useAuth();
  const toast = useToast();
  const [sources, setSources] = useState<Source[]>([]);
  const [loading, setLoading] = useState(true);
  const [addOpen, setAddOpen] = useState(false);
  const [tab, setTab] = useState<"demo" | "postgres" | "file">("demo");
  const [busy, setBusy] = useState(false);
  const [form, setForm] = useState({
    name: "Commerce database",
    host: "",
    port: "5432",
    database: "",
    username: "",
    password: "",
    ssl_mode: "require",
  });
  const [scopeSource, setScopeSource] = useState<Source | null>(null);
  const [objects, setObjects] = useState<DataObject[]>([]);
  const [allowed, setAllowed] = useState<Set<string>>(new Set());
  const [excluded, setExcluded] = useState<Set<string>>(new Set());
  const [confirmDisconnect, setConfirmDisconnect] = useState<Source | null>(null);
  const [job, setJob] = useState<Job | null>(null);

  const refresh = useCallback(async () => {
    setLoading(true);
    try {
      setSources(await api.sources());
    } catch (err) {
      toast(err instanceof Error ? err.message : "Could not load sources.", "error");
    } finally {
      setLoading(false);
    }
  }, [toast]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const pollJob = async (jobId: string) => {
    for (let attempt = 0; attempt < 60; attempt += 1) {
      const current = await api.job(jobId);
      setJob(current);
      if (current.status === "succeeded" || current.status === "failed") return current;
      await sleep(600);
    }
    return null;
  };

  const createSource = async () => {
    setBusy(true);
    try {
      if (tab === "demo") {
        await api.createSource({ name: form.name || "Commerce database", connector_type: "demo_commerce" });
        toast("Demo source connected with approved metrics.", "success");
      } else if (tab === "postgres") {
        await api.createSource({
          name: form.name,
          connector_type: "postgres",
          host: form.host,
          port: Number(form.port) || 5432,
          database: form.database,
          username: form.username,
          password: form.password,
          ssl_mode: form.ssl_mode,
        });
        toast("Source connected. Approve object scope and metrics before querying.", "success");
      }
      setAddOpen(false);
      await refresh();
    } catch (err) {
      toast(err instanceof Error ? err.message : "The source could not be connected.", "error");
    } finally {
      setBusy(false);
    }
  };

  const uploadFile = async (file: File) => {
    setBusy(true);
    try {
      const created = await api.importFile(file);
      const finished = await pollJob(created.id);
      if (finished?.status === "succeeded") {
        toast("File imported. Generated metrics are drafts until an administrator approves them.", "success");
        setAddOpen(false);
        await refresh();
      } else {
        toast(finished?.error ?? "The import did not finish.", "error");
      }
    } catch (err) {
      toast(err instanceof Error ? err.message : "The file could not be imported.", "error");
    } finally {
      setBusy(false);
    }
  };

  const openScope = async (source: Source) => {
    setScopeSource(source);
    setObjects([]);
    try {
      const list = await api.sourceObjects(source.id);
      setObjects(list);
      setAllowed(new Set(list.filter((object) => object.is_allowed).map((object) => object.name)));
      const excludedColumns = new Set<string>();
      for (const object of list) {
        for (const column of object.columns) {
          if (column.is_excluded) excludedColumns.add(`${object.name}.${column.name}`);
        }
      }
      setExcluded(excludedColumns);
    } catch (err) {
      toast(err instanceof Error ? err.message : "Could not load objects.", "error");
    }
  };

  const saveScope = async () => {
    if (!scopeSource) return;
    setBusy(true);
    try {
      await api.updateScope(scopeSource.id, [...allowed], [...excluded]);
      toast("Scope updated. Only approved objects can be queried.", "success");
      setScopeSource(null);
      await refresh();
    } catch (err) {
      toast(err instanceof Error ? err.message : "Scope could not be saved.", "error");
    } finally {
      setBusy(false);
    }
  };

  const testSource = async (source: Source) => {
    try {
      const result = await api.testSource(source.id);
      toast(result.message, result.ok ? "success" : "error");
      await refresh();
    } catch (err) {
      toast(err instanceof Error ? err.message : "Connection test failed.", "error");
    }
  };

  const refreshSchema = async (source: Source) => {
    try {
      const created = await api.refreshSchema(source.id);
      const finished = await pollJob(created.id);
      if (finished?.status === "succeeded") {
        toast("Schema refreshed.", "success");
      } else {
        toast(finished?.error ?? "Schema refresh failed.", "error");
      }
      await refresh();
    } catch (err) {
      toast(err instanceof Error ? err.message : "Schema refresh failed.", "error");
    }
  };

  const disconnect = async () => {
    if (!confirmDisconnect) return;
    setBusy(true);
    try {
      await api.disconnectSource(confirmDisconnect.id);
      toast("Source disconnected and credentials removed.", "success");
      setConfirmDisconnect(null);
      await refresh();
    } catch (err) {
      toast(err instanceof Error ? err.message : "Disconnect failed.", "error");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="stack" style={{ gap: 20 }}>
      <div className="page-head" style={{ marginBottom: 0 }}>
        <div>
          <div className="eyebrow">Connections</div>
          <h1>Your data sources</h1>
          <p>
            Connections are created server-side. Credentials never reach the browser, and only
            approved objects are queryable.
          </p>
        </div>
        {can("manage_sources") && (
          <button className="btn btn-primary" onClick={() => setAddOpen(true)}>
            <PlusIcon /> Add source
          </button>
        )}
      </div>

      {job && job.status === "running" && (
        <div className="alert alert-info" role="status">
          {titleCase(job.kind)} in progress — {job.progress}% complete.
        </div>
      )}

      {loading ? (
        <div className="source-grid">
          {[0, 1].map((key) => (
            <div className="card source-card" key={key}>
              <div className="skeleton" style={{ height: 38, width: "60%" }} />
              <div className="skeleton" style={{ height: 14, width: "90%" }} />
              <div className="skeleton" style={{ height: 14, width: "70%" }} />
            </div>
          ))}
        </div>
      ) : sources.length === 0 ? (
        <div className="card card-pad empty">
          <DatabaseIcon width={22} height={22} />
          <p style={{ marginTop: 8 }}>No data sources yet.</p>
          {can("manage_sources") && (
            <button className="btn btn-primary btn-sm" onClick={() => setAddOpen(true)}>
              Connect your first source
            </button>
          )}
        </div>
      ) : (
        <div className="source-grid">
          {sources.map((source) => (
            <article className="card source-card" key={source.id}>
              <div className="source-title">
                <span className="source-icon">
                  <DatabaseIcon width={18} height={18} />
                </span>
                <div className="grow">
                  <div style={{ fontWeight: 650 }}>{source.name}</div>
                  <div className="tiny muted">
                    {source.connector_type === "postgres"
                      ? "PostgreSQL"
                      : source.connection_mode === "file_import"
                        ? "Uploaded file"
                        : "Demo commerce dataset"}{" "}
                    · {source.dialect}
                  </div>
                </div>
                <StatusBadge status={source.status} />
              </div>

              <div className="row" style={{ gap: 6 }}>
                <FreshnessBadge mode={source.freshness_mode} />
                <Badge tone="neutral">
                  {source.allowed_object_count}/{source.object_count} objects approved
                </Badge>
              </div>

              <dl className="source-meta">
                <div>
                  <dt>Last tested</dt>
                  <dd>{relativeTime(source.last_tested_at)}</dd>
                </div>
                <div>
                  <dt>Schema version</dt>
                  <dd>v{source.schema_version}</dd>
                </div>
                <div>
                  <dt>Freshness as of</dt>
                  <dd>{formatDateTime(source.freshness_watermark)}</dd>
                </div>
                <div>
                  <dt>Connection mode</dt>
                  <dd>{titleCase(source.connection_mode)}</dd>
                </div>
              </dl>

              {source.allowed_object_count === 0 && (
                <div className="alert alert-warning" style={{ padding: "9px 11px", fontSize: 12 }}>
                  No objects are approved yet, so this source cannot be queried. Choose a scope and
                  approve metrics.
                </div>
              )}

              {can("manage_sources") && (
                <div className="row" style={{ gap: 6 }}>
                  <button className="btn btn-secondary btn-sm" onClick={() => testSource(source)}>
                    Test
                  </button>
                  <button className="btn btn-secondary btn-sm" onClick={() => openScope(source)}>
                    Scope
                  </button>
                  <button
                    className="btn btn-secondary btn-sm"
                    onClick={() => refreshSchema(source)}
                    disabled={source.status === "disconnected"}
                  >
                    <RefreshIcon width={14} height={14} /> Schema
                  </button>
                  <button
                    className="btn btn-danger btn-sm"
                    onClick={() => setConfirmDisconnect(source)}
                    disabled={source.status === "disconnected"}
                  >
                    Disconnect
                  </button>
                </div>
              )}
            </article>
          ))}
        </div>
      )}

      <Modal
        open={addOpen}
        title="Add a data source"
        description="Connections are tested and stored server-side. Secrets are encrypted and never returned."
        onClose={() => setAddOpen(false)}
        footer={
          tab === "file" ? (
            <button className="btn btn-secondary" onClick={() => setAddOpen(false)}>
              Cancel
            </button>
          ) : (
            <>
              <button className="btn btn-secondary" onClick={() => setAddOpen(false)}>
                Cancel
              </button>
              <button className="btn btn-primary" onClick={createSource} disabled={busy}>
                {busy ? "Connecting…" : "Connect source"}
              </button>
            </>
          )
        }
      >
        <div className="tabs" role="tablist">
          {(
            [
              ["demo", "Demo dataset"],
              ["postgres", "PostgreSQL"],
              ["file", "CSV / XLSX"],
            ] as const
          ).map(([key, label]) => (
            <button
              key={key}
              role="tab"
              aria-selected={tab === key}
              className={`tab ${tab === key ? "active" : ""}`}
              onClick={() => setTab(key)}
            >
              {label}
            </button>
          ))}
        </div>

        {tab === "demo" && (
          <div className="stack" style={{ gap: 12 }}>
            <div className="alert alert-info">
              Adds the synthetic commerce dataset with approved metrics. Useful for evaluation, not
              production data.
            </div>
            <div className="field">
              <label htmlFor="source-name">Display name</label>
              <input
                id="source-name"
                className="input"
                value={form.name}
                onChange={(event) => setForm({ ...form, name: event.target.value })}
              />
            </div>
          </div>
        )}

        {tab === "postgres" && (
          <div className="stack" style={{ gap: 12 }}>
            <div className="alert alert-warning">
              Use a read-only database role. Private network hosts require an approved private
              connection.
            </div>
            <div className="field">
              <label htmlFor="pg-name">Display name</label>
              <input
                id="pg-name"
                className="input"
                value={form.name}
                onChange={(event) => setForm({ ...form, name: event.target.value })}
              />
            </div>
            <div className="row" style={{ gap: 10, alignItems: "flex-start" }}>
              <div className="field grow">
                <label htmlFor="pg-host">Host</label>
                <input
                  id="pg-host"
                  className="input"
                  value={form.host}
                  placeholder="db.example.com"
                  onChange={(event) => setForm({ ...form, host: event.target.value })}
                />
              </div>
              <div className="field" style={{ width: 110 }}>
                <label htmlFor="pg-port">Port</label>
                <input
                  id="pg-port"
                  className="input"
                  value={form.port}
                  onChange={(event) => setForm({ ...form, port: event.target.value })}
                />
              </div>
            </div>
            <div className="field">
              <label htmlFor="pg-db">Database</label>
              <input
                id="pg-db"
                className="input"
                value={form.database}
                onChange={(event) => setForm({ ...form, database: event.target.value })}
              />
            </div>
            <div className="row" style={{ gap: 10, alignItems: "flex-start" }}>
              <div className="field grow">
                <label htmlFor="pg-user">Username</label>
                <input
                  id="pg-user"
                  className="input"
                  autoComplete="off"
                  value={form.username}
                  onChange={(event) => setForm({ ...form, username: event.target.value })}
                />
              </div>
              <div className="field grow">
                <label htmlFor="pg-pass">Password</label>
                <input
                  id="pg-pass"
                  className="input"
                  type="password"
                  autoComplete="new-password"
                  value={form.password}
                  onChange={(event) => setForm({ ...form, password: event.target.value })}
                />
              </div>
            </div>
            <div className="field">
              <label htmlFor="pg-ssl">TLS mode</label>
              <select
                id="pg-ssl"
                className="select"
                value={form.ssl_mode}
                onChange={(event) => setForm({ ...form, ssl_mode: event.target.value })}
              >
                <option value="require">Require TLS</option>
                <option value="verify-full">Verify full certificate</option>
                <option value="prefer">Prefer TLS</option>
              </select>
              <span className="helper">Saved secrets are never displayed again after saving.</span>
            </div>
          </div>
        )}

        {tab === "file" && (
          <div className="stack" style={{ gap: 12 }}>
            <div className="alert alert-info">
              Imports land in an isolated snapshot. Metrics are generated as drafts and must be
              approved before they can answer questions.
            </div>
            <label className="empty" style={{ cursor: "pointer" }}>
              <UploadIcon width={22} height={22} />
              <p style={{ marginTop: 8 }}>
                {busy ? "Importing…" : "Choose a CSV or XLSX file (max 10 MB)"}
              </p>
              <input
                type="file"
                accept=".csv,.xlsx"
                style={{ display: "none" }}
                disabled={busy}
                onChange={(event) => {
                  const file = event.target.files?.[0];
                  if (file) void uploadFile(file);
                }}
              />
            </label>
          </div>
        )}
      </Modal>

      <Modal
        open={Boolean(scopeSource)}
        title={`Scope for ${scopeSource?.name ?? "source"}`}
        description="Only approved objects can be referenced by a query. Excluded columns cannot be selected."
        onClose={() => setScopeSource(null)}
        wide
        footer={
          <>
            <button className="btn btn-secondary" onClick={() => setScopeSource(null)}>
              Cancel
            </button>
            <button className="btn btn-primary" onClick={saveScope} disabled={busy}>
              {busy ? "Saving…" : "Save scope"}
            </button>
          </>
        }
      >
        {objects.length === 0 ? (
          <div className="skeleton" style={{ height: 120 }} />
        ) : (
          <div className="scope-list">
            {objects.map((object) => (
              <div className="scope-item" key={object.id}>
                <label className="scope-item-head">
                  <input
                    type="checkbox"
                    checked={allowed.has(object.name)}
                    onChange={(event) => {
                      const next = new Set(allowed);
                      if (event.target.checked) next.add(object.name);
                      else next.delete(object.name);
                      setAllowed(next);
                    }}
                  />
                  {object.name}
                  <span className="tiny muted">
                    {object.kind} · {object.row_estimate?.toLocaleString() ?? "?"} rows
                  </span>
                </label>
                <div className="scope-columns">
                  {object.columns.map((column) => {
                    const key = `${object.name}.${column.name}`;
                    const isExcluded = excluded.has(key);
                    const className = `column-pill ${isExcluded ? "excluded" : ""} ${
                      column.sensitivity !== "none" ? "sensitive" : ""
                    }`;
                    return (
                      <button
                        key={column.id}
                        className={className}
                        title={
                          isExcluded
                            ? "Excluded from queries — click to allow"
                            : "Allowed — click to exclude"
                        }
                        onClick={() => {
                          const next = new Set(excluded);
                          if (next.has(key)) next.delete(key);
                          else next.add(key);
                          setExcluded(next);
                        }}
                      >
                        {column.name}
                        {column.is_primary_key ? " ·PK" : ""}
                        {column.sensitivity !== "none" ? ` ·${column.sensitivity}` : ""}
                      </button>
                    );
                  })}
                </div>
              </div>
            ))}
          </div>
        )}
      </Modal>

      <Modal
        open={Boolean(confirmDisconnect)}
        title="Disconnect this source?"
        description="Queries stop immediately, credentials are removed and metrics are retired."
        onClose={() => setConfirmDisconnect(null)}
        footer={
          <>
            <button className="btn btn-secondary" onClick={() => setConfirmDisconnect(null)}>
              Keep source
            </button>
            <button className="btn btn-danger" onClick={disconnect} disabled={busy}>
              {busy ? "Disconnecting…" : "Disconnect source"}
            </button>
          </>
        }
      >
        <p className="small">
          Existing answers stay in history with their provenance. This action is recorded in the
          audit log.
        </p>
      </Modal>
    </div>
  );
}
