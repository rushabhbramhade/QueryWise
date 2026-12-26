import { useEffect, useState } from "react";
import { useAuth } from "../AuthContext";
import { api } from "../lib/api";
import type { AuditEvent, User } from "../lib/types";
import { formatDateTime, titleCase } from "../lib/format";
import { Badge } from "../components/Badge";
import { useToast } from "../components/Toast";

const PERMISSIONS = [
  ["query", "Ask questions"],
  ["export", "Export results"],
  ["inspect_sql", "Inspect executed SQL"],
  ["manage_sources", "Manage data sources"],
  ["manage_catalog", "Approve metric definitions"],
  ["view_audit", "View audit log"],
  ["manage_team", "Manage team"],
];

const ROLE_MATRIX: Record<string, string[]> = {
  owner: PERMISSIONS.map(([key]) => key),
  admin: ["query", "export", "inspect_sql", "manage_sources", "manage_catalog", "view_audit"],
  analyst: ["query", "export", "inspect_sql"],
  business_user: ["query"],
};

export function TeamPage() {
  const { can, session } = useAuth();
  const toast = useToast();
  const [users, setUsers] = useState<User[]>([]);
  const [events, setEvents] = useState<AuditEvent[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    const load = async () => {
      setLoading(true);
      try {
        if (can("manage_team")) setUsers(await api.team());
        if (can("view_audit")) setEvents(await api.auditEvents(60));
      } catch (err) {
        toast(err instanceof Error ? err.message : "Could not load team data.", "error");
      } finally {
        setLoading(false);
      }
    };
    void load();
  }, [can, toast]);

  if (!can("view_audit") && !can("manage_team")) {
    return (
      <div className="card card-pad empty">
        <p>You do not have access to team or audit information.</p>
      </div>
    );
  }

  return (
    <div className="stack" style={{ gap: 20 }}>
      <div className="page-head" style={{ marginBottom: 0 }}>
        <div>
          <div className="eyebrow">Governance</div>
          <h1>Team &amp; access</h1>
          <p>Roles are enforced server-side. Hiding a control is never the authorization boundary.</p>
        </div>
      </div>

      <div className="card card-pad">
        <div className="card-head">
          <div>
            <div className="card-title">Members</div>
            <div className="card-sub">Workspace roles and the permissions each role carries.</div>
          </div>
        </div>
        {loading ? (
          <div className="skeleton" style={{ height: 140 }} />
        ) : (
          <div className="table-wrap">
            <table className="data">
              <thead>
                <tr>
                  <th>Name</th>
                  <th>Email</th>
                  <th>Role</th>
                  <th>Permissions</th>
                </tr>
              </thead>
              <tbody>
                {(users.length ? users : [session!.user]).map((user) => (
                  <tr key={user.id}>
                    <td style={{ fontWeight: 600 }}>{user.name}</td>
                    <td className="muted small">{user.email}</td>
                    <td>
                      <Badge tone="neutral">{titleCase(user.role)}</Badge>
                    </td>
                    <td className="small muted">
                      {(ROLE_MATRIX[user.role] ?? [])
                        .map((permission) => PERMISSIONS.find(([key]) => key === permission)?.[1])
                        .filter(Boolean)
                        .join(" · ")}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {can("view_audit") && (
        <div className="card card-pad">
          <div className="card-head">
            <div>
              <div className="card-title">Audit log</div>
              <div className="card-sub">
                Connection changes, queries, exports and administration. Secrets and row values are
                never recorded.
              </div>
            </div>
            <Badge tone="neutral">{events.length} recent events</Badge>
          </div>
          {loading ? (
            <div className="skeleton" style={{ height: 180 }} />
          ) : events.length === 0 ? (
            <div className="empty">No audit events yet.</div>
          ) : (
            <div className="table-wrap">
              <table className="data">
                <thead>
                  <tr>
                    <th>When</th>
                    <th>Actor</th>
                    <th>Action</th>
                    <th>Resource</th>
                    <th>Outcome</th>
                    <th>Detail</th>
                  </tr>
                </thead>
                <tbody>
                  {events.map((event) => (
                    <tr key={event.id}>
                      <td className="muted small">{formatDateTime(event.created_at)}</td>
                      <td className="small">{event.actor_email ?? "system"}</td>
                      <td className="mono small">{event.action}</td>
                      <td className="muted small">
                        {event.resource_type}
                        {event.resource_id ? ` · ${event.resource_id.slice(0, 8)}` : ""}
                      </td>
                      <td>
                        <Badge tone={event.outcome === "success" ? "success" : event.outcome}>
                          {event.outcome}
                        </Badge>
                      </td>
                      <td
                        className="tiny muted"
                        style={{
                          maxWidth: 280,
                          overflow: "hidden",
                          textOverflow: "ellipsis",
                          whiteSpace: "nowrap",
                        }}
                        title={JSON.stringify(event.detail ?? {})}
                      >
                        {Object.keys(event.detail ?? {}).length
                          ? JSON.stringify(event.detail)
                          : "—"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
