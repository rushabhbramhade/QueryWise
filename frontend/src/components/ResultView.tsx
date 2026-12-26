import { useEffect, useMemo, useState } from "react";
import type { QueryOut, ResultColumn } from "../lib/types";
import {
  decisionLabel,
  downloadCsv,
  formatDateTime,
  formatValue,
  titleCase,
  STATE_LABELS,
} from "../lib/format";
import { ActionPreviewCard } from "./ActionPreviewCard";
import { DecisionBadge } from "./Badge";
import {
  CheckIcon,
  DownloadIcon,
  ShieldIcon,
  SparkIcon,
  ThumbDownIcon,
  ThumbUpIcon,
  XIcon,
} from "./Icons";

function isNumericColumn(rows: Record<string, unknown>[], name: string) {
  const values = rows.map((row) => row[name]).filter((value) => value !== null && value !== undefined);
  return values.length > 0 && values.every((value) => typeof value === "number");
}

function labelFor(columns: ResultColumn[], name: string) {
  return columns.find((column) => column.name === name)?.label ?? titleCase(name);
}

function TrendChart({ query }: { query: QueryOut }) {
  const result = query.result;
  if (!result || result.rows.length < 2 || result.columns.length < 2) return null;
  const metricColumn = result.columns[result.columns.length - 1];
  const dimension = result.columns[0];
  const numeric = result.rows
    .map((row) => ({ label: String(row[dimension.name] ?? "—"), value: Number(row[metricColumn.name]) }))
    .filter((item) => Number.isFinite(item.value));
  if (numeric.length < 2) return null;
  const max = Math.max(...numeric.map((item) => Math.abs(item.value))) || 1;
  const shown = numeric.slice(0, 12);
  const unit = query.provenance?.metric_unit ?? "number";

  return (
    <figure className="chart" style={{ margin: 0 }}>
      <figcaption className="row-between" style={{ marginBottom: 10 }}>
        <span className="card-title" style={{ fontSize: 13 }}>
          {labelFor(result.columns, metricColumn.name)} by {labelFor(result.columns, dimension.name)}
        </span>
        <span className="tiny muted">{result.rows.length} groups</span>
      </figcaption>
      <div className="bars" role="img" aria-label={`Bar chart of ${metricColumn.label} by ${dimension.label}`}>
        {shown.map((item) => (
          <div className="bar-row" key={item.label}>
            <span className="bar-label" title={item.label}>
              {item.label}
            </span>
            <span className="bar-track" aria-hidden>
              <span
                className="bar-fill"
                style={{ width: `${Math.max(3, (Math.abs(item.value) / max) * 100)}%` }}
              />
            </span>
            <span className="bar-value">{formatValue(item.value, unit)}</span>
          </div>
        ))}
      </div>
      {numeric.length > shown.length && (
        <p className="tiny muted" style={{ marginTop: 8 }}>
          Showing the first {shown.length} of {numeric.length} groups. The table below contains all
          returned rows.
        </p>
      )}
    </figure>
  );
}

