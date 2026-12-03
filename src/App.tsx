import { useEffect } from 'react';
import { Link, Navigate, Outlet, Route, Routes, useLocation } from 'react-router-dom';
import { dashboardPath, SessionProvider, useSession } from './auth/Session';
import type { Role } from './auth/Session';
import Layout from './components/Layout';
import Assessors from './pages/Assessors';
import AssessorProfile from './pages/AssessorProfile';
import Dashboard from './pages/Dashboard';
import { MyAssessorProfilePage, MyProjectsPage, MyScreenshotsPage } from './pages/AssessorWorkspace';
import AdminDashboard from './pages/AdminDashboard';
import { InvoiceCorrect, InvoiceCreate } from './pages/BusinessCreate';
import { ProjectCreate, ProjectPage, ProjectsPage } from './pages/AuditProjects';
import Login from './pages/Login';
import Register from './pages/Register';
import PasswordReset from './pages/PasswordReset';
import WorkspaceHistory from './pages/WorkspaceHistory';
import AdminAccounts from './pages/AdminAccounts';
import { ActivityPage } from './pages/BusinessRecords';
import ReportsPage from './pages/Reports';
import { InvoicePage, InvoicesPage } from './pages/Invoices';
import PaymentManagement, { PersonPaymentLedger } from './pages/PaymentManagement';
import { SurveillanceDetailPage } from './pages/Records';
import SurveillanceRecords from './pages/SurveillanceRecords';
import SurveillanceCreate from './pages/SurveillanceCreate';
import SurveillanceUpload from './pages/SurveillanceUpload';
import Settings from './pages/Settings';
import { navigation } from './config/navigation';
import { assessorNavigation } from './config/assessorNavigation';

function Protected({ role }: { role?: Role }) {
  const { user } = useSession();
  if (!user) return <Navigate to="/login" replace />;
  return role && user.role !== role ? <Navigate to={dashboardPath(user.role)} replace /> : <Outlet />;
}

function WorkspacePayments() {
  const { user } = useSession();
  return user?.role === 'administrator' ? <PaymentManagement /> : <PersonPaymentLedger />;
}

function Home() {
  const { user } = useSession();
  return <Navigate to={user ? dashboardPath(user.role) : '/login'} replace />;
}

function WorkspaceRoutes() {
  const { loading, user } = useSession();
  const { pathname } = useLocation();
  useEffect(() => {
    const title = pathname === '/login' ? 'Sign in' : pathname === '/register' ? 'Create account' : pathname === '/zed-surveillance/upload' ? 'Upload screenshots' : pathname.endsWith('/dashboard') ? 'Dashboard' : (user?.role === 'assessor' ? assessorNavigation : navigation).find(item => item.path === pathname)?.label ?? 'Workspace';
    document.title = `${title} | P & P Associates`;
  }, [pathname, user?.role]);
  useEffect(() => {
    try {
      const preferences = JSON.parse(localStorage.getItem('pp-workspace-preferences') ?? '{}');
      document.documentElement.dataset.density = preferences.compact ? 'compact' : 'comfortable';
    } catch { /* Use the default density. */ }
  }, []);

  if (loading) return <main className="session-loading" role="status">Checking your session…</main>;
  return <Routes>
    <Route path="/login" element={<Login />} />
    <Route path="/register" element={<Register />} />
    <Route path="/forgot-password" element={<PasswordReset key="request" />} />
    <Route path="/reset-password" element={<PasswordReset key="confirm" confirm />} />
    <Route path="/logged-out" element={<Navigate to="/login" replace />} />
    <Route path="/" element={<Home />} />
    <Route element={<Protected />}>
      <Route element={<Layout />}>
        <Route element={<Protected role="administrator" />}>
          <Route path="/admin/dashboard" element={<AdminDashboard />} />
          <Route path="/assessors" element={<Assessors />} />
          <Route path="/assessors/:assessorId" element={<AssessorProfile />} />
          <Route path="/zed-surveillance/new" element={<SurveillanceCreate />} />
          <Route path="/audit-projects" element={<ProjectsPage />} />
          <Route path="/audit-projects/new" element={<ProjectCreate />} />
          <Route path="/audit-projects/:projectId" element={<ProjectPage />} />
          <Route path="/bills" element={<InvoicesPage />} />
          <Route path="/bills/new" element={<InvoiceCreate />} />
          <Route path="/bills/:invoiceId" element={<InvoicePage />} />
          <Route path="/bills/:invoiceId/correct" element={<InvoiceCorrect />} />
          <Route path="/reports/activity" element={<ActivityPage />} />
          <Route path="/payments/ledger/:personId" element={<PersonPaymentLedger />} />
          <Route path="/settings" element={<Settings />} />
          <Route path="/settings/accounts" element={<AdminAccounts />} />
          <Route path="/workspace/duplicates" element={<WorkspaceHistory key="duplicates" duplicates />} />
        </Route>
        <Route element={<Protected role="assessor" />}>
          <Route path="/assessor/dashboard" element={<Dashboard />} />
          <Route path="/assessor/screenshots" element={<MyScreenshotsPage />} />
          <Route path="/assessor/projects" element={<MyProjectsPage />} />
          <Route path="/assessor/profile" element={<MyAssessorProfilePage />} />
          <Route path="/zed-surveillance/upload" element={<SurveillanceUpload />} />
        </Route>
        <Route path="/zed-surveillance" element={<SurveillanceRecords />} />
        <Route path="/zed-surveillance/:recordId" element={<SurveillanceDetailPage />} />
        <Route path="/payments" element={<WorkspacePayments />} />
        <Route path="/workspace/activity" element={<WorkspaceHistory key="activity" />} />
        <Route path="/reports" element={<ReportsPage />} />
        <Route path="*" element={<div className="not-found"><h1>Page not found</h1><p>This page isn’t part of your workspace.</p><Link to="/" className="button button-primary">Back to dashboard</Link></div>} />
      </Route>
    </Route>
  </Routes>;
}

export default function App() {
  return <SessionProvider><WorkspaceRoutes /></SessionProvider>;
}
