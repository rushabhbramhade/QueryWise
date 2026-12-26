import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useAuth } from "../AuthContext";
import { api } from "../lib/api";
import type { Overview } from "../lib/types";
import { formatPercent, relativeTime } from "../lib/format";
import { Composer } from "../components/Composer";
import { ActionStatusBadge, FreshnessBadge, QueryStateBadge, StatusBadge } from "../components/Badge";
import { DatabaseIcon, SparkIcon } from "../components/Icons";
import { useToast } from "../components/Toast";

export function OverviewPage() {
  const { session, can } = useAuth();
  const navigate = useNavigate();
  const toast = useToast();
  const [overview, setOverview] = useState<Overview | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api
      .overview()
      .then(setOverview)
      .catch((err) => setError(err instanceof Error ? err.message : "Could not load the workspace."));
  }, []);

  const ask = (question: string) => {
    if (!can("query")) {
      toast("Your role cannot run queries.", "error");
      return;
    }
    navigate("/ask", { state: { question } });
  };

  return (
    <div className="stack" style={{ gap: 20 }}>
      <div className="page-head" style={{ marginBottom: 0 }}>
        <div>
          <div className="eyebrow">Workspace overview</div>
          <h1>Good to see you, {overview?.greeting_name ?? session?.user.name.split(" ")[0]}.</h1>
          <p>
            Ask a question in plain language. QueryWise checks approved definitions, resolves
            ambiguity, and shows how each answer was produced.
          </p>
        </div>
      </div>

      {error && <div className="alert alert-error">{error}</div>}

      <Composer onSubmit={ask} busy={false} examples={overview?.starter_questions ?? []} />

      <div className="stat-grid">
        <div className="card stat">
          <div className="stat-label">Connected sources</div>
          <div className="stat-value">{overview?.connected_source_count ?? "—"}</div>
          <div className="stat-note">of {overview?.source_count ?? 0} configured</div>
        </div>
        <div className="card stat">
          <div className="stat-label">Questions (7 days)</div>
          <div className="stat-value">{overview?.query_count_7d ?? "—"}</div>
          <div className="stat-note">across this workspace</div>
        </div>
        <div className="card stat">
          <div className="stat-label">Clarification rate</div>
          <div className="stat-value">
            {overview ? formatPercent(overview.clarification_rate) : "—"}
          </div>
          <div className="stat-note">questions that needed one decision</div>
        </div>
        <div className="card stat">
          <div className="stat-label">Delivered answers</div>
          <div className="stat-value">{overview ? formatPercent(overview.success_rate) : "—"}</div>
          <div className="stat-note">clear, supported and executed</div>
        </div>
      </div>

      <div className="stack" style={{ gap: 16 }}>
        <div className="card card-pad">
          <div className="card-head">
            <div>
              <div className="card-title">Connection health</div>
              <div className="card-sub">Freshness is shown for every source and every answer.</div>
            </div>
            <button className="btn btn-secondary btn-sm" onClick={() => navigate("/sources")}>
              Manage sources
            </button>
          </div>
          {overview && overview.sources.length > 0 ? (
            <div className="stack" style={{ gap: 10 }}>
              {overview.sources.map((source) => (
                <div className="row-between" key={source.id}>
                  <div className="row" style={{ gap: 10 }}>
                    <span className="source-icon" style={{ width: 32, height: 32 }}>
                      <DatabaseIcon width={16} height={16} />
                    </span>
                    <div>
                      <div style={{ fontWeight: 600 }}>{source.name}</div>
                      <div className="tiny muted">
                        {source.allowed_object_count} of {source.object_count} objects approved ·{" "}
                        schema v{source.schema_version} · tested {relativeTime(source.last_tested_at)}
                      </div>
                    </div>
                  </div>
                  <div className="row" style={{ gap: 8 }}>
                    <FreshnessBadge mode={source.freshness_mode} />
                    <StatusBadge status={source.status} />
                  </div>
                </div>
              ))}
            </div>
          ) : (
            <div className="empty">
              <p>No data source is connected yet.</p>
              <button className="btn btn-primary btn-sm" onClick={() => navigate("/sources")}>
                Connect a source
              </button>
            </div>
          )}
        </div>

        <div className="card card-pad">
          <div className="card-head">
            <div>
              <div className="card-title">Recent questions</div>
              <div className="card-sub">Outcome and freshness, not just the prompt.</div>
            </div>
            <button className="btn btn-secondary btn-sm" onClick={() => navigate("/history")}>
              View history
            </button>
          </div>
          {overview && overview.recent_queries.length > 0 ? (
            <div className="table-wrap">
              <table className="data">
                <thead>
                  <tr>
                    <th>Question</th>
                    <th>Outcome</th>
                    <th>Metric</th>
                    <th>Freshness</th>
                    <th>When</th>
                  </tr>
                </thead>
                <tbody>
                  {overview.recent_queries.map((query) => (
                    <tr key={query.id}>
                      <td style={{ maxWidth: 320 }}>{query.question}</td>
                      <td>
                        {query.action_status ? (
                          <ActionStatusBadge status={query.action_status} undone={query.action_undone} />
                        ) : (
                          <QueryStateBadge state={query.state} />
                        )}
                      </td>
                      <td className="muted">{query.metric_name ?? "—"}</td>
                      <td className="muted small">{query.freshness_label ?? "—"}</td>
                      <td className="muted small">{relativeTime(query.created_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <div className="empty">
              <SparkIcon width={20} height={20} />
              <p style={{ marginTop: 6 }}>No questions yet. Try one of the starter prompts above.</p>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
