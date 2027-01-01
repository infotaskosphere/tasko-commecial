import React, { Suspense } from 'react';
import { isSuperAdminUser, isPlatformOwnerUser } from '@/lib/userIdentity';
import { lazyWithRetry as lazy } from '@/lib/lazyWithRetry.js';
import { Routes, Route, Navigate, useLocation } from 'react-router-dom';
import { useAuth } from '@/contexts/AuthContext.jsx';
import { canAccessPath, firstAccessiblePath, hasEffectivePermission, hasModuleAccess, hasPageLicense, isCommercialTenant } from '@/lib/commercialPermissionMatrix';
import DashboardLayout from '@/components/layout/DashboardLayout.jsx';
import PaneLayout from '@/components/windows/PaneLayout.jsx';
import { IN_PANE, leaveToSignIn } from '@/lib/windows/pane';
import ModuleGate from '@/components/ModuleGate.jsx';
import NoModuleAccess from '@/components/NoModuleAccess.jsx';
import { PageGuard } from '@/components/governance/GovernanceGuards.jsx';
import GifLoader from '@/components/ui/GifLoader.jsx';
import RouteErrorBoundary from '@/components/layout/RouteErrorBoundary.jsx';
import { AnimatedOutlet as RouteAnimatedOutlet, PageTransition } from '@/components/layout/PageTransition.jsx';
import PeopleMatrixPageFrame from '@/components/people-matrix/PeopleMatrixPageFrame.jsx';

