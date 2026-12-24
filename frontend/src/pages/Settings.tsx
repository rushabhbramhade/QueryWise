import { useAuth } from "../AuthContext";
import { Badge } from "../components/Badge";
import { ShieldIcon } from "../components/Icons";

export function SettingsPage() {
  const { session, logout } = useAuth();
  if (!session) return null;

  return (
    <div className="stack" style={{ gap: 20 }}>
      <div className="page-head" style={{ marginBottom: 0 }}>
        <div>
          <div className="eyebrow">Workspace</div>
          <h1>Settings</h1>
          <p>Workspace identity, session details and the guardrails this deployment enforces.</p>
        </div>
      </div>

      <div className="card card-pad">
        <div className="card-head">
          <div>
            <div className="card-title">Workspace</div>
            <div className="card-sub">Tenant boundary applied to every read and write.</div>
          </div>
          <Badge tone="live" dot>
            Isolated tenant
          </Badge>
        </div>
        <dl className="kv">
          <dt>Workspace</dt>
          <dd>{session.tenant.name}</dd>
          <dt>Tenant ID</dt>
          <dd className="mono">{session.tenant.id}</dd>
          <dt>Slug</dt>
          <dd className="mono">{session.tenant.slug}</dd>
        </dl>
      </div>

      <div className="card card-pad">
        <div className="card-head">
          <div>
            <div className="card-title">Your session</div>
            <div className="card-sub">Signed session tokens expire automatically.</div>
          </div>
        </div>
        <dl className="kv">
          <dt>Name</dt>
          <dd>{session.user.name}</dd>
          <dt>Email</dt>
          <dd>{session.user.email}</dd>
          <dt>Role</dt>
          <dd style={{ textTransform: "capitalize" }}>{session.user.role.replace("_", " ")}</dd>
          <dt>Permissions</dt>
          <dd>{session.permissions.join(", ")}</dd>
        </dl>
        <div className="divider" />
        <button className="btn btn-secondary" onClick={logout}>
          Sign out
        </button>
      </div>

      <div className="card card-pad">
        <div className="card-head">
          <div>
            <div className="card-title">Execution guardrails</div>
            <div className="card-sub">Enforced outside the language model.</div>
          </div>
          <ShieldIcon width={20} height={20} />
        </div>
        <ul className="small" style={{ margin: 0, paddingLeft: 18, lineHeight: 1.9 }}>
          <li>Read-only SELECT statements only; write, DDL and multi-statement queries are blocked.</li>
          <li>Tables, columns and functions must be approved in the semantic catalog.</li>
          <li>Values are bound as parameters, never concatenated into SQL.</li>
          <li>Every query has a statement timeout and a row cap; truncation is labelled.</li>
          <li>Answers record source, metric version, filters, freshness and validation checks.</li>
          <li>Cross-tenant access is rejected server-side on every request.</li>
        </ul>
        <div className="divider" />
        <a className="btn btn-secondary btn-sm" href="/docs" target="_blank" rel="noreferrer">
          Open API documentation
        </a>
      </div>
    </div>
  );
}