function ResultTable({ query }: { query: QueryOut }) {
  const [page, setPage] = useState(0);
  const [sort, setSort] = useState<{ column: string; direction: "asc" | "desc" } | null>(null);
  const result = query.result;
  const pageSize = 10;

  const rows = useMemo(() => {
    if (!result) return [];
    if (!sort) return result.rows;
    return [...result.rows].sort((left, right) => {
      const a = left[sort.column];
      const b = right[sort.column];
      if (a === b) return 0;
      if (a === null || a === undefined) return 1;
      if (b === null || b === undefined) return -1;
      const comparison = a < b ? -1 : 1;
      return sort.direction === "asc" ? comparison : -comparison;
    });
  }, [result, sort]);

  if (!result || result.rows.length === 0) return null;
  const numericColumns = new Set(
    result.columns.filter((column) => isNumericColumn(result.rows, column.name)).map((column) => column.name),
  );
  const totalPages = Math.max(1, Math.ceil(rows.length / pageSize));
  const current = Math.min(page, totalPages - 1);
  const visible = rows.slice(current * pageSize, current * pageSize + pageSize);
  const unit = query.provenance?.metric_unit ?? "number";

  return (
    <div className="stack" style={{ gap: 8 }}>
      <div className="table-wrap">
        <table className="data">
          <thead>
            <tr>
              {result.columns.map((column) => (
                <th key={column.name} className={numericColumns.has(column.name) ? "num" : ""}>
                  <button
                    onClick={() =>
                      setSort((previous) =>
                        previous?.column === column.name
                          ? {
                              column: column.name,
                              direction: previous.direction === "asc" ? "desc" : "asc",
                            }
                          : { column: column.name, direction: "asc" },
                      )
                    }
                    aria-label={`Sort by ${column.label}`}
                  >
                    {column.label}
                    {sort?.column === column.name ? (sort.direction === "asc" ? " ↑" : " ↓") : ""}
                  </button>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {visible.map((row, index) => (
              <tr key={index}>
                {result.columns.map((column) => (
                  <td key={column.name} className={numericColumns.has(column.name) ? "num" : ""}>
                    {formatValue(row[column.name], numericColumns.has(column.name) ? unit : "text")}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="row-between">
        <span className="tiny muted">
          Showing {current * pageSize + 1}–{Math.min(rows.length, (current + 1) * pageSize)} of{" "}
          {rows.length} returned rows
          {result.truncated ? " (result was capped by the row limit)" : ""}
        </span>
        {totalPages > 1 && (
          <div className="row" style={{ gap: 6 }}>
            <button
              className="btn btn-secondary btn-sm"
              onClick={() => setPage(Math.max(0, current - 1))}
              disabled={current === 0}
            >
              Previous
            </button>
            <span className="tiny muted">
              Page {current + 1} of {totalPages}
            </span>
            <button
              className="btn btn-secondary btn-sm"
              onClick={() => setPage(Math.min(totalPages - 1, current + 1))}
              disabled={current >= totalPages - 1}
            >
              Next
            </button>
          </div>
        )}
      </div>
    </div>
  );
}

function SystemInfoCard({ query }: { query: QueryOut }) {
  const system = query.system;
  if (!system) return null;

  return (
    <div className="system-card">
      <div className="system-card-head">
        <span className="system-icon" aria-hidden>
          <SparkIcon width={16} height={16} />
        </span>
        <div>
          <div className="card-title">{system.title}</div>
          <div className="tiny muted">
            Answered from workspace configuration. No query was run against your data.
          </div>
        </div>
      </div>

      {system.facts.length > 0 && (
        <dl className="system-facts">
          {system.facts.map((fact) => (
            <div className="system-fact" key={`${fact.label}-${fact.value}`}>
              <dt>{fact.label}</dt>
              <dd>{fact.value}</dd>
            </div>
          ))}
        </dl>
      )}

      {system.items.length > 0 && (
        <div>
          <div className="tiny muted" style={{ marginBottom: 6 }}>
            {system.items_label ?? "Details"}
          </div>
          <ul className="system-items">
            {system.items.map((item) => (
              <li key={item}>{item}</li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

export function ResultView({
  query,
  canExport,
  onFeedback,
  onFollowUp,
}: {
  query: QueryOut;
  canExport: boolean;
  onFeedback?: (verdict: "correct" | "incorrect") => void;
  onFollowUp?: () => void;
}) {
  const [feedback, setFeedback] = useState<"correct" | "incorrect" | null>(null);
  const [action, setAction] = useState(query.action);
  const provenance = query.provenance;

  useEffect(() => setAction(query.action), [query.action]);

  if (query.state === "CLARIFICATION_REQUIRED") return null;

  const stateLabel = STATE_LABELS[query.state] ?? query.state;
  const isProblem = [
    "UNSUPPORTED",
    "NOT_SUPPORTED",
    "DENIED",
    "REJECTED",
    "FAILED",
    "TIMED_OUT",
    "CANCELLED",
  ].includes(query.state);
  const isSystemAnswer = query.answer_kind === "system_information" && !!query.system;
  const isAction = !!action;
  const isRecords = !!query.records;

  return (
    <article className="answer-card" aria-label="Answer">
      <div className="answer-head">
        <div className="answer-meta">
          <DecisionBadge decision={query.decision} />
          {query.state === "DELIVERED" && !isSystemAnswer && !isAction && (
            <span className="badge badge-neutral">
              <ShieldIcon width={12} height={12} />
              {isRecords ? "Read from approved tables" : "Read-only query"}
            </span>
          )}
          {isAction && (
            <span className="badge badge-warning">
              <ShieldIcon width={12} height={12} />
              {action?.status === "PREVIEW"
                ? "Waits for confirmation"
                : action?.status === "EXECUTED"
                  ? "Change applied"
                  : "Data change"}
            </span>
          )}
          {isSystemAnswer && <span className="badge badge-neutral">Application information</span>}
          {query.state === "PARTIAL" && <span className="badge badge-warning">Partial result</span>}
          {provenance && <span className="badge badge-live">{provenance.freshness_label}</span>}
        </div>

        {isProblem ? (
          <div className={`alert ${query.state === "DENIED" ? "alert-error" : "alert-warning"}`}>
            <ShieldIcon width={18} height={18} />
            <div>
              {stateLabel !== decisionLabel(query.decision) && <strong>{stateLabel}</strong>}
              <p style={{ marginTop: 2 }}>{query.answer ?? query.error_message ?? "No answer."}</p>
              {query.state === "UNSUPPORTED" && (
                <p className="tiny" style={{ marginTop: 6, opacity: 0.85 }}>
                  The metric or data this needs is not part of the approved semantic catalog. An
                  administrator can add it in Semantic catalog.
                </p>
              )}
              {query.state === "NOT_SUPPORTED" && (
                <p className="tiny" style={{ marginTop: 6, opacity: 0.85 }}>
                  This is a product capability that does not exist yet, not a missing metric.
                </p>
              )}
              {query.error_code && (
                <p className="tiny" style={{ marginTop: 4, opacity: 0.75 }}>
                  Reference: {query.error_code} · {query.correlation_id}
                </p>
              )}
            </div>
          </div>
        ) : isSystemAnswer ? (
          <SystemInfoCard query={query} />
        ) : isAction && action ? (
          <ActionPreviewCard action={action} onChange={setAction} />
        ) : (
          <p className="answer-text">{query.answer}</p>
        )}

        {provenance && (
          <div className="answer-meta">
            {provenance.metric_name && (
              <span className="context-chip">
                <strong>Metric</strong> {provenance.metric_name} v{provenance.metric_version}
              </span>
            )}
            {provenance.object_label && (
              <span className="context-chip">
                <strong>Table</strong> {provenance.object_label}
              </span>
            )}
            {provenance.time_range && (
              <span className="context-chip">
                <strong>Period</strong> {provenance.time_range.label}
              </span>
            )}
            {Object.entries(provenance.filters).map(([key, value]) => (
              <span className="context-chip" key={key}>
                <strong>{titleCase(key)}</strong> {String(value)}
              </span>
            ))}
            {provenance.dimensions.length > 0 && (
              <span className="context-chip">
                <strong>Grouped by</strong> {provenance.dimensions.map(titleCase).join(", ")}
              </span>
            )}
            <span className="context-chip">
              <strong>Source</strong> {provenance.source_name}
            </span>
          </div>
        )}
      </div>

      {!isProblem && !isAction && (query.result || provenance) && (
        <div className="answer-body">
          <TrendChart query={query} />
          <ResultTable query={query} />

          {provenance && (
            <details className="evidence">
              <summary>How this was calculated</summary>
              <div className="evidence-body">
                <dl className="kv">
                  {provenance.metric_definition && (
                    <>
                      <dt>Metric definition</dt>
                      <dd>{provenance.metric_definition}</dd>
                      <dt>Metric owner</dt>
                      <dd>{provenance.metric_owner || "—"}</dd>
                    </>
                  )}
                  {query.records && (
                    <>
                      <dt>Table</dt>
                      <dd>
                        {query.records.object_label}
                        {query.records.join_object ? ` joined to ${query.records.join_object}` : ""}
                      </dd>
                      <dt>Row limit</dt>
                      <dd>{query.records.limit} rows per question</dd>
                    </>
                  )}
                  <dt>Source</dt>
                  <dd>
                    {provenance.source_name} · {provenance.connection_mode.replace(/_/g, " ")}
                  </dd>
                  <dt>Freshness</dt>
                  <dd>{provenance.freshness_label}</dd>
                  <dt>Schema version</dt>
                  <dd>{provenance.schema_version}</dd>
                  <dt>Executed</dt>
                  <dd>{formatDateTime(provenance.executed_at)}</dd>
                  <dt>Duration</dt>
                  <dd>{query.result ? `${query.result.duration_ms} ms` : "—"}</dd>
                  <dt>Row count</dt>
                  <dd>
                    {query.result?.row_count ?? 0}
                    {query.result?.truncated ? " (capped)" : ""}
                  </dd>
                  <dt>Validation</dt>
                  <dd>
                    {provenance.validation_status === "passed"
                      ? "Passed policy checks"
                      : provenance.validation_status || "Not recorded"}
                  </dd>
                  <dt>Interpretation</dt>
                  <dd>
                    {provenance.model_provider} / {provenance.model_name}
                    {provenance.model_status === "ok" && " (validated against the catalog)"}
                    {provenance.model_status === "failed" && " (model unavailable, rules used)"}
                    {provenance.model_status === "not_configured" && " (rules only)"}
                  </dd>
                  <dt>Correlation ID</dt>
                  <dd className="mono">{provenance.correlation_id}</dd>
                </dl>

                {provenance.assumptions.length > 0 && (
                  <div>
                    <div className="tiny muted" style={{ marginBottom: 4 }}>
                      Assumptions
                    </div>
                    <ul className="small" style={{ margin: 0, paddingLeft: 18 }}>
                      {provenance.assumptions.map((item) => (
                        <li key={item}>{item}</li>
                      ))}
                    </ul>
                  </div>
                )}

                {provenance.limitations.length > 0 && (
                  <div>
                    <div className="tiny muted" style={{ marginBottom: 4 }}>
                      Limitations
                    </div>
                    <ul className="small" style={{ margin: 0, paddingLeft: 18 }}>
                      {provenance.limitations.map((item) => (
                        <li key={item}>{item}</li>
                      ))}
                    </ul>
                  </div>
                )}

                <div>
                  <div className="tiny muted" style={{ marginBottom: 4 }}>
                    Policy checks
                  </div>
                  <div className="check-list">
                    {provenance.validation_checks.map((check) => (
                      <span key={check.name} className={`check ${check.passed ? "pass" : "fail"}`}>
                        {check.passed ? <CheckIcon /> : <XIcon />}
                        <span>
                          <strong>{titleCase(check.name)}</strong> — {check.detail}
                        </span>
                      </span>
                    ))}
                  </div>
                </div>

                <div>
                  <div className="tiny muted" style={{ marginBottom: 4 }}>
                    {provenance.sql ? "Executed SQL (values bound as parameters)" : "SQL"}
                  </div>
                  {provenance.sql ? (
                    <pre className="sql">{provenance.sql}</pre>
                  ) : (
                    <p className="small muted">
                      SQL is hidden for your role. Ask an administrator for the technical view.
                    </p>
                  )}
                </div>
              </div>
            </details>
          )}
        </div>
      )}

      <div className="feedback-row">
        {query.result && query.result.rows.length > 0 && canExport && (
          <button
            className="btn btn-secondary btn-sm"
            onClick={() =>
              downloadCsv(
                `querywise-${query.id.slice(0, 8)}.csv`,
                query.result?.rows ?? [],
              )
            }
          >
            <DownloadIcon />
            Export CSV
          </button>
        )}
        {onFollowUp && (
          <button className="btn btn-ghost btn-sm" onClick={onFollowUp}>
            Ask a follow-up
          </button>
        )}
        <span className="grow" />
        {onFeedback && (
          <div className="row" style={{ gap: 6 }}>
            <span className="tiny muted">Was this answer correct?</span>
            <button
              className="icon-btn"
              aria-label="Answer was correct"
              aria-pressed={feedback === "correct"}
              onClick={() => {
                setFeedback("correct");
                onFeedback("correct");
              }}
              style={feedback === "correct" ? { borderColor: "#8ac8a9", color: "#176b5b" } : undefined}
            >
              <ThumbUpIcon width={15} height={15} />
            </button>
            <button
              className="icon-btn"
              aria-label="Answer was incorrect"
              aria-pressed={feedback === "incorrect"}
              onClick={() => {
                setFeedback("incorrect");
                onFeedback("incorrect");
              }}
              style={feedback === "incorrect" ? { borderColor: "#e2b6b6", color: "#a23f3f" } : undefined}
            >
              <ThumbDownIcon width={15} height={15} />
            </button>
          </div>
        )}
      </div>
    </article>
  );
}