const Login = lazy(() => import('./pages/Login.jsx'));
const WebsiteHome = lazy(() => import('./pages/WebsiteHome.jsx'));
const Register = lazy(() => import('./pages/Register.jsx'));
const DesktopReturn = lazy(() => import('./pages/DesktopReturn.jsx'));
const OnboardingApply = lazy(() => import('./pages/OnboardingApply.jsx'));
const LegalPage = lazy(() => import('./pages/LegalPage.jsx'));
const ForgotPassword = lazy(() => import('./pages/ForgotPassword.jsx'));
const ForgotEmail = lazy(() => import('./pages/ForgotEmail.jsx'));
const VerifyEmail = lazy(() => import('./pages/VerifyEmail.jsx'));
const LicenseActivation = lazy(() => import('./pages/LicenseActivation.jsx'));
const ClientPortalLogin = lazy(() => import('./pages/ClientPortalLogin.jsx'));
const ClientPortalDashboard = lazy(() => import('./pages/ClientPortalDashboard.jsx'));
const Dashboard = lazy(() => import('./pages/Dashboard.jsx'));
const Tasks = lazy(() => import('./pages/Tasks.jsx'));
const TodoDashboard = lazy(() => import('./pages/TodoDashboard.jsx'));
const Attendance = lazy(() => import('./pages/Attendance.jsx'));
const Reminders = lazy(() => import('./pages/Reminders.jsx'));
const ActionCenter = lazy(() => import('./pages/ActionCenter.jsx'));
const VisitsPage = lazy(() => import('./pages/VisitsPage.jsx'));
const AIWeave = lazy(() => import('./pages/AIDocumentReader.jsx'));
const ComplianceDashboard = lazy(() => import('./pages/ComplianceDashboard.jsx'));
const CompliancePage = lazy(() => import('./pages/CompliancePage.jsx'));
const GSTReconciliation = lazy(() => import('./pages/GSTReconciliation.jsx'));
const TrademarkSphere = lazy(() => import('./pages/TrademarkSphere.jsx'));
const MISReport = lazy(() => import('./pages/MISReport.jsx'));
const SalarySlips = lazy(() => import('./pages/SalarySlips.jsx'));
const ROCSpherePage = lazy(() => import('./pages/ROCSpherePage.jsx'));
const LexDraftPage = lazy(() => import('./pages/LexDraftPage.jsx'));
const DocMaticPage = lazy(() => import('./pages/DocMaticPage.jsx'));
const DatabridgePage = lazy(() => import('./pages/Databridge.jsx'));
const ClientApprovals = lazy(() => import('./pages/ClientApprovals.jsx'));
const RecordsDashboard = lazy(() => import('./pages/RecordsDashboard.jsx'));
const PeopleMatrixDashboard = lazy(() => import('./pages/PeopleMatrixDashboard.jsx'));
const DSCRegister = lazy(() => import('./pages/DSCRegister.jsx'));
const DocumentRegister = lazy(() => import('./pages/DocumentsRegister.jsx'));
const DocumentsDepot = lazy(() => import('./pages/DocumentsDepot.jsx'));
const Clients = lazy(() => import('./pages/Clients.jsx'));
const PasswordRepository = lazy(() => import('./pages/Passvault.jsx'));
const ClientProposalsDashboard = lazy(() => import('./pages/ClientProposalsDashboard.jsx'));
const LeadsPage = lazy(() => import('./pages/Leads.jsx'));
const Quotations = lazy(() => import('./pages/Quotations.jsx'));
const DocumentChecklist = lazy(() => import('./pages/DocumentChecklist.jsx'));
const FinixDashboard = lazy(() => import('./pages/FinixDashboard.jsx'));
const Invoicing = lazy(() => import('./pages/Invoicing.jsx'));
const Purchase = lazy(() => import('./pages/Purchase.jsx'));
const BankAccounts = lazy(() => import('./pages/BankAccounts.jsx'));
const ChartOfAccounts = lazy(() => import('./pages/ChartOfAccounts.jsx'));
const JournalEntries = lazy(() => import('./pages/JournalEntries.jsx'));
const AccountingReports = lazy(() => import('./pages/AccountingReports.jsx'));
const AccountingBooks = lazy(() => import('./pages/AccountingBooks.jsx'));
const GSTPortalSync = lazy(() => import('./pages/GSTPortalSync.jsx'));
const AccountingIntegrity = lazy(() => import('./pages/AccountingIntegrity.jsx'));
const TaxRules = lazy(() => import('./pages/TaxRules.jsx'));
const ExtendedReports = lazy(() => import('./pages/ExtendedReports.jsx'));
const DueDates = lazy(() => import('./pages/DueDates.jsx'));
const ImportInvoices = lazy(() => import('./pages/ImportInvoices.jsx'));
const TaskAudit = lazy(() => import('./pages/TaskAudit.jsx'));
const Users = lazy(() => import('./pages/Users.jsx'));
const ActivityTracker = lazy(() => import('./pages/ActivityTracker.jsx'));
const ClientPortalManagerPage = lazy(() => import('./pages/ClientPortalManagerPage.jsx'));
const WhatsAppHub = lazy(() => import('./pages/WhatsAppHub.jsx'));
const Leave = lazy(() => import('./pages/governed/Leave.jsx'));
const Payroll = lazy(() => import('./pages/governed/Payroll.jsx'));
const HR = lazy(() => import('./pages/governed/HR.jsx'));
const Recruitment = lazy(() => import('./pages/governed/Recruitment.jsx'));
const Performance = lazy(() => import('./pages/governed/Performance.jsx'));
const ClientDiscussion = lazy(() => import('./pages/governed/ClientDiscussion.jsx'));
const MasterData = lazy(() => import('./pages/governed/MasterData.jsx'));
const AdminDashboard = lazy(() => import('./pages/AdminDashboard.jsx'));
const PermissionMatrix = lazy(() => import('./pages/PermissionMatrix.jsx'));
const ContactDetails = lazy(() => import('./pages/ContactDetails.jsx'));
const Departments = lazy(() => import('./pages/governed/Departments.jsx'));
const BusinessPartners = lazy(() => import('./pages/governed/BusinessPartners.jsx'));
const GeneralSettings = lazy(() => import('./pages/GeneralSettings.jsx'));
const DesktopAgentSettings = lazy(() => import('./pages/DesktopAgentSettings.jsx'));
const DataTransferPage = lazy(() => import('./pages/DataTransferPage.jsx'));
const OrganisationDriveSettings = lazy(() => import('./pages/OrganisationDriveSettings.jsx'));
const AgentPair = lazy(() => import('./pages/AgentPair.jsx'));
const BackupRestore = lazy(() => import('./pages/BackupRestore.jsx'));
const WhatsAppSettings = lazy(() => import('./pages/WhatsAppSettings.jsx'));
const EmailSettings = lazy(() => import('@/components/EmailSettings.jsx'));
const PendingApprovals = lazy(() => import('@/components/PendingApprovalsPanel.jsx'));
const MasterConsole = lazy(() => import('./pages/MasterConsole.jsx'));
const WebsiteBuilder = lazy(() => import('./pages/WebsiteBuilder.jsx'));
const SecuritySessions = lazy(() => import('./pages/SecuritySessions.jsx'));
const EngageXDashboard = lazy(() => import('./pages/EngageXDashboard.jsx'));
const EngageXWhatsAppHub = lazy(() => import('./pages/EngageXWhatsAppHubV2.jsx'));
const EngageXMailMaster = lazy(() => import('./pages/EngageXMailMaster.jsx'));
const EngageXChatPilot = lazy(() => import('./pages/EngageXChatPilot.jsx'));
const EngageXWorkBox = lazy(() => import('./pages/EngageXWorkBox.jsx'));
const MeetrixDashboard = lazy(() => import('./pages/meetrix/MeetrixDashboard.jsx'));
const MeetrixStudio = lazy(() => import('./pages/meetrix/MeetrixStudio.jsx'));
const MeetrixMeetings = lazy(() => import('./pages/meetrix/MeetrixMeetings.jsx'));
const MeetrixHistory = lazy(() => import('./pages/meetrix/MeetrixHistory.jsx'));
const MeetrixDictation = lazy(() => import('./pages/meetrix/MeetrixDictation.jsx'));
const MeetrixAsk = lazy(() => import('./pages/meetrix/MeetrixAsk.jsx'));
const MeetrixLearning = lazy(() => import('./pages/meetrix/MeetrixLearning.jsx'));
const MeetrixSettings = lazy(() => import('./pages/meetrix/MeetrixSettings.jsx'));

