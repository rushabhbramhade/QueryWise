import { useState } from "react";
import { Navigate } from "react-router-dom";
import { useAuth } from "../AuthContext";
import { MarkIcon, ShieldIcon, CheckIcon } from "../components/Icons";

const DEMO_ACCOUNTS = [
  { email: "ada@acme.test", role: "Owner" },
  { email: "ravi@acme.test", role: "Admin" },
  { email: "milo@acme.test", role: "Analyst" },
  { email: "bea@acme.test", role: "Business user" },
];

export function LoginPage() {
  const { session, login, loading } = useAuth();
  const [email, setEmail] = useState("ada@acme.test");
  const [password, setPassword] = useState("demo-password");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  if (!loading && session) return <Navigate to="/" replace />;

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await login(email, password);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Sign in failed.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="login-page">
      <section className="login-brand">
        <div>
          <div className="brand" style={{ padding: 0 }}>
            <span className="brandmark">
              <MarkIcon />
            </span>
            <div>
              <div className="brand-name">QueryWise</div>
              <div className="brand-sub">Your business data, understood</div>
            </div>
          </div>
          <h1>Ask your business data. Get answers you can check.</h1>
          <p>
            QueryWise connects to approved data sources, resolves what a question means, asks one
            clear question when it matters, then answers with the evidence. Data changes are
            previewed first and only applied when someone confirms them.
          </p>
          <div className="login-points">
            <span className="login-point">
              <CheckIcon /> Clarifies ambiguous metrics before any SQL runs
            </span>
            <span className="login-point">
              <CheckIcon /> Allowlisted, row-capped execution on approved tables only
            </span>
            <span className="login-point">
              <CheckIcon /> Writes previewed, confirmed, verified and logged
            </span>
            <span className="login-point">
              <CheckIcon /> Source, metric version, filters and freshness on every answer
            </span>
          </div>
        </div>
        <div className="login-point" style={{ color: "#8fa79a", fontSize: 12 }}>
          <ShieldIcon /> Demo workspace with synthetic commerce data. No real customer records.
        </div>
      </section>

      <section className="login-form-wrap">
        <form className="login-form" onSubmit={submit}>
          <div>
            <h2>Sign in</h2>
            <p className="small muted" style={{ marginTop: 4 }}>
              Use a demo account to explore the workspace.
            </p>
          </div>
          <div className="field">
            <label htmlFor="email">Work email</label>
            <input
              id="email"
              className="input"
              type="email"
              autoComplete="username"
              value={email}
              onChange={(event) => setEmail(event.target.value)}
              required
            />
          </div>
          <div className="field">
            <label htmlFor="password">Password</label>
            <input
              id="password"
              className="input"
              type="password"
              autoComplete="current-password"
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              required
            />
          </div>
          {error && (
            <div className="alert alert-error" role="alert">
              {error}
            </div>
          )}
          <button className="btn btn-primary" type="submit" disabled={busy}>
            {busy ? "Signing in…" : "Sign in"}
          </button>
          <div className="demo-accounts">
            <span className="tiny muted">Demo accounts · password “demo-password”</span>
            {DEMO_ACCOUNTS.map((account) => (
              <button
                type="button"
                key={account.email}
                className="demo-account"
                onClick={() => {
                  setEmail(account.email);
                  setPassword("demo-password");
                }}
              >
                <span>{account.email}</span>
                <span className="muted">{account.role}</span>
              </button>
            ))}
          </div>
        </form>
      </section>
    </div>
  );
}
