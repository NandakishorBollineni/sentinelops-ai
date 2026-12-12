import { Navigate, Route, Routes } from "react-router-dom";
import { AppShell } from "./layouts/AppShell";
import { IncidentDetailPage } from "./pages/IncidentDetailPage";
import { IncidentsPage } from "./pages/IncidentsPage";
import { LoginPage } from "./pages/LoginPage";
import { NotFoundPage } from "./pages/NotFoundPage";
import { OrganizationSelectPage } from "./pages/OrganizationSelectPage";
import { useAuth } from "./hooks/useAuth";
import { Spinner } from "./components/ui";

function RequireSession({ children }: { children: React.ReactNode }) {
  const { status } = useAuth();
  if (status === "loading") {
    return (
      <div className="grid min-h-full place-items-center">
        <Spinner label="Checking your session" />
      </div>
    );
  }
  if (status === "anonymous") return <Navigate to="/login" replace />;
  if (status === "needs_organization") return <Navigate to="/select-organization" replace />;
  return <>{children}</>;
}

export function App() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route path="/select-organization" element={<OrganizationSelectPage />} />
      <Route
        element={
          <RequireSession>
            <AppShell />
          </RequireSession>
        }
      >
        <Route path="/incidents" element={<IncidentsPage />} />
        <Route path="/incidents/:incidentId" element={<IncidentDetailPage />} />
      </Route>
      <Route path="/" element={<Navigate to="/incidents" replace />} />
      <Route path="*" element={<NotFoundPage />} />
    </Routes>
  );
}