function AuthLoading() { return <GifLoader />; }

function peopleMatrixLanding(user) {
  const canSeePeopleMatrix = Boolean(
    user?.permissions?.can_access_people_matrix ||
    user?.permissions?.can_view_people_matrix_dashboard ||
    user?.licensed_modules?.some?.((m) => ['peoplematrix', 'people_matrix', 'hrms'].includes(String(m).toLowerCase().replace(/[-\s]/g, '_')))
  );
  return canSeePeopleMatrix ? '/people-matrix' : null;
}

function taskosphereLanding(user, isPlatformOwner) {
  if (!user) return null;
  if (isPlatformOwner) return '/dashboard';
  if (user?.role?.toLowerCase() === 'admin' && !user?.company_id) return '/dashboard';
  if (user?.permissions?.can_access_taskosphere === true) return '/dashboard';
  if (isCommercialTenant(user) && hasModuleAccess(user, 'taskosphere')) {
    const path = firstAccessiblePath(user, 'taskosphere');
    return path && path !== '/login' ? path : null;
  }
  return null;
}

function LicensedDashboardHome() {
  const { user, loading, isPlatformOwner, hasPermission } = useAuth();
  if (loading) return <AuthLoading />;
  const isInternalAdmin = user?.role?.toLowerCase() === 'admin' && !user?.company_id;
  const canAccessTaskosphere = Boolean(isPlatformOwner) || Boolean(hasPermission?.('can_access_taskosphere')) || user?.permissions?.can_access_taskosphere === true;
  // An admin who unticks "Dashboard" for someone sends them to their first page instead.
  if (isCommercialTenant(user) && user?.role?.toLowerCase() !== 'admin' && user?.permissions?.can_view_dashboard === false
      && hasPageLicense(user, 'can_view_dashboard', 'taskosphere')) {
    const first = firstAccessiblePath(user, 'taskosphere');
    return first && first !== '/dashboard' && first !== '/login' ? <Navigate to={first} replace /> : <NoModuleAccess />;
  }
  if (isInternalAdmin || canAccessTaskosphere) return <Dashboard />;

  const peopleMatrixPath = peopleMatrixLanding(user);
  const destination = taskosphereLanding(user, isPlatformOwner) || peopleMatrixPath || (isCommercialTenant(user)
    ? firstAccessiblePath(user)
    : (['/finix-dashboard', '/compliance-dashboard', '/records-dashboard', '/client-proposals-dashboard', '/people-matrix'].find((path) => {
      const flag = {
        '/finix-dashboard': 'can_access_finix',
        '/compliance-dashboard': 'can_access_compliance',
        '/records-dashboard': 'can_access_records',
        '/client-proposals-dashboard': 'can_access_proposals',
        '/people-matrix': 'can_access_people_matrix',
      }[path];
      return user?.permissions?.[flag] === true;
    }) || null));

  if (!destination || destination === '/login') return <NoModuleAccess />;
  return <Navigate to={destination} replace />;
}

// Set by /agent/pair when the user had to sign in first (see pages/AgentPair.jsx).
function takePendingAgentPairCode() {
  try {
    const code = sessionStorage.getItem('taskosphere_pending_agent_pair');
    if (code) sessionStorage.removeItem('taskosphere_pending_agent_pair');
    return code;
  } catch {
    return null;
  }
}

function ProtectedLayout() {
  const { user, loading } = useAuth();
  const location = useLocation();
  if (loading) return <AuthLoading />;
  if (!user && IN_PANE) { leaveToSignIn(); return null; }
  if (!user) return <Navigate to="/login" replace />;
  const Frame = IN_PANE ? PaneLayout : DashboardLayout;
  const pendingPair = takePendingAgentPairCode();
  if (pendingPair) return <Navigate to={`/agent/pair?code=${encodeURIComponent(pendingPair)}`} replace />;
  return (
    <Frame>
      <RouteErrorBoundary resetKey={location.pathname}>
        <Suspense fallback={<div className="w-full min-h-[42vh]"><GifLoader /></div>}>
          <RouteAnimatedOutlet />
        </Suspense>
      </RouteErrorBoundary>
    </Frame>
  );
}

