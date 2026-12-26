import { Navigate, Route, Routes } from "react-router-dom";
import { useAuth } from "./AuthContext";
import { AppShell } from "./components/AppShell";
import { LoginPage } from "./pages/Login";
import { OverviewPage } from "./pages/Overview";
import { AskPage } from "./pages/Ask";
import { DataPage } from "./pages/Data";
import { SourcesPage } from "./pages/Sources";
import { CatalogPage } from "./pages/Catalog";
import { HistoryPage } from "./pages/History";
import { ReportsPage } from "./pages/Reports";
import { TeamPage } from "./pages/Team";
import { SettingsPage } from "./pages/Settings";

function RequireAuth({ children }: { children: JSX.Element }) {
  const { session, loading } = useAuth();
  if (loading) {
    return (
      <div className="content" style={{ maxWidth: 520, marginTop: 80 }}>
        <div className="skeleton" style={{ height: 18, width: "50%", marginBottom: 12 }} />
        <div className="skeleton" style={{ height: 14, width: "80%" }} />
      </div>
    );
  }
  if (!session) return <Navigate to="/login" replace />;
  return children;
}

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route
        element={
          <RequireAuth>
            <AppShell />
          </RequireAuth>
        }
      >
        <Route path="/" element={<OverviewPage />} />
        <Route path="/ask" element={<AskPage />} />
        <Route path="/sources" element={<SourcesPage />} />
        <Route path="/data" element={<DataPage />} />
        <Route path="/catalog" element={<CatalogPage />} />
        <Route path="/reports" element={<ReportsPage />} />
        <Route path="/history" element={<HistoryPage />} />
        <Route path="/team" element={<TeamPage />} />
        <Route path="/settings" element={<SettingsPage />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  );
}
