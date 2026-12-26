import { useEffect, useState } from "react";
import { NavLink, Outlet, useLocation } from "react-router-dom";
import { useAuth } from "../AuthContext";
import {
  BookIcon,
  ChartIcon,
  ChatIcon,
  ClockIcon,
  DatabaseIcon,
  GridIcon,
  MarkIcon,
  MenuIcon,
  SettingsIcon,
  ShieldIcon,
  TableIcon,
  UsersIcon,
} from "./Icons";

const PRIMARY = [
  { to: "/", label: "Overview", icon: GridIcon, end: true },
  { to: "/ask", label: "Ask QueryWise", icon: ChatIcon },
  { to: "/sources", label: "Data sources", icon: DatabaseIcon },
  { to: "/data", label: "Browse data", icon: TableIcon },
  { to: "/reports", label: "Reports", icon: ChartIcon },
  { to: "/history", label: "Query history", icon: ClockIcon },
];

const ADMIN = [
  { to: "/catalog", label: "Semantic catalog", icon: BookIcon },
  { to: "/team", label: "Team & access", icon: UsersIcon },
  { to: "/settings", label: "Settings", icon: SettingsIcon },
];

const TITLES: Record<string, string> = {
  "/": "Overview",
  "/ask": "Ask QueryWise",
  "/sources": "Data sources",
  "/data": "Browse data",
  "/catalog": "Semantic catalog",
  "/reports": "Reports",
  "/history": "Query history",
  "/team": "Team & access",
  "/settings": "Settings",
};

function initials(name: string) {
  return name
    .split(" ")
    .map((part) => part[0])
    .slice(0, 2)
    .join("")
    .toUpperCase();
}

export function AppShell() {
  const { session, logout } = useAuth();
  const location = useLocation();
  const [drawerOpen, setDrawerOpen] = useState(false);

  useEffect(() => {
    setDrawerOpen(false);
  }, [location.pathname]);

  const adminItems = ADMIN.filter((item) =>
    item.to === "/catalog" ? session?.permissions.includes("manage_catalog") : true,
  );

  return (
    <div className="app-shell">
      {drawerOpen && (
        <div className="sidebar-backdrop" onClick={() => setDrawerOpen(false)} aria-hidden />
      )}
      <aside className={`sidebar ${drawerOpen ? "open" : ""}`} aria-label="Primary navigation">
        <div className="brand">
          <span className="brandmark">
            <MarkIcon />
          </span>
          <div>
            <div className="brand-name">QueryWise</div>
            <div className="brand-sub">Data, understood</div>
          </div>
        </div>

        <div className="workspace">
          <span className="workspace-badge">
            {(session?.tenant.name ?? "W").slice(0, 1).toUpperCase()}
          </span>
          <div>
            <div className="workspace-label">Workspace</div>
            <div className="workspace-name">{session?.tenant.name ?? "Workspace"}</div>
          </div>
        </div>

        <nav className="nav" aria-label="Main">
          {PRIMARY.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.end}
              className={({ isActive }) => (isActive ? "active" : undefined)}
            >
              <item.icon />
              {item.label}
            </NavLink>
          ))}
          <div className="nav-divider" />
          <div className="nav-label" style={{ padding: "0 12px", marginBottom: 4 }}>
            Administration
          </div>
          {adminItems.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              className={({ isActive }) => (isActive ? "active" : undefined)}
            >
              <item.icon />
              {item.label}
            </NavLink>
          ))}
        </nav>

        <div className="side-bottom">
          <div className="profile">
            <span className="avatar">{initials(session?.user.name ?? "?")}</span>
            <div className="grow">
              <div className="profile-name">{session?.user.name}</div>
              <div className="profile-role">{session?.user.role.replace("_", " ")}</div>
            </div>
          </div>
          <button
            className="btn btn-ghost btn-sm"
            onClick={logout}
            style={{ color: "#c7d4cd", justifyContent: "flex-start", paddingLeft: 12 }}
          >
            Sign out
          </button>
        </div>
      </aside>

      <div className="main">
        <header className="topbar">
          <div className="row" style={{ gap: 12 }}>
            <button
              className="icon-btn menu-btn"
              onClick={() => setDrawerOpen(true)}
              aria-label="Open navigation"
            >
              <MenuIcon />
            </button>
            <div className="breadcrumb">
              {session?.tenant.name} <span aria-hidden> / </span>
              <strong>{TITLES[location.pathname] ?? "QueryWise"}</strong>
            </div>
          </div>
          <div className="top-actions">
            <span className="badge badge-live">
              <ShieldIcon width={13} height={13} />
              {session?.permissions.includes("write_data") ? "Governed writes" : "Read-only access"}
            </span>
            <span className="avatar" title={session?.user.email}>
              {initials(session?.user.name ?? "?")}
            </span>
          </div>
        </header>
        <main className="content">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