function PublicOnly({ children }) {
  const { user, loading, isPlatformOwner } = useAuth();
  if (loading) return <AuthLoading />;
  if (user) {
    const pendingPair = takePendingAgentPairCode();
    if (pendingPair) return <Navigate to={`/agent/pair?code=${encodeURIComponent(pendingPair)}`} replace />;
    const destination = taskosphereLanding(user, isPlatformOwner) || peopleMatrixLanding(user) || (isCommercialTenant(user) ? firstAccessiblePath(user) : '/dashboard');
    if (destination === '/login') return <NoModuleAccess />;
    return <Navigate to={destination} replace />;
  }
  return children;
}

function AdminOnly({ children }) {
  const { user } = useAuth();
  const { pathname } = useLocation();
  if (user?.role?.toLowerCase() !== 'admin') return <Navigate to="/dashboard" replace />;
  // an Admin limited by the Super Admin opens only the Admin pages left on
  if (user.admin_limited === true && !canAccessPath(user, pathname)) return <Navigate to={firstAccessiblePath(user)} replace />;
  return children;
}

// Admin-menu pages an admin can also give to a staff member with a tick in the Permission Matrix. The server checks
// the same tick on every request behind these pages.
function AdminOrGranted({ flag, children }) {
  const { user, loading } = useAuth();
  if (loading) return <AuthLoading />;
  if (!user) return <Navigate to="/login" replace />;
  if (user.role?.toLowerCase() === 'admin' && user.admin_limited !== true) return children;
  const granted = isCommercialTenant(user) ? hasEffectivePermission(user, flag) : user.permissions?.[flag] === true;
  return granted ? children : <Navigate to="/dashboard" replace />;
}

// Organisation Email now lives in Settings → Email Accounts (admins); staff
// manage their own mailboxes in General Settings → Integrations.
function OrganisationEmailRedirect() {
  const { user, loading, isPlatformOwner } = useAuth();
  if (loading) return <AuthLoading />;
  const role = String(user?.role?.value || user?.role?.name || user?.role || '').trim().toLowerCase().replace(/[-\s]+/g, '_');
  const isAdmin = isPlatformOwner || ['admin', 'licensee_admin', 'tenant_admin'].includes(role) || role.endsWith('.admin');
  const target = isAdmin ? '/settings/email?tab=organisation' : '/settings/general?tab=integrations&section=email';
  return <Navigate to={`${target}${window.location.search ? `&${window.location.search.slice(1)}` : ''}`} replace />;
}

function SettingsAdminGate({ children }) {
  const { user, loading, isPlatformOwner } = useAuth();
  if (loading) return <AuthLoading />;
  if (!user) return <Navigate to="/login" replace />;
  const role = String(user?.role?.value || user?.role?.name || user?.role || '').trim().toLowerCase().replace(/[-\s]+/g, '_');
  const isAdmin = ['admin', 'licensee_admin', 'tenant_admin'].includes(role) || role.endsWith('.admin') || String(user?.identity_type || '').trim().toLowerCase() === 'licensee_admin';
  if (user.admin_limited === true && user.permissions?.can_manage_settings !== true) return <Navigate to="/dashboard" replace />;
  if (isPlatformOwner || isAdmin) return children;
  return <Navigate to="/dashboard" replace />;
}

function LinkedAdminPageGate({ module, page, children }) {
  const { user, isPlatformOwner } = useAuth();
  if (!user) return <Navigate to="/login" replace />;
  if (isPlatformOwner || !isCommercialTenant(user)) return children;
  const allowed = (Array.isArray(page) ? page : [page]).some((p) => Boolean(user?.permissions?.[p]));
  if (!hasModuleAccess(user, module) || !allowed) return <Navigate to={firstAccessiblePath(user)} replace />;
  return children;
}

// Activity Tracker: admins, and users their admin granted Team Activity or Reports. Licensee workspaces also need
// Taskosphere on the licence (the pages come with it).
function ActivityTrackerGate({ children }) {
  const { user, isPlatformOwner } = useAuth();
  if (!user) return <Navigate to="/login" replace />;
  if (isPlatformOwner) return children;
  if (isCommercialTenant(user)) {
    return canAccessPath(user, '/activity-tracker') ? children : <Navigate to={firstAccessiblePath(user)} replace />;
  }
  const isAdmin = String(user.role || '').toLowerCase() === 'admin';
  const granted = ['can_view_staff_activity', 'can_view_reports'].some((p) => user.permissions?.[p] === true);
  return isAdmin || granted ? children : <Navigate to="/dashboard" replace />;
}

