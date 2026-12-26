import { useCallback, useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../lib/api";
import { ChartIcon } from "../components/Icons";
import { formatDateTime, titleCase } from "../lib/format";
import type { Report } from "../lib/types";
import { useToast } from "../components/Toast";

export function ReportsPage() {
  const navigate = useNavigate();
  const toast = useToast();
  const [reports, setReports] = useState<Report[]>([]);
  const [loading, setLoading] = useState(true);
  const [editing, setEditing] = useState<Report | null>(null);
  const [title, setTitle] = useState("");

  const refresh = useCallback(async () => {
    setLoading(true);
    try {
      setReports(await api.reports());
    } catch (err) {
      toast(err instanceof Error ? err.message : "Could not load reports.", "error");
    } finally {
      setLoading(false);
    }
  }, [toast]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const remove = async (report: Report) => {
    try {
      await api.deleteReport(report.id);
      setReports((current) => current.filter((item) => item.id !== report.id));
      toast("Report removed.", "success");
    } catch (err) {
      toast(err instanceof Error ? err.message : "Could not remove the report.", "error");
    }
  };

  const saveTitle = async () => {
    if (!editing) return;
    try {
      const updated = await api.updateReport(editing.id, { title });
      setReports((current) => current.map((item) => (item.id === updated.id ? updated : item)));
      setEditing(null);
      toast("Report renamed.", "success");
    } catch (err) {
      toast(err instanceof Error ? err.message : "Could not rename the report.", "error");
    }
  };

  return (
    <div className="stack" style={{ gap: 20 }}>
      <div className="page-head" style={{ marginBottom: 0 }}>
        <div>
          <div className="eyebrow">Saved questions</div>
          <h1>Reports</h1>
          <p>
            A report points at a delivered answer. Running it again re-checks permissions, the
            schema version and data freshness, so a report never shows stale data.
          </p>
        </div>
        <span className="badge badge-neutral">Stored per workspace</span>
      </div>

      <div className="card card-pad">
        {loading && <div className="skeleton" style={{ height: 160 }} />}
        {!loading && reports.length === 0 && (
          <div className="empty">
            <ChartIcon width={22} height={22} />
            <p style={{ marginTop: 8 }}>No saved reports yet.</p>
            <p className="small muted" style={{ marginTop: 4 }}>
              Ask a question, then choose “Save as report” under the answer.
            </p>
            <button className="btn btn-primary btn-sm" onClick={() => navigate("/ask")}>
              Ask a question
            </button>
          </div>
        )}
        {!loading && reports.length > 0 && (
          <div className="stack" style={{ gap: 10 }}>
            {reports.map((report) => (
              <div className="row-between" key={report.id}>
                <div>
                  <div style={{ fontWeight: 600 }}>{report.title}</div>
                  <div className="small muted">{report.question}</div>
                  <div className="tiny muted">
                    {report.source_name ?? "—"}
                    {report.row_count !== null && ` · ${report.row_count} rows`}
                    {report.answer_kind && ` · ${titleCase(report.answer_kind)}`}
                    {report.owner_name && ` · ${report.owner_name}`}
                    {` · saved ${formatDateTime(report.created_at)}`}
                  </div>
                  {report.description && (
                    <div className="tiny muted" style={{ marginTop: 2 }}>
                      {report.description}
                    </div>
                  )}
                </div>
                <div className="row" style={{ gap: 6 }}>
                  <button
                    className="btn btn-secondary btn-sm"
                    onClick={() => navigate("/ask", { state: { question: report.question } })}
                  >
                    Run again
                  </button>
                  <button
                    className="btn btn-ghost btn-sm"
                    onClick={() => {
                      setEditing(report);
                      setTitle(report.title);
                    }}
                  >
                    Rename
                  </button>
                  <button className="btn btn-ghost btn-sm" onClick={() => remove(report)}>
                    Remove
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {editing && (
        <div className="card card-pad">
          <div className="card-title" style={{ marginBottom: 8 }}>
            Rename report
          </div>
          <div className="row" style={{ gap: 8 }}>
            <input
              className="input grow"
              value={title}
              onChange={(event) => setTitle(event.target.value)}
              aria-label="Report title"
            />
            <button className="btn btn-primary btn-sm" onClick={saveTitle}>
              Save
            </button>
            <button className="btn btn-ghost btn-sm" onClick={() => setEditing(null)}>
              Cancel
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
