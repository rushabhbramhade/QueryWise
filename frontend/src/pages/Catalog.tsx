import { useCallback, useEffect, useState } from "react";
import { useAuth } from "../AuthContext";
import { api } from "../lib/api";
import type { Catalog, Source } from "../lib/types";
import { titleCase } from "../lib/format";
import { Badge } from "../components/Badge";
import { BookIcon, PlusIcon } from "../components/Icons";
import { Modal } from "../components/Modal";
import { useToast } from "../components/Toast";

export function CatalogPage() {
  const { can } = useAuth();
  const toast = useToast();
  const [catalog, setCatalog] = useState<Catalog | null>(null);
  const [sources, setSources] = useState<Source[]>([]);
  const [tab, setTab] = useState<"metrics" | "glossary" | "relationships">("metrics");
  const [loading, setLoading] = useState(true);
  const [createOpen, setCreateOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [form, setForm] = useState({
    source_id: "",
    key: "",
    business_name: "",
    description: "",
    synonyms: "",
    from_sql: "",
    expression: "",
    time_column: "",
    unit: "number",
    owner: "",
    dimensions: "{}",
    default_filters: "[]",
  });

  const refresh = useCallback(async () => {
    setLoading(true);
    try {
      const [catalogData, sourceList] = await Promise.all([api.catalog(), api.sources()]);
      setCatalog(catalogData);
      setSources(sourceList);
      setForm((current) => ({
        ...current,
        source_id: current.source_id || sourceList[0]?.id || "",
      }));
    } catch (err) {
      toast(err instanceof Error ? err.message : "Could not load the catalog.", "error");
    } finally {
      setLoading(false);
    }
  }, [toast]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const setMetricStatus = async (id: string, status: string) => {
    try {
      await api.setMetricStatus(id, status);
      toast(`Metric ${status}.`, "success");
      await refresh();
    } catch (err) {
      toast(err instanceof Error ? err.message : "Status change failed.", "error");
    }
  };

  const setTermStatus = async (id: string, status: string) => {
    try {
      await api.setGlossaryStatus(id, status);
      toast(`Term ${status}.`, "success");
      await refresh();
    } catch (err) {
      toast(err instanceof Error ? err.message : "Status change failed.", "error");
    }
  };

  const setRelationshipStatus = async (id: string, status: string) => {
    try {
      await api.setRelationshipStatus(id, status);
      toast(`Relationship ${status}.`, "success");
      await refresh();
    } catch (err) {
      toast(err instanceof Error ? err.message : "Status change failed.", "error");
    }
  };

  const createMetric = async () => {
    setBusy(true);
    try {
      let dimensions: unknown;
      let defaultFilters: unknown;
      try {
        dimensions = JSON.parse(form.dimensions || "{}");
        defaultFilters = JSON.parse(form.default_filters || "[]");
      } catch {
        toast("Dimensions and default filters must be valid JSON.", "error");
        setBusy(false);
        return;
      }
      await api.createMetric({
        source_id: form.source_id,
        key: form.key,
        business_name: form.business_name,
        description: form.description,
        synonyms: form.synonyms
          .split(",")
          .map((value) => value.trim())
          .filter(Boolean),
        from_sql: form.from_sql,
        expression: form.expression,
        time_column: form.time_column || null,
        unit: form.unit,
        owner: form.owner,
        dimensions,
        default_filters: defaultFilters,
      });
      toast("Metric created as a draft. Approve it before use.", "success");
      setCreateOpen(false);
      await refresh();
    } catch (err) {
      toast(err instanceof Error ? err.message : "Metric could not be created.", "error");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="stack" style={{ gap: 20 }}>
      <div className="page-head" style={{ marginBottom: 0 }}>
        <div>
          <div className="eyebrow">Governed meaning</div>
          <h1>Semantic catalog</h1>
          <p>
            Observed metadata stays separate from approved business definitions. Only approved
            metrics can answer questions.
          </p>
        </div>
        {can("manage_catalog") && (
          <button className="btn btn-primary" onClick={() => setCreateOpen(true)}>
            <PlusIcon /> New metric
          </button>
        )}
      </div>

      <div className="tabs" role="tablist">
        {(
          [
            ["metrics", `Metrics (${catalog?.metrics.length ?? 0})`],
            ["glossary", `Glossary (${catalog?.glossary.length ?? 0})`],
            ["relationships", `Relationships (${catalog?.relationships.length ?? 0})`],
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

      {loading && <div className="skeleton" style={{ height: 220 }} />}

      {!loading && tab === "metrics" && (
        <div className="card card-pad">
          <div className="card-head">
            <div>
              <div className="card-title">Metric definitions</div>
              <div className="card-sub">
                Approving a definition increments its version; every answer records the version used.
              </div>
            </div>
          </div>
          <div className="table-wrap">
            <table className="data">
              <thead>
                <tr>
                  <th>Business name</th>
                  <th>Key</th>
                  <th>Unit</th>
                  <th>Dimensions</th>
                  <th>Owner</th>
                  <th>Version</th>
                  <th>Status</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {catalog?.metrics.map((metric) => (
                  <tr key={metric.id}>
                    <td>
                      <div style={{ fontWeight: 600 }}>{metric.business_name}</div>
                      <div className="tiny muted" style={{ maxWidth: 320 }}>
                        {metric.description}
                      </div>
                    </td>
                    <td className="mono">{metric.key}</td>
                    <td className="muted">{metric.unit}</td>
                    <td className="muted small">
                      {Object.keys(metric.dimensions).join(", ") || "—"}
                    </td>
                    <td className="muted small">{metric.owner}</td>
                    <td>v{metric.version}</td>
                    <td>
                      <Badge tone={metric.status}>{metric.status}</Badge>
                    </td>
                    <td>
                      {can("manage_catalog") && (
                        <div className="row" style={{ gap: 4 }}>
                          {metric.status !== "approved" && (
                            <button
                              className="btn btn-secondary btn-sm"
                              onClick={() => setMetricStatus(metric.id, "approved")}
                            >
                              Approve
                            </button>
                          )}
                          {metric.status === "approved" && (
                            <button
                              className="btn btn-ghost btn-sm"
                              onClick={() => setMetricStatus(metric.id, "retired")}
                            >
                              Retire
                            </button>
                          )}
                        </div>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {!loading && tab === "glossary" && (
        <div className="card card-pad">
          <div className="card-head">
            <div>
              <div className="card-title">Business glossary</div>
              <div className="card-sub">
                Terms link plain-language words to approved metrics so questions resolve predictably.
              </div>
            </div>
          </div>
          <div className="table-wrap">
            <table className="data">
              <thead>
                <tr>
                  <th>Term</th>
                  <th>Synonyms</th>
                  <th>Description</th>
                  <th>Metric</th>
                  <th>Owner</th>
                  <th>Status</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {catalog?.glossary.map((term) => (
                  <tr key={term.id}>
                    <td style={{ fontWeight: 600 }}>{term.term}</td>
                    <td className="muted small">{term.synonyms.join(", ") || "—"}</td>
                    <td className="small" style={{ maxWidth: 320 }}>
                      {term.description}
                    </td>
                    <td className="mono small">{term.metric_key ?? "—"}</td>
                    <td className="muted small">{term.owner}</td>
                    <td>
                      <Badge tone={term.status}>{term.status}</Badge>
                    </td>
                    <td>
                      {can("manage_catalog") && term.status !== "approved" && (
                        <button
                          className="btn btn-secondary btn-sm"
                          onClick={() => setTermStatus(term.id, "approved")}
                        >
                          Approve
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {!loading && tab === "relationships" && (
        <div className="card card-pad">
          <div className="card-head">
            <div>
              <div className="card-title">Relationships</div>
              <div className="card-sub">
                Inferred relationships stay unapproved until an owner reviews them.
              </div>
            </div>
          </div>
          <div className="table-wrap">
            <table className="data">
              <thead>
                <tr>
                  <th>From</th>
                  <th>To</th>
                  <th>Cardinality</th>
                  <th>Origin</th>
                  <th>Confidence</th>
                  <th>Status</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {catalog?.relationships.map((relationship) => (
                  <tr key={relationship.id}>
                    <td className="mono small">
                      {relationship.left_object}.{relationship.left_column}
                    </td>
                    <td className="mono small">
                      {relationship.right_object}.{relationship.right_column}
                    </td>
                    <td className="muted small">{titleCase(relationship.cardinality)}</td>
                    <td>
                      <Badge tone={relationship.origin === "declared" ? "approved" : "pending"}>
                        {relationship.origin}
                      </Badge>
                    </td>
                    <td className="muted small">
                      {relationship.confidence ? relationship.confidence.toFixed(2) : "—"}
                    </td>
                    <td>
                      <Badge tone={relationship.approval_status}>
                        {relationship.approval_status}
                      </Badge>
                    </td>
                    <td>
                      {can("manage_catalog") && relationship.approval_status !== "approved" && (
                        <button
                          className="btn btn-secondary btn-sm"
                          onClick={() => setRelationshipStatus(relationship.id, "approved")}
                        >
                          Approve
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      <Modal
        open={createOpen}
        title="New metric definition"
        description="Definitions are validated against the approved object scope before they can be saved."
        onClose={() => setCreateOpen(false)}
        wide
        footer={
          <>
            <button className="btn btn-secondary" onClick={() => setCreateOpen(false)}>
              Cancel
            </button>
            <button className="btn btn-primary" onClick={createMetric} disabled={busy}>
              {busy ? "Saving…" : "Create draft metric"}
            </button>
          </>
        }
      >
        <div className="row" style={{ gap: 12, alignItems: "flex-start" }}>
          <div className="field grow">
            <label htmlFor="metric-source">Source</label>
            <select
              id="metric-source"
              className="select"
              value={form.source_id}
              onChange={(event) => setForm({ ...form, source_id: event.target.value })}
            >
              {sources.map((source) => (
                <option key={source.id} value={source.id}>
                  {source.name}
                </option>
              ))}
            </select>
          </div>
          <div className="field grow">
            <label htmlFor="metric-key">Key</label>
            <input
              id="metric-key"
              className="input"
              placeholder="net_revenue"
              value={form.key}
              onChange={(event) => setForm({ ...form, key: event.target.value })}
            />
          </div>
        </div>
        <div className="field">
          <label htmlFor="metric-name">Business name</label>
          <input
            id="metric-name"
            className="input"
            value={form.business_name}
            onChange={(event) => setForm({ ...form, business_name: event.target.value })}
          />
        </div>
        <div className="field">
          <label htmlFor="metric-desc">Description</label>
          <textarea
            id="metric-desc"
            className="textarea"
            value={form.description}
            onChange={(event) => setForm({ ...form, description: event.target.value })}
          />
        </div>
        <div className="field">
          <label htmlFor="metric-synonyms">Synonyms (comma separated)</label>
          <input
            id="metric-synonyms"
            className="input"
            value={form.synonyms}
            onChange={(event) => setForm({ ...form, synonyms: event.target.value })}
          />
        </div>
        <div className="field">
          <label htmlFor="metric-from">From clause</label>
          <input
            id="metric-from"
            className="input mono"
            placeholder="order_revenue s JOIN customers c ON c.id = s.customer_id"
            value={form.from_sql}
            onChange={(event) => setForm({ ...form, from_sql: event.target.value })}
          />
        </div>
        <div className="field">
          <label htmlFor="metric-expr">Metric expression</label>
          <input
            id="metric-expr"
            className="input mono"
            placeholder="SUM(s.gross_amount - s.refund_amount)"
            value={form.expression}
            onChange={(event) => setForm({ ...form, expression: event.target.value })}
          />
        </div>
        <div className="row" style={{ gap: 12, alignItems: "flex-start" }}>
          <div className="field grow">
            <label htmlFor="metric-time">Time column</label>
            <input
              id="metric-time"
              className="input mono"
              placeholder="s.ordered_at"
              value={form.time_column}
              onChange={(event) => setForm({ ...form, time_column: event.target.value })}
            />
          </div>
          <div className="field grow">
            <label htmlFor="metric-unit">Unit</label>
            <select
              id="metric-unit"
              className="select"
              value={form.unit}
              onChange={(event) => setForm({ ...form, unit: event.target.value })}
            >
              <option value="number">Number</option>
              <option value="currency">Currency</option>
              <option value="text">Text</option>
            </select>
          </div>
          <div className="field grow">
            <label htmlFor="metric-owner">Owner</label>
            <input
              id="metric-owner"
              className="input"
              value={form.owner}
              onChange={(event) => setForm({ ...form, owner: event.target.value })}
            />
          </div>
        </div>
        <div className="field">
          <label htmlFor="metric-dims">Dimensions (JSON)</label>
          <textarea
            id="metric-dims"
            className="textarea mono"
            value={form.dimensions}
            onChange={(event) => setForm({ ...form, dimensions: event.target.value })}
          />
          <span className="helper">
            Example: {'{"country": {"label": "Country", "sql": "c.country", "type": "text"}}'}
          </span>
        </div>
        <div className="field">
          <label htmlFor="metric-filters">Default filters (JSON array of SQL)</label>
          <textarea
            id="metric-filters"
            className="textarea mono"
            value={form.default_filters}
            onChange={(event) => setForm({ ...form, default_filters: event.target.value })}
          />
        </div>
        <div className="alert alert-info">
          <BookIcon width={16} height={16} />
          <span>
            The definition is checked against the allowlisted tables, columns and functions. It is
            saved as a draft and needs approval before use.
          </span>
        </div>
      </Modal>
    </div>
  );
}