function BackupPermission({ children }) {
  const { user } = useAuth();
  // Backup & Restore is limited to the Super Admin (licensee admin) and the Platform Owner.
  if (isSuperAdminUser(user) || isPlatformOwnerUser(user)) return children;
  return <Navigate to="/dashboard" replace />;
}

function PlatformOwnerOnly({ children }) {
  const { loading, isPlatformOwner } = useAuth();
  if (loading) return <AuthLoading />;
  if (!isPlatformOwner) return <Navigate to="/dashboard" replace />;
  return children;
}

function MeetrixGate({ children }) {
  const { user, loading, isPlatformOwner } = useAuth();
  const location = useLocation();
  if (loading) return <AuthLoading />;
  if (isPlatformOwner) return children;
  const allowed = hasModuleAccess(user, 'meetrix') && canAccessPath(user, location.pathname);
  return allowed ? children : <Navigate to={firstAccessiblePath(user, 'meetrix')} replace />;
}

function EngageXGate({ children }) {
  const { user, loading, isPlatformOwner } = useAuth();
  const location = useLocation();
  if (loading) return <AuthLoading />;
  if (isPlatformOwner) return children;
  const allowed = hasModuleAccess(user, 'engagex') && canAccessPath(user, location.pathname);
  return allowed ? children : <Navigate to={firstAccessiblePath(user, 'engagex')} replace />;
}

