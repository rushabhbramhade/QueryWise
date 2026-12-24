import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { ChartIcon } from "../components/Icons";
import { formatDateTime } from "../lib/format";
import { useToast } from "../components/Toast";

interface SavedReport {
  id: string;
  question: string;
  saved_at: string;
}

function readReports(): SavedReport[] {
  try {
    return JSON.parse(localStorage.getItem("qw_saved_reports") ?? "[]") as SavedReport[];
  } catch {
    return [];
  }
}

export function ReportsPage() {
  const navigate = useNavigate();
  const toast = useToast();
  const [reports, setReports] = useState<SavedReport[]>(readReports);

  const remove = (id: string) => {
    const next = reports.filter((report) => report.id !== id);
    setReports(next);
    localStorage.setItem("qw_saved_reports", JSON.stringify(next));
    toast("Report removed.", "success");
  };

  return (
    <div className="stack" style={{ gap: 20 }}>
      <div className="page-head" style={{ marginBottom: 0 }}>
        <div>
          <div className="eyebrow">Saved questions</div>
          <h1>Reports</h1>
          <p>
            Saved questions stored in this browser. Re-running always re-checks permissions, the
            schema version and data freshness.
          </p>
        </div>
        <span className="badge badge-warning">Browser-local in this release</span>
      </div>

      <div className="card card-pad">
        {reports.length === 0 ? (
          <div className="empty">
            <ChartIcon width={22} height={22} />
            <p style={{ marginTop: 8 }}>No saved reports yet.</p>
            <p className="small muted" style={{ marginTop: 4 }}>
              Ask a question, then choose “Save this question to reports” under the answer.
            </p>
            <button className="btn btn-primary btn-sm" onClick={() => navigate("/ask")}>
              Ask a question
            </button>
          </div>
        ) : (
          <div className="stack" style={{ gap: 10 }}>
            {reports.map((report) => (
              <div className="row-between" key={`${report.id}-${report.saved_at}`}>
                <div>
                  <div style={{ fontWeight: 600 }}>{report.question}</div>
                  <div className="tiny muted">Saved {formatDateTime(report.saved_at)}</div>
                </div>
                <div className="row" style={{ gap: 6 }}>
                  <button
                    className="btn btn-secondary btn-sm"
                    onClick={() => navigate("/ask", { state: { question: report.question } })}
                  >
                    Run again
                  </button>
                  <button className="btn btn-ghost btn-sm" onClick={() => remove(report.id)}>
                    Remove
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
