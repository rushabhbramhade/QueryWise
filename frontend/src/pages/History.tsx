import { useEffect, useState } from "react";
import { useAuth } from "../AuthContext";
import { api } from "../lib/api";
import type { QueryOut, QuerySummary } from "../lib/types";
import { formatDateTime } from "../lib/format";
import {
  ActionStatusBadge,
  DecisionBadge,
  QueryStateBadge,
  decisionLabel,
  stateLabel,
} from "../components/Badge";
import { ResultView } from "../components/ResultView";
import { Modal } from "../components/Modal";
import { useToast } from "../components/Toast";

export function HistoryPage() {
  const { can } = useAuth();
  const toast = useToast();
  const [rows, setRows] = useState<QuerySummary[]>([]);
  const [search, setSearch] = useState("");
  const [state, setState] = useState("");
  const [loading, setLoading] = useState(true);
  const [detail, setDetail] = useState<QueryOut | null>(null);

  const load = async () => {
    setLoading(true);
    try {
      setRows(await api.history({ limit: 50, search: search || undefined, state: state || undefined }));
    } catch (err) {
      toast(err instanceof Error ? err.message : "Could not load history.", "error");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const openDetail = async (id: string) => {
    try {
      setDetail(await api.getQuery(id));
    } catch (err) {
      toast(err instanceof Error ? err.message : "Could not load that answer.", "error");
    }
  };

  return (
    <div className="stack" style={{ gap: 20 }}>
      <div className="page-head" style={{ marginBottom: 0 }}>
        <div>
          <div className="eyebrow">Audit trail</div>
          <h1>Query history</h1>
          <p>
            Every question keeps its outcome, source, metric version and freshness. Re-opening an
            answer re-checks your current permissions.
          </p>
        </div>
      </div>

      <div className="card card-pad">
        <form
          className="row"
          style={{ gap: 10, marginBottom: 14 }}
          onSubmit={(event) => {
            event.preventDefault();
            void load();
          }}
        >
          <div className="field grow">
            <label htmlFor="history-search" className="sr-only">
              Search questions
            </label>
            <input
              id="history-search"
              className="input"
              placeholder="Search questions…"
              value={search}
              onChange={(event) => setSearch(event.target.value)}
            />
          </div>
          <div className="field" style={{ width: 200 }}>
            <label htmlFor="history-state" className="sr-only">
              Outcome
            </label>
            <select
              id="history-state"
              className="select"
              value={state}
              onChange={(event) => setState(event.target.value)}
            >
              <option value="">All outcomes</option>
              <option value="DELIVERED">Delivered</option>
              <option value="CLARIFICATION_REQUIRED">Clarification</option>
              <option value="UNSUPPORTED">Unsupported</option>
              <option value="DENIED">Denied</option>
              <option value="REJECTED">Blocked</option>
              <option value="FAILED">Failed</option>
            </select>
          </div>
          <button className="btn btn-secondary" type="submit">
            Apply
          </button>
        </form>

        {loading ? (
          <div className="skeleton" style={{ height: 180 }} />
        ) : rows.length === 0 ? (
          <div className="empty">
            <p>No questions match these filters.</p>
          </div>
        ) : (
          <div className="table-wrap">
            <table className="data">
              <thead>
                <tr>
                  <th>Question</th>
                  <th>Outcome</th>
                  <th>Metric</th>
                  <th>Rows</th>
                  <th>Source</th>
                  <th>Asked by</th>
                  <th>When</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((row) => (
                  <tr
                    key={row.id}
                    onClick={() => openDetail(row.id)}
                    style={{ cursor: "pointer" }}
                    tabIndex={0}
                    onKeyDown={(event) => {
                      if (event.key === "Enter") void openDetail(row.id);
                    }}
                  >
                    <td style={{ maxWidth: 340 }}>{row.question}</td>
                    <td>
                      <div className="row" style={{ gap: 6 }}>
                        <DecisionBadge decision={row.decision} />
                        {row.action_status ? (
                          <ActionStatusBadge status={row.action_status} undone={row.action_undone} />
                        ) : (
                          decisionLabel(row.decision) !== stateLabel(row.state) && (
                            <QueryStateBadge state={row.state} />
                          )
                        )}
                      </div>
                    </td>
                    <td className="muted">{row.metric_name ?? "—"}</td>
                    <td className="muted">{row.row_count ?? "—"}</td>
                    <td className="muted small">{row.source_name ?? "—"}</td>
                    <td className="muted small">{row.user_name ?? "—"}</td>
                    <td className="muted small">{formatDateTime(row.created_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      <Modal
        open={Boolean(detail)}
        title="Answer detail"
        description={detail?.question}
        onClose={() => setDetail(null)}
        wide
      >
        {detail && (
          <ResultView
            query={detail}
            canExport={can("export")}
            onFeedback={(verdict) =>
              api
                .feedback(detail.id, verdict)
                .then(() => toast("Feedback recorded.", "success"))
                .catch(() => toast("Feedback could not be saved.", "error"))
            }
          />
        )}
      </Modal>
    </div>
  );
}