export default function AppRoutes() {
  return (
    <Suspense fallback={<AuthLoading />}>
      <Routes>
        <Route path="/" element={<WebsiteHome />} />
        <Route path="/website" element={<WebsiteHome />} />
        <Route path="/login" element={<PublicOnly><Login /></PublicOnly>} />
        <Route path="/register" element={<PublicOnly><Register /></PublicOnly>} />
        {/* Public onboarding application (link shared from Commercial Console → Onboarding Approval) */}
        <Route path="/onboard" element={<OnboardingApply />} />
        <Route path="/terms" element={<LegalPage page="terms" />} />
        <Route path="/privacy" element={<LegalPage page="privacy" />} />
        <Route path="/refund-policy" element={<LegalPage page="refund" />} />
        <Route path="/support" element={<LegalPage page="support" />} />
        <Route path="/forgot-password" element={<PublicOnly><ForgotPassword /></PublicOnly>} />
        <Route path="/forgot-email" element={<PublicOnly><ForgotEmail /></PublicOnly>} />
        <Route path="/desktop-return" element={<DesktopReturn />} />
        <Route path="/verify-email" element={<PageTransition><VerifyEmail /></PageTransition>} />
        <Route path="/activate-license" element={<PageTransition><LicenseActivation /></PageTransition>} />
        <Route path="/client-portal" element={<Navigate to="/client-portal/login" replace />} />
        <Route path="/client-portal/login" element={<PageTransition><ClientPortalLogin /></PageTransition>} />
        <Route path="/client-portal/dashboard" element={<PageTransition><ClientPortalDashboard /></PageTransition>} />
        {/* Opened by the Taskosphere Agent to connect a computer (one click, no login in the agent). */}
        <Route path="/agent/pair" element={<AgentPair />} />

        <Route element={<ProtectedLayout />}>
          <Route path="/dashboard" element={<LicensedDashboardHome />} />
          <Route path="/tasks" element={<ModuleGate module="taskosphere"><PageGuard module="taskosphere" page="can_view_tasks"><Tasks /></PageGuard></ModuleGate>} />
          <Route path="/todos" element={<ModuleGate module="taskosphere"><PageGuard module="taskosphere" page="can_view_todo_dashboard"><TodoDashboard /></PageGuard></ModuleGate>} />
          <Route path="/todo" element={<Navigate to="/todos" replace />} />
          <Route path="/attendance" element={<ModuleGate module="taskosphere"><PageGuard module="taskosphere" page="can_view_attendance"><Attendance /></PageGuard></ModuleGate>} />
          <Route path="/reminders" element={<ModuleGate module="taskosphere"><PageGuard module="taskosphere" page="can_view_reminders"><Reminders /></PageGuard></ModuleGate>} />
          <Route path="/action-center" element={<ModuleGate module="taskosphere"><PageGuard module="taskosphere" page="can_view_action_center"><ActionCenter /></PageGuard></ModuleGate>} />
          <Route path="/visits" element={<ModuleGate module="taskosphere"><PageGuard module="taskosphere" page="can_view_client_visits"><VisitsPage /></PageGuard></ModuleGate>} />
          <Route path="/aiweave" element={<ModuleGate module="aiweave"><PageGuard module="aiweave" page="can_view_aiweave"><AIWeave /></PageGuard></ModuleGate>} />
          <Route path="/ai-reader" element={<Navigate to="/aiweave" replace />} />
          <Route path="/client-portal-manager/*" element={<ModuleGate module="taskosphere"><PageGuard module="taskosphere" page="can_view_client_portal"><ClientPortalManagerPage /></PageGuard></ModuleGate>} />

          <Route path="/compliance-dashboard" element={<ModuleGate module="compliance"><ComplianceDashboard /></ModuleGate>} />
          <Route path="/compliance" element={<ModuleGate module="compliance"><CompliancePage /></ModuleGate>} />
          <Route path="/gst-reconciliation" element={<ModuleGate module="compliance"><GSTReconciliation /></ModuleGate>} />
          <Route path="/gst-sphere" element={<ModuleGate module="compliance"><GSTReconciliation /></ModuleGate>} />
          <Route path="/trademark-sphere" element={<ModuleGate module="compliance"><TrademarkSphere /></ModuleGate>} />
          <Route path="/mis-report" element={<ModuleGate module="compliance"><PageGuard module="compliance" page="can_view_mis_report"><MISReport /></PageGuard></ModuleGate>} />
          <Route path="/salary-slips" element={<ModuleGate module="compliance"><PageGuard module="compliance" page="can_view_salary_slips"><SalarySlips /></PageGuard></ModuleGate>} />
          <Route path="/roc-sphere" element={<ModuleGate module="compliance"><ROCSpherePage /></ModuleGate>} />
          <Route path="/lexdraft" element={<ModuleGate module="compliance"><LexDraftPage /></ModuleGate>} />
          <Route path="/docmatic" element={<ModuleGate module="compliance"><DocMaticPage /></ModuleGate>} />
          <Route path="/databridge" element={<ModuleGate module="compliance"><DatabridgePage /></ModuleGate>} />

          <Route path="/records-dashboard" element={<ModuleGate module="records"><RecordsDashboard /></ModuleGate>} />
          <Route path="/client-approvals" element={<ModuleGate module="records"><ClientApprovals /></ModuleGate>} />
          <Route path="/dsc" element={<ModuleGate module="records"><DSCRegister /></ModuleGate>} />
          <Route path="/documents" element={<ModuleGate module="records"><DocumentRegister /></ModuleGate>} />
          <Route path="/documents-depot" element={<ModuleGate module="records"><DocumentsDepot /></ModuleGate>} />
          <Route path="/clients" element={<ModuleGate module="records"><Clients /></ModuleGate>} />
          <Route path="/passwords" element={<ModuleGate module="records"><PasswordRepository /></ModuleGate>} />

          <Route path="/client-proposals-dashboard" element={<ModuleGate module="proposals"><ClientProposalsDashboard /></ModuleGate>} />
          <Route path="/leads" element={<ModuleGate module="proposals"><LeadsPage /></ModuleGate>} />
          <Route path="/quotations" element={<ModuleGate module="proposals"><Quotations /></ModuleGate>} />
          <Route path="/document-checklist" element={<ModuleGate module="proposals"><DocumentChecklist /></ModuleGate>} />

          <Route path="/finix-dashboard" element={<ModuleGate module="finix"><FinixDashboard /></ModuleGate>} />
          <Route path="/finix-ai-workspace" element={<Navigate to="/finix-dashboard" replace />} />
          <Route path="/invoicing" element={<ModuleGate module="finix"><Invoicing /></ModuleGate>} />
          <Route path="/purchase" element={<ModuleGate module="finix"><Purchase /></ModuleGate>} />
          <Route path="/bank-accounts" element={<ModuleGate module="finix"><BankAccounts /></ModuleGate>} />
          <Route path="/chart-of-accounts" element={<ModuleGate module="finix"><ChartOfAccounts /></ModuleGate>} />
          <Route path="/journal-entries" element={<ModuleGate module="finix"><JournalEntries /></ModuleGate>} />
          <Route path="/accounting-reports" element={<ModuleGate module="finix"><AccountingReports /></ModuleGate>} />
          <Route path="/accounting-books" element={<ModuleGate module="finix"><AccountingBooks /></ModuleGate>} />
          <Route path="/zero-touch-entry" element={<Navigate to="/purchase" replace />} />
          <Route path="/gst-portal-sync" element={<ModuleGate module="finix"><GSTPortalSync /></ModuleGate>} />
          <Route path="/accounting-integrity" element={<ModuleGate module="finix"><AccountingIntegrity /></ModuleGate>} />
          <Route path="/tax-rules" element={<ModuleGate module="finix"><TaxRules /></ModuleGate>} />
          <Route path="/day-book" element={<ModuleGate module="finix"><ExtendedReports /></ModuleGate>} />
          <Route path="/cash-bank-book" element={<ModuleGate module="finix"><ExtendedReports /></ModuleGate>} />
          <Route path="/cash-flow" element={<ModuleGate module="finix"><ExtendedReports /></ModuleGate>} />
          <Route path="/outstanding-report" element={<ModuleGate module="finix"><ExtendedReports /></ModuleGate>} />
          <Route path="/bank-reconciliation" element={<ModuleGate module="finix"><ExtendedReports /></ModuleGate>} />
          <Route path="/depreciation" element={<ModuleGate module="finix"><ExtendedReports /></ModuleGate>} />
          <Route path="/tds-tcs" element={<ModuleGate module="finix"><ExtendedReports /></ModuleGate>} />
          <Route path="/financial-ratios" element={<ModuleGate module="finix"><ExtendedReports /></ModuleGate>} />
          <Route path="/comparative-report" element={<ModuleGate module="finix"><ExtendedReports /></ModuleGate>} />
          <Route path="/yearly-report" element={<ModuleGate module="finix"><ExtendedReports /></ModuleGate>} />
          <Route path="/opening-balances" element={<ModuleGate module="finix"><ExtendedReports /></ModuleGate>} />
          <Route path="/accounting-audit-trail" element={<ModuleGate module="finix"><ExtendedReports /></ModuleGate>} />
          <Route path="/bulk-import" element={<ModuleGate module="finix"><ExtendedReports /></ModuleGate>} />
          <Route path="/due-dates" element={<ModuleGate module="finix"><DueDates /></ModuleGate>} />
          <Route path="/import-invoices" element={<ModuleGate module="finix"><ImportInvoices /></ModuleGate>} />

          <Route path="/people-matrix" element={<ModuleGate module="peopleMatrix"><PeopleMatrixDashboard /></ModuleGate>} />
          {/* Team Activity and Reports live together in Taskosphere → Activity Tracker */}
          <Route path="/activity-tracker" element={<ActivityTrackerGate><ActivityTracker /></ActivityTrackerGate>} />
          <Route path="/reports" element={<Navigate to="/activity-tracker?tab=reports" replace />} />
          <Route path="/task-audit" element={<AdminOnly><LinkedAdminPageGate module="taskosphere" page="can_view_audit_logs"><TaskAudit /></LinkedAdminPageGate></AdminOnly>} />
          <Route path="/users" element={<AdminOrGranted flag="can_view_user_page"><PeopleMatrixPageFrame page="users"><Users /></PeopleMatrixPageFrame></AdminOrGranted>} />
          <Route path="/staff-activity" element={<Navigate to="/activity-tracker?tab=team" replace />} />
          <Route path="/whatsapp-hub" element={<AdminOrGranted flag="can_access_whatsapp_hub"><LinkedAdminPageGate module="records" page="can_access_whatsapp_hub"><WhatsAppHub /></LinkedAdminPageGate></AdminOrGranted>} />
          <Route path="/leave" element={<ModuleGate module="peopleMatrix"><PageGuard module="people_matrix" page="can_view_leave"><PeopleMatrixPageFrame page="leave"><Leave /></PeopleMatrixPageFrame></PageGuard></ModuleGate>} />
          <Route path="/payroll" element={<ModuleGate module="peopleMatrix"><PageGuard module="people_matrix" page="can_view_payroll"><PeopleMatrixPageFrame page="payroll"><Payroll /></PeopleMatrixPageFrame></PageGuard></ModuleGate>} />
          <Route path="/hr" element={<ModuleGate module="peopleMatrix"><PageGuard module="people_matrix" page="can_view_hr"><PeopleMatrixPageFrame page="hr"><HR /></PeopleMatrixPageFrame></PageGuard></ModuleGate>} />
          <Route path="/recruitment" element={<ModuleGate module="peopleMatrix"><PageGuard module="people_matrix" page="can_view_recruitment"><Recruitment /></PageGuard></ModuleGate>} />
          <Route path="/performance" element={<ModuleGate module="peopleMatrix"><PageGuard module="people_matrix" page="can_view_performance"><Performance /></PageGuard></ModuleGate>} />
          <Route path="/client-discussion" element={<ModuleGate module="proposals"><PageGuard module="proposals" page="can_view_client_discussion"><ClientDiscussion /></PageGuard></ModuleGate>} />

          <Route path="/engagex" element={<EngageXGate><EngageXDashboard /></EngageXGate>} />
          <Route path="/engagex/whatsapp" element={<EngageXGate><EngageXWhatsAppHub /></EngageXGate>} />
          <Route path="/engagex/mailmaster" element={<EngageXGate><EngageXMailMaster /></EngageXGate>} />
          <Route path="/engagex/chatpilot" element={<EngageXGate><EngageXChatPilot /></EngageXGate>} />
          <Route path="/engagex/workbox" element={<EngageXGate><EngageXWorkBox /></EngageXGate>} />
          <Route path="/meetrix" element={<MeetrixGate><MeetrixDashboard /></MeetrixGate>} />
          <Route path="/meetrix/studio" element={<MeetrixGate><MeetrixStudio /></MeetrixGate>} />
          <Route path="/meetrix/meetings" element={<MeetrixGate><MeetrixMeetings /></MeetrixGate>} />
          <Route path="/meetrix/history" element={<MeetrixGate><MeetrixHistory /></MeetrixGate>} />
          <Route path="/meetrix/dictation" element={<MeetrixGate><MeetrixDictation /></MeetrixGate>} />
          <Route path="/meetrix/ask" element={<MeetrixGate><MeetrixAsk /></MeetrixGate>} />
          <Route path="/meetrix/learning" element={<MeetrixGate><MeetrixLearning /></MeetrixGate>} />
          <Route path="/meetrix/settings" element={<MeetrixGate><MeetrixSettings /></MeetrixGate>} />

          <Route path="/admin-dashboard" element={<AdminOnly><AdminDashboard /></AdminOnly>} />
          <Route path="/permission-matrix" element={<AdminOnly><PermissionMatrix /></AdminOnly>} />
          <Route path="/master-data" element={<AdminOnly><PageGuard module="admin" page="can_view_master_data"><MasterData /></PageGuard></AdminOnly>} />
          <Route path="/admin/users" element={<AdminOnly><PeopleMatrixPageFrame page="users"><Users /></PeopleMatrixPageFrame></AdminOnly>} />
          <Route path="/roles" element={<Navigate to="/permission-matrix?tab=roles" replace />} />
          <Route path="/contact-details" element={<AdminOrGranted flag="can_view_contact_details"><ContactDetails /></AdminOrGranted>} />
          <Route path="/departments" element={<AdminOrGranted flag="can_view_departments"><Departments /></AdminOrGranted>} />
          <Route path="/admin/business-partners" element={<AdminOrGranted flag="can_view_business_partners"><BusinessPartners /></AdminOrGranted>} />
          <Route path="/master-console" element={<PlatformOwnerOnly><MasterConsole /></PlatformOwnerOnly>} />
          <Route path="/master-console/website" element={<PlatformOwnerOnly><WebsiteBuilder /></PlatformOwnerOnly>} />
          <Route path="/website-studio" element={<PlatformOwnerOnly><WebsiteBuilder /></PlatformOwnerOnly>} />
          <Route path="/website-builder" element={<PlatformOwnerOnly><WebsiteBuilder /></PlatformOwnerOnly>} />
          <Route path="/security/sessions" element={<SecuritySessions />} />
          <Route path="/settings" element={<Navigate to="/settings/general" replace />} />
          <Route path="/settings/general" element={<GeneralSettings />} />
          <Route path="/settings/desktop-agent" element={<DesktopAgentSettings />} />
          <Route path="/settings/data-transfer" element={<DataTransferPage />} />
          <Route path="/settings/google-drive" element={<OrganisationDriveSettings />} />
          <Route path="/settings/organisation-email" element={<OrganisationEmailRedirect />} />
          <Route path="/admin/backup-restore" element={<AdminOnly><BackupPermission><BackupRestore /></BackupPermission></AdminOnly>} />
          <Route path="/settings/backup" element={<Navigate to="/admin/backup-restore" replace />} />
          <Route path="/settings/email" element={<SettingsAdminGate><EmailSettings /></SettingsAdminGate>} />
          <Route path="/settings/whatsapp" element={<SettingsAdminGate><WhatsAppSettings /></SettingsAdminGate>} />
          <Route path="/settings/automation" element={<Navigate to="/settings/whatsapp" replace />} />
          <Route path="/automation/approvals" element={<AdminOrGranted flag="can_view_automation_approvals"><LinkedAdminPageGate module="records" page="can_view_automation_approvals"><PendingApprovals /></LinkedAdminPageGate></AdminOrGranted>} />
        </Route>
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </Suspense>
  );
}
