import { Navigate, Route, Routes } from "react-router-dom";
import { useAuth } from "./lib/auth";
import { Layout } from "./components/Layout";
import { Spinner } from "./components/ui";
import LoginPage from "./pages/Login";
import HomePage from "./pages/Home";
import CasesPage from "./pages/Cases";
import CaseDetailPage from "./pages/case/CaseDetail";
import ApprovalsPage from "./pages/Approvals";
import TicketsBoardPage from "./pages/TicketsBoard";
import KnowledgePage from "./pages/Knowledge";
import MetricsPage from "./pages/Metrics";

export default function App() {
  const { user, loading, can } = useAuth();
  if (loading) return <div className="grid h-screen place-items-center"><Spinner label="Signing in…" /></div>;
  if (!user) {
    return (
      <Routes>
        <Route path="*" element={<LoginPage />} />
      </Routes>
    );
  }
  return (
    <Layout>
      <Routes>
        <Route path="/" element={<HomePage />} />
        <Route path="/cases" element={<CasesPage />} />
        <Route path="/cases/:id" element={<CaseDetailPage />} />
        <Route path="/approvals" element={<ApprovalsPage />} />
        <Route path="/tickets" element={<TicketsBoardPage />} />
        <Route path="/knowledge" element={<KnowledgePage />} />
        <Route path="/metrics" element={can("metrics.read") ? <MetricsPage /> : <Navigate to="/" replace />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </Layout>
  );
}
