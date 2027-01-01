import UserAvatar from '@/components/UserAvatar';
import { shownIdentity, IDENTITY, isSuperAdminUser, isPlatformOwnerUser } from '@/lib/userIdentity';
import React, { useState, useEffect, useCallback, useMemo, useRef } from 'react';
import { Link, useNavigate, useLocation } from 'react-router-dom';
import { watchBanner } from '@/lib/bannerStandard';
import '@/tasks-action-bar.css';
import { useAuth } from '@/contexts/AuthContext.jsx';
import { useActivityTracker } from '@/hooks/useActivityTracker';
import { canAccessPath, hasEffectivePermission, hasModuleAccess, isCommercialTenant } from '@/lib/commercialPermissionMatrix';
import { Inbox,
  LayoutDashboard, CheckSquare, FileText, Clock, BarChart3,
  Users, LogOut, Menu, Activity, ChevronDown,
  PanelLeftClose, PanelLeftOpen, Target, Sun, Moon, MapPin,
  Settings, Mail, Receipt, X, KeyRound, BrainCircuit, Monitor,
  CreditCard, Fingerprint, Bell, Shield, ShieldCheck, ArrowLeftRight, MessageCircle,
  Building2, Zap, Briefcase, ShoppingBag, Landmark, Waypoints, BookOpen, NotebookPen,
  ScanLine, Lock, Search, Loader2,
  Wallet, CalendarOff, UserPlus, Cake,
  Database, FolderOpen, MessagesSquare, FileBarChart2, Phone,
  Crown, Globe, Megaphone, Send, MailPlus, Bot, HardDrive, Mic, History, Keyboard, GraduationCap, Settings2, MessageSquare,
  Layers, Award, FileSpreadsheet, FileSearch, Handshake,
  Check, RotateCcw, GripVertical, ArrowUpDown, FileCheck,
  ScrollText, Files, Columns2,
} from 'lucide-react';
import { Button } from '@/components/ui/button';
import NotificationBell from './NotificationBell';
import DesktopAppButtons from './DesktopAppButtons';
import AICopilotDrawer from './AICopilotDrawer';
import SwitchAccountDialog from '@/components/SwitchAccountDialog';
import CampaignDock from '@/components/engagex/CampaignDock';
import MeetrixConsent from '@/components/meetrix/MeetrixConsent';
import ModuleTabCustomizer from './ModuleTabCustomizer';
import { applyTabOrder, moveTab, useModuleTabPrefs } from '@/lib/moduleTabPrefs';
import { useSidebarOrder } from '@/lib/sidebarOrderPrefs';
import GifLoader from '@/components/ui/GifLoader.jsx';
import { toast } from 'sonner';
import { motion, AnimatePresence } from 'framer-motion';
import api from '@/lib/api';
import DesktopAppGate from '@/components/DesktopAppGate';
import AgentUpdatePopup from '@/components/AgentUpdatePopup';
import WorkWindows from '@/components/windows/WorkWindows.jsx';
import WindowsGuide from '@/components/windows/WindowsGuide.jsx';
import ModulePeek, { useModulePeek } from '@/components/windows/ModulePeek.jsx';
import { appMoved, forFrame, forgetWindows, livePath, nativeId, openInLive, setUp, showMenu, useWindows } from '@/lib/windows/store';
import { forgetTyping } from '@/lib/windows/pane';

const COLORS = { deepBlue: '#0D3B66', mediumBlue: '#1F6FB2', lightBlue: '#E0F2FE', emeraldGreen: '#1FAF5A', lightGreen: '#5CCB5F', sidebarBg: '#0D3B66', sidebarBgSoft: '#0A2E52', sidebarBorder: 'rgba(255,255,255,0.08)', sidebarActive: '#2B8CD1' };
const isDesktopNow = () => typeof window !== 'undefined' && window.innerWidth >= 1024;
const SIDEBAR_EXPANDED = 280, SIDEBAR_COLLAPSED = 80, HEADER_H = 64, SECTION_BAR_H = 40;
const TOTAL_HEADER_H = HEADER_H + SECTION_BAR_H;
const NAV_GROUPS = [
  { id: 'core', items: [
    { path: '/dashboard', icon: LayoutDashboard, label: 'Dashboard', permission: 'can_view_dashboard' }, { path: '/tasks', icon: CheckSquare, label: 'Tasks', permission: 'can_view_tasks' }, { path: '/todos', icon: CheckSquare, label: 'To Do', permission: 'can_view_todo_dashboard' }, { path: '/attendance', icon: Clock, label: 'Attendance', permission: 'can_view_attendance' }, { path: '/reminders', icon: Bell, label: 'Reminders', permission: 'can_view_reminders' }, { path: '/action-center', icon: Zap, label: 'Action Center', permission: 'can_view_action_center' }, { path: '/visits', icon: MapPin, label: 'Client Visits', permission: 'can_view_client_visits' }, { path: '/client-portal-manager', icon: Building2, label: 'Client Portal', permission: 'can_view_client_portal' }, { path: '/activity-tracker', icon: Activity, label: 'Activity Tracker', permission: ['can_view_staff_activity', 'can_view_reports'] },
  ]},
  { id: 'compliance', dividerLabel: 'CompliGenie', items: [
    { path: '/compliance-dashboard', icon: LayoutDashboard, label: 'Compliance Dashboard', permission: 'can_view_compliance_dashboard' }, { path: '/compliance', icon: ShieldCheck, label: 'Compliance Tracker', permission: 'can_view_compliance' }, { path: '/gst-reconciliation', icon: ArrowLeftRight, label: 'GST Sphere', permission: 'can_view_gst_reconciliation' }, { path: '/trademark-sphere', icon: Shield, label: 'Trademark Sphere', permission: 'can_view_trademark_sphere' }, { path: '/roc-sphere', icon: Landmark, label: 'ROC Sphere', permission: 'can_view_roc_sphere' }, { path: '/lexdraft', icon: ScrollText, label: 'LexDraft', permission: 'can_view_lexdraft', badge: 'NEW' }, { path: '/docmatic', icon: Files, label: 'DocMatic', permission: 'can_view_docmatic', badge: 'NEW' }, { path: '/databridge', icon: Waypoints, label: 'Databridge', permission: 'can_view_databridge', badge: 'NEW' }, { path: '/mis-report', icon: FileBarChart2, label: 'MIS Report', permission: 'can_view_mis_report' }, { path: '/salary-slips', icon: Receipt, label: 'Salary Slip Generator', permission: 'can_view_salary_slips' },
  ]},
  { id: 'records', dividerLabel: 'ClientSync', items: [
    { path: '/records-dashboard', icon: LayoutDashboard, label: 'ClientSync Dashboard', permission: 'can_view_records_dashboard' }, { path: '/dsc', icon: FileText, label: 'DSC Register', permission: 'can_view_all_dsc' }, { path: '/documents', icon: FileText, label: 'Document Register', permission: 'can_view_documents' }, { path: '/documents-depot', icon: FileSearch, label: 'Documents Depot', permission: 'can_view_documents_depot' }, { path: '/clients', icon: Users, label: 'Clients', permission: 'can_view_clients_page' }, { path: '/passwords', icon: KeyRound, label: 'Password Vault', permission: 'can_view_passwords' }, { path: '/client-approvals', icon: UserPlus, label: 'Client Approvals', permission: 'can_view_client_approvals' },
  ]},
  { id: 'proposals', dividerLabel: 'LeadSense', items: [
    { path: '/client-proposals-dashboard', icon: LayoutDashboard, label: 'Client Proposals Dashboard', permission: 'can_view_proposals_dashboard' }, { path: '/leads', icon: Target, label: 'Lead Management', permission: 'can_view_all_leads' }, { path: '/quotations', icon: Receipt, label: 'Quotations', permission: 'can_view_quotations' }, { path: '/document-checklist', icon: FileCheck, label: 'Document Checklist', permission: 'can_view_document_checklist' }, { path: '/client-discussion', icon: MessagesSquare, label: 'Client Discussion', permission: 'can_view_client_discussion' },
  ]},
  { id: 'accounts', dividerLabel: 'Accounts', items: [
    { path: '/finix-dashboard', icon: LayoutDashboard, label: 'Finix Dashboard', permission: 'can_view_finix_dashboard' },
    { path: '/invoicing', icon: CreditCard, label: 'Sales', permission: 'can_view_sale' },
    { path: '/purchase', icon: ShoppingBag, label: 'Purchase', permission: 'can_view_purchase' },
    { path: '/bank-accounts', icon: Landmark, label: 'Bank Accounts', permission: 'can_view_bank' },
    { path: '/journal-entries', icon: NotebookPen, label: 'Journal Entries', permission: ['can_view_journal_entries', 'can_post_journal_entries'] },
    { path: '/accounting-reports', icon: BarChart3, label: 'Accounting Reports', permission: 'can_view_accounting_reports' },
    { path: '/accounting-books', icon: NotebookPen, label: 'Books & Vouchers', permission: 'can_view_accounting_books' },
    { path: '/day-book', icon: BarChart3, label: 'Extended Accounts Reports', permission: 'can_view_extended_accounts_reports' },
    { path: '/gst-portal-sync', icon: Landmark, label: 'Live GST Portal Sync', permission: 'can_view_gst_portal_sync' },
    { path: '/accounting-integrity', icon: Lock, label: 'Accounting Integrity', permission: 'can_view_accounting_integrity' },
    { path: '/tax-rules', icon: Lock, label: 'Tax Rules & Law Updates', permission: 'can_view_tax_rules' },
    { path: '/chart-of-accounts', icon: BookOpen, label: 'Charts of Accounts', permission: ['can_view_chart_of_accounts', 'can_manage_chart_of_accounts'] },
  ]},
  { id: 'aiweave', dividerLabel: 'AIWeave', items: [
    { path: '/aiweave', icon: BrainCircuit, label: 'AIWeave', permission: 'can_view_aiweave' },
  ]},
  { id: 'engagex', dividerLabel: 'EngageX', items: [
    { path: '/engagex', icon: Megaphone, label: 'EngageX Dashboard', permission: 'can_view_engagex_dashboard', exact: true },
    { path: '/engagex/whatsapp', icon: Send, label: 'WhatsApp Hub', permission: 'can_view_engagex_whatsapp' },
    { path: '/engagex/chatpilot', icon: Bot, label: 'ChatPilot', permission: 'can_view_chatpilot' },
    { path: '/engagex/workbox', icon: Inbox, label: 'WorkBox', permission: 'can_view_workbox' },
    { path: '/engagex/mailmaster', icon: MailPlus, label: 'MailMaster', permission: 'can_view_engagex_mailmaster' },
  ]},
  { id: 'meetrix', dividerLabel: 'Meetrix', items: [
    { path: '/meetrix', icon: LayoutDashboard, label: 'Dashboard', permission: 'can_view_meetrix', exact: true },
    { path: '/meetrix/studio', icon: Mic, label: 'Live Studio', permission: 'can_view_meetrix_studio' },
    { path: '/meetrix/meetings', icon: FileText, label: 'Meetings & Minutes', permission: 'can_view_meetrix_meetings' },
    { path: '/meetrix/history', icon: History, label: 'History', permission: 'can_view_meetrix_history' },
    { path: '/meetrix/dictation', icon: Keyboard, label: 'Voice Notes & Dictation', permission: 'can_view_meetrix_dictation' },
    { path: '/meetrix/ask', icon: MessageSquare, label: 'Ask Meetrix', permission: 'can_view_meetrix_ask' },
    { path: '/meetrix/learning', icon: GraduationCap, label: 'Learning & Vocabulary', permission: 'can_view_meetrix_learning' },
    { path: '/meetrix/settings', icon: Settings2, label: 'Meetrix Settings', permission: 'can_view_meetrix_settings' },
  ]},
  { id: 'people-matrix', dividerLabel: 'People Matrix', items: [
    { path: '/people-matrix', icon: LayoutDashboard, label: 'People Matrix Dashboard', permission: 'can_view_people_matrix_dashboard' }, { path: '/users', icon: Users, label: 'Users', permission: 'can_view_user_page' }, { path: '/leave', icon: CalendarOff, label: 'Leave', permission: 'can_view_leave' }, { path: '/payroll', icon: Wallet, label: 'Payroll', permission: 'can_view_payroll' }, { path: '/hr', icon: Briefcase, label: 'HR', permission: 'can_view_hr' }, { path: '/recruitment', icon: UserPlus, label: 'Recruitment', permission: 'can_view_recruitment' }, { path: '/performance', icon: Award, label: 'Performance', permission: 'can_view_performance' },
  ]},
  { id: 'admin', dividerLabel: 'Admin', items: [
    { path: '/admin-dashboard', icon: LayoutDashboard, label: 'Admin Dashboard', adminOnly: true }, { path: '/admin/backup-restore', icon: Database, label: 'Backup & Restore', adminOnly: true }, { path: '/permission-matrix', icon: ShieldCheck, label: 'Permission Matrix', adminOnly: true }, { path: '/task-audit', icon: Activity, label: 'Audit Logs', adminOnly: true, relatedModule: 'taskosphere' }, { path: '/master-data', icon: Database, label: 'Master Data', adminOnly: true }, { path: '/admin/users', icon: Users, label: 'Users', adminOnly: true }, { path: '/departments', icon: Layers, label: 'Departments', adminOnly: true, grant: 'can_view_departments' }, { path: '/admin/business-partners', icon: Handshake, label: 'Business Partners', adminOnly: true, grant: 'can_view_business_partners' }, { path: '/contact-details', icon: Phone, label: 'Contact Details', adminOnly: true, grant: 'can_view_contact_details' }, { path: '/whatsapp-hub', icon: MessageCircle, label: 'Unified Inbox', adminOnly: true, relatedModule: 'records', grant: 'can_access_whatsapp_hub' }, { path: '/automation/approvals', icon: Cake, label: 'Automation Approvals', adminOnly: true, relatedModule: 'records', grant: 'can_view_automation_approvals' },
  ]},
  { id: 'settings', dividerLabel: 'Settings', items: [
    { path: '/settings/email', icon: Mail, label: 'Email Accounts' }, { path: '/settings/google-drive', icon: HardDrive, label: 'Google Drive' }, { path: '/settings/general', icon: Settings, label: 'General Settings' }, { path: '/settings/desktop-agent', icon: Monitor, label: 'Desktop Agent' }, { path: '/settings/data-transfer', icon: FileSpreadsheet, label: 'Data Export & Import' }, { path: '/settings/whatsapp', icon: MessageCircle, label: 'Message Automation' },
  ]},
];
// Backup & Restore belongs exclusively to Admin, never to Settings.
// Keep this explicit guard so stale/merged navigation entries cannot reappear in Settings.
const settingsNavigationGroup = NAV_GROUPS.find((group) => group.id === 'settings');
if (settingsNavigationGroup) {
  settingsNavigationGroup.items = settingsNavigationGroup.items.filter(
    (item) => item.path !== '/settings/backup' && item.path !== '/admin/backup-restore' && item.label !== 'Backup & Restore',
  );
}
// Hard invariant: a nav path can only ever exist once per group. Earlier code only had a
// *comment* claiming this was protected — no code actually enforced it, which is exactly why
// "Backup & Restore" (and potentially any other item) could render twice in the sidebar if it
// ever ended up duplicated (stale cached bundle, merge artifact, future edit, etc.). This runs
// once at module load and actually removes any repeat before the sidebar ever renders.
NAV_GROUPS.forEach((group) => {
  const seenPaths = new Set();
  group.items = group.items.filter((item) => {
    if (seenPaths.has(item.path)) {
      if (typeof console !== 'undefined') console.warn(`[DashboardLayout] Duplicate nav item removed for path "${item.path}" in group "${group.id}". Check NAV_GROUPS for a repeated entry.`);
      return false;
    }
    seenPaths.add(item.path);
    return true;
  });
});
const SECTION_META = {
  core: { label: 'Taskosphere', icon: LayoutDashboard, landingPath: '/dashboard', color: '#2563EB', colorDark: '#60A5FA', bgLight: '#EFF6FF', bgDark: 'rgba(37, 99, 235, 0.22)', textLight: '#1D4ED8', textDark: '#93C5FD', borderLight: '#2563EB', borderDark: '#60A5FA', tagline: 'Tasks, Reminders & Operations' },
  accounts: { label: 'Finix', icon: Landmark, landingPath: '/finix-dashboard', color: '#0A67D9', colorDark: '#60A5FA', bgLight: '#F0F7FF', bgDark: 'rgba(10, 103, 217, 0.22)', textLight: '#0A5EA2', textDark: '#93C5FD', borderLight: '#0A67D9', borderDark: '#60A5FA', tagline: 'AI-Powered Accounting, GST & TDS' },
  aiweave: { label: 'AIWeave', icon: BrainCircuit, landingPath: '/aiweave', color: '#9333EA', colorDark: '#C084FC', bgLight: '#FAF5FF', bgDark: 'rgba(147, 51, 234, 0.22)', textLight: '#7E22CE', textDark: '#D8B4FE', borderLight: '#9333EA', borderDark: '#C084FC', tagline: 'AI Document Intelligence' },
  compliance: { label: 'CompliGenie', icon: ShieldCheck, landingPath: '/compliance-dashboard', color: '#059669', colorDark: '#34D399', bgLight: '#ECFDF5', bgDark: 'rgba(5, 150, 105, 0.22)', textLight: '#047857', textDark: '#6EE7B7', borderLight: '#059669', borderDark: '#34D399', tagline: 'GST, ROC, Trademark & Tax' },
  records: { label: 'ClientSync', icon: FolderOpen, landingPath: '/records-dashboard', color: '#0369A1', colorDark: '#38BDF8', bgLight: '#F0F9FF', bgDark: 'rgba(3, 105, 161, 0.22)', textLight: '#075985', textDark: '#7DD3FC', borderLight: '#0369A1', borderDark: '#38BDF8', tagline: 'Document Vault & Client Master' },
  proposals: { label: 'LeadSense', icon: Target, landingPath: '/client-proposals-dashboard', color: '#0891B2', colorDark: '#22D3EE', bgLight: '#ECFEFF', bgDark: 'rgba(8, 145, 178, 0.22)', textLight: '#0E7490', textDark: '#67E8F9', borderLight: '#0891B2', borderDark: '#22D3EE', tagline: 'Leads, Quotations & Sales Pipeline' },
  'people-matrix': { label: 'People Matrix', icon: Fingerprint, landingPath: '/people-matrix', color: '#4338CA', colorDark: '#818CF8', bgLight: '#EEF2FF', bgDark: 'rgba(67, 56, 202, 0.22)', textLight: '#3730A3', textDark: '#A5B4FC', borderLight: '#4338CA', borderDark: '#818CF8', tagline: 'HR, Payroll, Leave & Attendance' },
  meetrix: { label: 'Meetrix', icon: Mic, landingPath: '/meetrix', color: '#DB2777', colorDark: '#F472B6', bgLight: '#FDF2F8', bgDark: 'rgba(219, 39, 119, 0.22)', textLight: '#BE185D', textDark: '#FBCFE8', borderLight: '#DB2777', borderDark: '#F472B6', tagline: 'Every Meeting. Every Insight. Every Action.' },
  engagex: { label: 'EngageX', icon: Megaphone, landingPath: '/engagex', color: '#0E9F8A', colorDark: '#2DD4BF', bgLight: '#ECFDF8', bgDark: 'rgba(14, 159, 138, 0.22)', textLight: '#0F766E', textDark: '#5EEAD4', borderLight: '#0E9F8A', borderDark: '#2DD4BF', tagline: 'WhatsApp & Email Campaigns' },
  admin: { label: 'Admin', icon: Shield, landingPath: '/admin-dashboard', color: '#475569', colorDark: '#94A3B8', bgLight: '#F1F5F9', bgDark: 'rgba(148, 163, 184, 0.2)', textLight: '#0F172A', textDark: '#F8FAFC', borderLight: '#475569', borderDark: '#94A3B8', tagline: 'Master Administration & Governance' },
  settings: { label: 'Settings', icon: Settings, landingPath: '/settings/general', color: '#64748B', colorDark: '#94A3B8', bgLight: '#F1F5F9', bgDark: 'rgba(148, 163, 184, 0.2)', textLight: '#334155', textDark: '#F8FAFC', borderLight: '#64748B', borderDark: '#94A3B8', tagline: 'General Settings & Accounts' },
};
// Header brand block: every module shows its own logo (light / dark / collapsed-sidebar variants).
// Keep this map in sync with MODULE_BRANDING in module-branding.js.
//  * darkInvert = (expanded logo, dark mode) the logo file is dark-on-white with no dark variant, so it is colour-inverted
//                 and blended into the dark canvas: no white box behind it, the wordmark turns light.
//  * iconInvert = same, for the collapsed-sidebar icon (the CompliGenie icon is already transparent and reads fine as-is).
//  * flatLight  = the light logo's own background already equals the page colour (#F4F6FA), so it is drawn as-is;
//                 every other light logo has a near-white background that is multiplied into the page colour.
//  * crop       = LeadSense / People Matrix only ship a full wordmark, so the collapsed sidebar shows just the icon
//                 part of it (fractions of the image: x, y, w, h and the natural size nw x nh).
// Admin and Settings are utility workspaces rather than product modules.
// Their own text wordmarks prevent Taskosphere branding from implying the wrong area.
const TASKOSPHERE_BRAND = { label: 'Taskosphere', landing: '/dashboard', light: '/logo-lite.png', dark: '/logo-dark.png', icon: '/icon-mark.png', darkInvert: false, iconInvert: true, flatLight: false };
const CLIENTSYNC_BRAND = { label: 'ClientSync', landing: '/records-dashboard', light: '/clientsync-logo-light.webp', dark: '/clientsync-logo-dark.webp', icon: '/clientsync-icon-light.png', iconDark: '/clientsync-icon-dark.png', darkInvert: false, iconInvert: false, flatLight: true, transparent: true };
const SECTION_BRANDING = {
  core: TASKOSPHERE_BRAND,
  // ClientSync ships a real light + dark logo (transparent PNGs), so no colour-invert and no blend plate is needed.
  records: CLIENTSYNC_BRAND,
  admin: { label: 'Admin', landing: '/admin-dashboard', wordmark: true, icon: Shield },
  settings: { label: 'Setting', landing: '/settings/general', wordmark: true, icon: Settings },
  accounts: { label: 'Finix', landing: '/finix-dashboard', light: '/finix-logo.webp', dark: '/finix-logo.webp', icon: '/finix-icon.webp', darkInvert: true, iconInvert: true, flatLight: false },
  aiweave: { label: 'AIWeave', landing: '/aiweave', light: '/aiweave-logo-lite.png', dark: '/aiweave-logo-dark.png', icon: '/aiweave-icon.png', darkInvert: false, iconInvert: false, flatLight: true, transparent: true },
  // Official EngageX artwork (transparent PNGs in frontend/public/engagex/).
  meetrix: { label: 'Meetrix', landing: '/meetrix', light: '/meetrix/meetrix-logo.webp', dark: '/meetrix/meetrix-logo-light.webp', icon: '/meetrix/meetrix-icon.png', darkInvert: false, iconInvert: false, flatLight: true, transparent: false },
  engagex: { label: 'EngageX', landing: '/engagex', light: '/engagex/engagex-logo-light.png', dark: '/engagex/engagex-logo-dark.png', icon: '/engagex/engagex-icon.png', darkInvert: false, iconInvert: false, flatLight: true, transparent: true },
  compliance: { label: 'CompliGenie', landing: '/compliance-dashboard', light: '/compligenie-logo.webp', dark: '/compligenie-logo.webp', icon: '/compligenie-icon.svg', darkInvert: true, iconInvert: false, flatLight: false },
  proposals: { label: 'LeadSense', landing: '/client-proposals-dashboard', light: '/leadsense-logo.webp', dark: '/leadsense-logo.webp', icon: '/leadsense-logo.webp', darkInvert: true, iconInvert: true, flatLight: false, crop: { nw: 2048, nh: 682, x: 0.04, y: 0.16, w: 0.34, h: 0.71 } },
  'people-matrix': { label: 'People Matrix', landing: '/people-matrix', light: '/people-matrix-logo.webp', dark: '/people-matrix-logo.webp', icon: '/people-matrix-logo.webp', darkInvert: true, iconInvert: true, flatLight: false, crop: { nw: 1774, nh: 887, x: 0.07, y: 0.16, w: 0.325, h: 0.65 } },
};
const BRAND_INVERT_FILTER = 'invert(1) hue-rotate(180deg) brightness(1.25) saturate(1.15)';
// Background-size / position that fit the `crop` region of a logo inside a square box.
const brandCropStyle = (crop, box) => { const fit = box - 6, s = Math.min(fit / (crop.w * crop.nw), fit / (crop.h * crop.nh)); return { width: crop.w * crop.nw * s, height: crop.h * crop.nh * s, backgroundSize: `${crop.nw * s}px ${crop.nh * s}px`, backgroundPosition: `${-crop.x * crop.nw * s}px ${-crop.y * crop.nh * s}px` }; };
const SECTION_ORDER = ['core', 'accounts', 'aiweave', 'compliance', 'records', 'proposals', 'engagex', 'meetrix', 'people-matrix', 'admin', 'settings'];
const GROUP_MODULE_FLAG = { core: 'can_access_taskosphere', accounts: 'can_access_finix', aiweave: 'can_access_aiweave', compliance: 'can_access_compliance', records: 'can_access_records', proposals: 'can_access_proposals', 'people-matrix': 'can_access_people_matrix', engagex: 'can_access_engagex', meetrix: 'can_access_meetrix' };
const ITEM_GROUP_ID = new Map(); NAV_GROUPS.forEach((group) => group.items.forEach((item) => ITEM_GROUP_ID.set(item.path, group.id)));
const COMMERCIAL_PAGE_FLAGS_BY_PATH = { '/dashboard': 'can_view_dashboard', '/tasks': 'can_view_tasks', '/todos': 'can_view_todo_dashboard', '/attendance': 'can_view_attendance', '/reminders': 'can_view_reminders', '/action-center': 'can_view_action_center', '/visits': 'can_view_client_visits', '/aiweave': 'can_view_aiweave', '/client-portal-manager': 'can_view_client_portal', '/compliance-dashboard': 'can_view_compliance_dashboard', '/compliance': 'can_view_compliance', '/gst-reconciliation': 'can_view_gst_reconciliation', '/gst-sphere': 'can_view_gst_reconciliation', '/trademark-sphere': 'can_view_trademark_sphere', '/roc-sphere': 'can_view_roc_sphere', '/lexdraft': 'can_view_lexdraft', '/docmatic': 'can_view_docmatic', '/databridge': 'can_view_databridge', '/mis-report': 'can_view_mis_report', '/salary-slips': 'can_view_salary_slips', '/records-dashboard': 'can_view_records_dashboard', '/dsc': 'can_view_all_dsc', '/documents': 'can_view_documents', '/documents-depot': 'can_view_documents_depot', '/clients': 'can_view_clients_page', '/client-approvals': 'can_view_client_approvals', '/client-proposals-dashboard': 'can_view_proposals_dashboard', '/leads': 'can_view_all_leads', '/quotations': 'can_view_quotations', '/document-checklist': 'can_view_document_checklist', '/client-discussion': 'can_view_client_discussion', '/finix-dashboard': 'can_view_finix_dashboard', '/invoicing': 'can_view_sale', '/purchase': 'can_view_purchase', '/bank-accounts': 'can_view_bank', '/journal-entries': 'can_view_journal_entries', '/chart-of-accounts': 'can_view_chart_of_accounts', '/accounting-books': 'can_view_accounting_books', '/tax-rules': 'can_view_tax_rules', '/people-matrix': 'can_view_people_matrix_dashboard', '/users': 'can_view_user_page', '/leave': 'can_view_leave', '/payroll': 'can_view_payroll', '/hr': 'can_view_hr', '/recruitment': 'can_view_recruitment', '/performance': 'can_view_performance', '/engagex': 'can_view_engagex_dashboard', '/engagex/whatsapp': 'can_view_engagex_whatsapp', '/engagex/chatpilot': 'can_view_chatpilot', '/engagex/workbox': 'can_view_workbox', '/engagex/mailmaster': 'can_view_engagex_mailmaster', '/meetrix': 'can_view_meetrix', '/meetrix/studio': 'can_view_meetrix_studio', '/meetrix/meetings': 'can_view_meetrix_meetings', '/meetrix/history': 'can_view_meetrix_history', '/meetrix/dictation': 'can_view_meetrix_dictation', '/meetrix/ask': 'can_view_meetrix_ask', '/meetrix/learning': 'can_view_meetrix_learning', '/meetrix/settings': 'can_view_meetrix_settings' };
const COMMERCIAL_UNLICENSED_LEGACY_FINIX_PATHS = new Set(['/accounting-reports', '/day-book', '/gst-portal-sync', '/accounting-integrity', '/zero-touch-entry', '/cash-bank-book', '/cash-flow', '/outstanding-report', '/bank-reconciliation', '/depreciation', '/tds-tcs', '/financial-ratios', '/comparative-report', '/yearly-report', '/opening-balances', '/accounting-audit-trail', '/bulk-import', '/due-dates', '/import-invoices']);
const RIGHT_ALIGNED_SECTIONS = ['admin', 'settings']; const LEFT_SECTIONS = SECTION_ORDER.filter((id) => !RIGHT_ALIGNED_SECTIONS.includes(id)); const RIGHT_SECTIONS = SECTION_ORDER.filter((id) => RIGHT_ALIGNED_SECTIONS.includes(id));
const EXTRA_SECTION_PREFIXES = [['/aiweave', 'aiweave'],['/day-book', 'accounts'], ['/cash-bank-book', 'accounts'], ['/cash-flow', 'accounts'], ['/outstanding-report', 'accounts'], ['/bank-reconciliation', 'accounts'], ['/depreciation', 'accounts'], ['/tds-tcs', 'accounts'], ['/financial-ratios', 'accounts'], ['/comparative-report', 'accounts'], ['/yearly-report', 'accounts'], ['/opening-balances', 'accounts'], ['/accounting-audit-trail', 'accounts'], ['/bulk-import', 'accounts'], ['/due-dates', 'accounts'], ['/import-invoices', 'accounts'], ['/settings', 'settings']];
function getSectionForPath(pathname) { let best = null; for (const group of NAV_GROUPS) for (const item of group.items) { if (pathname === item.path || pathname.startsWith(item.path + '/')) if (!best || item.path.length > best.path.length) best = { path: item.path, groupId: group.id }; } if (best) return best.groupId; for (const [prefix, groupId] of EXTRA_SECTION_PREFIXES) if (pathname === prefix || pathname.startsWith(prefix + '/')) return groupId; return 'core'; }
const EXTRA_PAGE_TITLES = { '/activity-tracker': 'Activity Tracker', '/aiweave': 'AIWeave', '/users': 'Users', '/admin/users': 'Users', '/people-matrix': 'People Matrix Dashboard', '/team-activity': 'Team Activity', '/reports': 'Reports', '/leave': 'Leave', '/payroll': 'Payroll', '/hr': 'HR', '/recruitment': 'Recruitment', '/performance': 'Performance', '/admin-dashboard': 'Admin Dashboard', '/contact-details': 'Contact Details', '/departments': 'Departments', '/admin/business-partners': 'Business Partners', '/task-audit': 'Task Audit', '/client-portal-manager': 'Client Portal Manager', '/settings': 'Settings', '/admin/backup-restore': 'Backup & Restore', '/records-dashboard': 'ClientSync Dashboard', '/client-approvals': 'Client Approvals', '/master-console': 'Commercial Console', '/master-console/website': 'Website Studio' };
const PLATFORM_OWNER_TOOLS = [{ path: '/master-console', icon: Crown, label: 'Commercial Console' }];
const springSnap = { type: 'spring', stiffness: 500, damping: 28 }, springMed = { type: 'spring', stiffness: 400, damping: 24 }, springSoft = { type: 'spring', stiffness: 300, damping: 20 };

/** What the page at this address is called. */
const ALL_NAV_ITEMS = NAV_GROUPS.flatMap((g) => g.items);
function labelFor(address) {
  const path = String(address || '').split(/[?#]/)[0];
  let best = null;
  for (const item of ALL_NAV_ITEMS) if (path === item.path || path.startsWith(item.path + '/')) if (!best || item.path.length > best.path.length) best = item;
  if (best) return best.label;
  if (EXTRA_PAGE_TITLES[path]) return EXTRA_PAGE_TITLES[path];
  const matchedPrefix = Object.keys(EXTRA_PAGE_TITLES).filter((k) => path.startsWith(k + '/')).sort((a, b) => b.length - a.length)[0];
  if (matchedPrefix) return EXTRA_PAGE_TITLES[matchedPrefix];
  const slug = path.split('/').filter(Boolean).pop();
  return slug ? slug.replace(/-/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase()) : 'Dashboard';
}

const DashboardLayout = ({ children }) => {
  const { user, logout, hasPermission, loading, isPlatformOwner } = useAuth(); const navigate = useNavigate(); const location = useLocation();
  // Several pages at once (components/windows): the menu and the title follow the window in use.
  const windows = useWindows(forFrame);
  const shownPath = windows ? String(livePath(windows) || '').split(/[?#]/)[0] : location.pathname;
  const pageInApp = !windows || Boolean(nativeId(windows));
  const [guideOpen, setGuideOpen] = useState(false); const [screen, setScreen] = useState(() => (typeof window !== 'undefined' ? { w: window.innerWidth, h: window.innerHeight } : { w: 1440, h: 800 }));
  const isNativeApp = Boolean(typeof window !== 'undefined' && window.Capacitor?.isNativePlatform?.());
  useEffect(() => { const look = () => setScreen({ w: window.innerWidth, h: window.innerHeight }); window.addEventListener('resize', look); return () => window.removeEventListener('resize', look); }, []);
  useEffect(() => {
    window.__onxShownPath = () => livePath() || null;
    return () => { delete window.__onxShownPath; forgetWindows(); };
  }, []);
  useEffect(() => {                                                      // after a refresh the windows are opened again
    if (!user?.id) return;
    const kind = window.performance?.getEntriesByType?.('navigation')?.[0]?.type;
    setUp({ user: user.id, navigate, labelFor, restore: kind === 'reload' && window.innerWidth >= 1024 });
  }, [user?.id, navigate]);
  const placeKey = useRef(location.key);
  useEffect(() => { if (placeKey.current === location.key) return; placeKey.current = location.key; appMoved(location.pathname + location.search + location.hash); }, [location]);
  useEffect(() => { forgetTyping(); }, [location.pathname]);
  const bannerPathRef = React.useRef(location.pathname); bannerPathRef.current = location.pathname;
  React.useLayoutEffect(() => watchBanner(mainRef.current, () => bannerPathRef.current), [location.pathname, loading]);

  // Module tabs: each user's own order and hidden tabs (drag on the bar, or the Customize menu).
  const tabPrefs = useModuleTabPrefs(user?.id); const sidebarPrefs = useSidebarOrder(user?.id); const [arrangeMode, setArrangeMode] = useState(false); const [dragPath, setDragPath] = useState(null); const [overPath, setOverPath] = useState(null);
  const [dragTab, setDragTab] = useState(null); const peeking = useModulePeek(isDesktopNow() && !isNativeApp);
  const [dropHint, setDropHint] = useState(null);
  const [sidebarOpen, setSidebarOpen] = useState(false); const [collapsed, setCollapsed] = useState(() => typeof window !== 'undefined' && localStorage.getItem('sidebarCollapsed') === 'true'); const [viewportWidth, setViewportWidth] = useState(() => typeof window !== 'undefined' ? window.innerWidth : 1440); const [userMenuOpen, setUserMenuOpen] = useState(false); const [isDark, setIsDark] = useState(() => typeof window !== 'undefined' && localStorage.getItem('theme') === 'dark'); const [isDesktop, setIsDesktop] = useState(() => typeof window !== 'undefined' && window.innerWidth >= 1024);; const [searchOpen, setSearchOpen] = useState(false); const [copilotOpen, setCopilotOpen] = useState(false); const sidebarNavRef = useRef(null), mainRef = useRef(null), activeItemRef = useRef(null);
  const navigationDiagnosticsEnabled = () => {
    try { return localStorage.getItem("taskosphere_navigation_debug") === "1"; }
    catch { return false; }
  };
  useEffect(() => { if (mainRef.current) mainRef.current.scrollTo({ top: 0, behavior: 'auto' }); }, [location.pathname]); 
  useEffect(() => {
    const onNavigationClick = (event) => {
      const anchor = event.target?.closest?.("a[href]");
      if (!anchor) return;
      try {
        const target = new URL(anchor.href, window.location.origin);
        if (target.origin !== window.location.origin || target.pathname === window.location.pathname) return;
        const attempt = { path: target.pathname, startedAt: performance.now() };
        window.__TASKO_LAST_NAVIGATION_ATTEMPT__ = attempt;
        if (navigationDiagnosticsEnabled()) {
          console.info("[Taskosphere navigation] click", { path: target.pathname });
          window.setTimeout(() => {
            if (window.__TASKO_LAST_NAVIGATION_ATTEMPT__ === attempt &&
                window.location.pathname !== attempt.path &&
                navigationDiagnosticsEnabled()) {
              console.warn("[Taskosphere navigation] destination not reached within 5 seconds", {
                path: attempt.path
              });
            }
          }, 5000);
        }
      } catch {}
    };
    const onWindowError = (event) => {
      if (!navigationDiagnosticsEnabled()) return;
      console.error("[Taskosphere runtime] window error", {
        message: String(event.message || "unknown").slice(0, 200),
        source: String(event.filename || "").split("/").pop(),
        line: event.lineno || null
      });
    };
    const onUnhandledRejection = (event) => {
      if (!navigationDiagnosticsEnabled()) return;
      console.error("[Taskosphere runtime] unhandled promise rejection", {
        reasonType: event.reason?.name || typeof event.reason
      });
    };
    document.addEventListener("click", onNavigationClick, true);
    window.addEventListener("error", onWindowError);
    window.addEventListener("unhandledrejection", onUnhandledRejection);
    return () => {
      document.removeEventListener("click", onNavigationClick, true);
      window.removeEventListener("error", onWindowError);
      window.removeEventListener("unhandledrejection", onUnhandledRejection);
    };
  }, []);
  useEffect(() => {
    setCopilotOpen(false);
    const attempt = window.__TASKO_LAST_NAVIGATION_ATTEMPT__;
    if (attempt && attempt.path === location.pathname) {
      if (navigationDiagnosticsEnabled()) {
        console.info("[Taskosphere navigation] route reached", {
          path: location.pathname,
          elapsedMs: Math.round(performance.now() - attempt.startedAt)
        });
      }
      delete window.__TASKO_LAST_NAVIGATION_ATTEMPT__;
    }
  }, [location.pathname]); useEffect(() => { if (activeItemRef.current) activeItemRef.current.scrollIntoView({ block: 'nearest', behavior: 'smooth' }); }, [location.pathname]); useEffect(() => { localStorage.setItem('theme', isDark ? 'dark' : 'light'); document.documentElement.classList.toggle('dark', isDark); }, [isDark]); useActivityTracker(Boolean(user) && (Boolean(isPlatformOwner) || hasModuleAccess(user, 'taskosphere'))); useEffect(() => { localStorage.setItem('sidebarCollapsed', String(collapsed)); }, [collapsed]); const handleResize = useCallback(() => { const desktop = window.innerWidth >= 1024; setIsDesktop(desktop); if (!desktop) setCollapsed(false); }, []); useEffect(() => { window.addEventListener('resize', handleResize); const updateViewportWidth = () => setViewportWidth(window.innerWidth); updateViewportWidth(); return () => window.removeEventListener('resize', handleResize); }, [handleResize]); useEffect(() => { if (window.innerWidth >= 1024) setSidebarOpen(true); }, []); useEffect(() => { if (!isDesktop) setSidebarOpen(false); }, [location.pathname, isDesktop]); useEffect(() => { if (!userMenuOpen) return; const handle = (e) => { if (!e.target.closest('[data-user-menu]')) setUserMenuOpen(false); }; document.addEventListener('mousedown', handle); return () => document.removeEventListener('mousedown', handle); }, [userMenuOpen]);
  
  // Runtime compatibility guard: older navigation state or a legacy injected entry
  // can still add Backup & Restore to the Settings sidebar even though the current
  // Settings NAV_GROUP no longer defines it. Suppress that row only in Settings;
  // the canonical Admin link at /admin/backup-restore remains visible in Admin.
  useEffect(() => {
    const inSettingsWorkspace =
      location.pathname === '/settings' || location.pathname.startsWith('/settings/');
    if (!inSettingsWorkspace || loading || !document.body) return undefined;

    const isBackupLink = (link) => {
      const href = String(link.getAttribute('href') || '').trim().toLowerCase();
      const label = String(link.textContent || '').replace(/\s+/g, ' ').trim();
      return href.includes('backup') || /back\s*up\s*&\s*restore/i.test(label);
    };
    const unhideRow = (row) => {
      row.hidden = false;
      row.style.removeProperty('display');
      row.removeAttribute('aria-hidden');
      delete row.dataset.settingsBackupNavSuppressed;
    };
    const suppressLegacyBackupEntry = () => {
      const sidebar = document.querySelector('aside .sidebar-scroll');
      if (!sidebar) return;

      // 1. The legacy script in index.html used to inject a "Backup & Restore"
      //    anchor INSIDE the wrapper <div> of the Message Automation link. Remove
      //    that injected element outright (Backup & Restore lives only in Admin).
      sidebar.querySelectorAll('#taskosphere-backup-sidebar-link').forEach((node) => node.remove());

      // 2. Recovery: if an earlier pass hid a wrapper that also contains a
      //    legitimate (non-backup) link, such as Message Automation, show it again.
      sidebar.querySelectorAll('[data-settings-backup-nav-suppressed="true"]').forEach((row) => {
        const hasLegitLink = Array.from(row.querySelectorAll('a')).some((a) => !isBackupLink(a));
        if (hasLegitLink) unhideRow(row);
      });

      // 3. Hide any other stale Backup & Restore link. NEVER hide a parent that
      //    also holds other navigation links: hide just the link in that case.
      sidebar.querySelectorAll('a').forEach((link) => {
        if (!isBackupLink(link)) return;

        const row = link.parentElement;
        const rowIsDedicatedToLink =
          row instanceof HTMLElement &&
          row !== sidebar &&
          row.querySelectorAll('a').length === 1;
        const target = rowIsDedicatedToLink ? row : link;

        target.hidden = true;
        // Tailwind's .flex can override the browser's default [hidden] style.
        // Use an important inline display rule so the stale entry is actually hidden.
        target.style.setProperty('display', 'none', 'important');
        target.setAttribute('aria-hidden', 'true');
        target.dataset.settingsBackupNavSuppressed = 'true';
        link.tabIndex = -1;
      });
    };

    // Observe the document, not only the sidebar element. Some legacy/runtime
    // navigation rows are inserted after authentication has completed, and the
    // sidebar itself may not exist during the initial loading render.
    suppressLegacyBackupEntry();
    const observer = new MutationObserver(suppressLegacyBackupEntry);
    observer.observe(document.body, { childList: true, subtree: true, characterData: true });
    return () => observer.disconnect();
  }, [location.pathname, loading]);

  const [switchOpen, setSwitchOpen] = useState(false);
  const handleLogout = () => { if (window.__TASKO_LOGOUT_IN_PROGRESS__) return; window.__TASKO_LOGOUT_IN_PROGRESS__ = true; window.__STOP_ACTIVITY__ = true; setUserMenuOpen(false); void logout(); toast.success('Logged out successfully'); navigate('/login', { replace: true }); window.setTimeout(() => { window.__TASKO_LOGOUT_IN_PROGRESS__ = false; }, 500); };
  const normalizeModulesForTab = (candidate) => {
    const values = [
      candidate?.licensed_modules,
      candidate?.modules,
      candidate?.company?.licensed_modules,
      candidate?.company?.modules,
      candidate?.license?.modules,
      candidate?.subscription?.modules,
    ].find((value) => Array.isArray(value) && value.length > 0) || [];
    return new Set(values.map((value) => String(value || '').trim().toLowerCase().replace(/-/g, '_')).filter(Boolean));
  };

  const checkNavPermission = (item) => {
    // Every user can open these: they hold personal mailboxes/Drives; the
    // organisation controls inside are admin-only.
    if (['/settings/google-drive', '/settings/organisation-email'].includes(item?.path)) return true;
    // Settings is a shared administration area. Keep all three Settings links visible
    // to the Platform Owner and authenticated licensee admins, independent of the
    // purchased operational-module flags. Backup & Restore is filtered separately below.
    const normalizedRole = String(user?.role?.value || user?.role?.name || user?.role || '').trim().toLowerCase().replace(/[-\s]+/g, '_');
    const isAdminUser = ['admin', 'licensee_admin', 'tenant_admin'].includes(normalizedRole) || normalizedRole.endsWith('.admin') || String(user?.identity_type || '').trim().toLowerCase().replace(/[-\\s]+/g, '_') === 'licensee_admin';
    const isSettingsPage = ['/settings/email', '/settings/general', '/settings/whatsapp'].includes(item?.path);
    // Some valid tenant-admin payloads carry the settings grant in permissions
    // while role/identity metadata is incomplete. Use the canonical permission
    // matrix as a second signal so the shared Settings navigation cannot hide
    // Message Automation after the session payload is refreshed.
    const canManageSettings = hasEffectivePermission(user, 'can_manage_settings') || user?.permissions?.can_access_admin === true;
    if (isSettingsPage && user?.admin_limited === true) return user.permissions?.can_manage_settings === true;
    if (isSettingsPage && (isPlatformOwner || isAdminUser || canManageSettings)) return true;
    // An admin-menu page a staff member has been ticked for in the Permission Matrix.
    if (item.grant && !isAdminUser && !isPlatformOwner) return isCommercialTenant(user) ? canAccessPath(user, item.path) : user?.permissions?.[item.grant] === true;
    if (user?.admin_limited === true && isAdminUser && !canAccessPath(user, item.path)) return false;
    if (item.adminOnly && !isAdminUser && !isPlatformOwner) return false;
    if (item.path === '/admin/backup-restore' && !isSuperAdminUser(user) && !isPlatformOwnerUser(user)) return false;
    if (item.adminOnly && item.relatedModule) {
      if (isPlatformOwner) return true;
      if (!hasModuleAccess(user, item.relatedModule)) return false;
      return canAccessPath(user, item.path);
    }
    if (item.adminOnly) return true;
    if (isCommercialTenant(user)) return canAccessPath(user, item.path);
    const groupId = ITEM_GROUP_ID.get(item.path);
    const moduleFlag = GROUP_MODULE_FLAG[groupId];
    if (moduleFlag && !hasPermission(moduleFlag)) return false;
    const permission = item.permission;
    if (!permission) return true;
    if (Array.isArray(permission)) return permission.some(p => hasPermission(p));
    return hasPermission(permission);
  };
  const activeLabel = useMemo(() => labelFor(shownPath), [shownPath]);

  useEffect(() => { document.title = `${activeLabel} · Task-O-Sphere`; }, [activeLabel]); const activeSectionId = useMemo(() => windows?.menu || getSectionForPath(shownPath), [windows?.menu, shownPath]);
  const sectionHasAccess = (sectionId) => {
    const moduleFlag = GROUP_MODULE_FLAG[sectionId];
    if (!moduleFlag) return true;
    if (isCommercialTenant(user)) {
      return hasModuleAccess(user, sectionId === 'people-matrix' ? 'people_matrix' : sectionId === 'core' ? 'taskosphere' : sectionId === 'accounts' ? 'finix' : sectionId);
    }
    return hasPermission(moduleFlag);
  };

  // AIWeave is visible as a module tab for the platform owner and for a
  // licensee whose active user payload exposes AIWeave in licensed_modules.
  // Visibility is intentionally separate from access: the route/API still
  // requires both explicit AIWeave permission flags.
  const shouldShowSectionTab = (sectionId) => {
    if (sectionId === 'aiweave') {
      // AIWeave is explicitly permissioned for every user type, including
      // platform-owner users. A license/tenant entitlement alone must never
      // make the tab visible or grant access.
      return hasModuleAccess(user, 'aiweave');
    }
    return sectionHasAccess(sectionId);
  };

  useEffect(() => {
    if (loading || !user || windows) return;                    // each window checks its own page
    const activeSectionAllowed = activeSectionId === 'aiweave'
      ? hasModuleAccess(user, 'aiweave')
      : sectionHasAccess(activeSectionId);
    if (!activeSectionAllowed) {
      const permittedSection = LEFT_SECTIONS.find((id) => shouldShowSectionTab(id));
      const target = permittedSection ? SECTION_META[permittedSection]?.landingPath || '/dashboard' : '/dashboard';
      if (location.pathname !== target) navigate(target, { replace: true });
    }
  }, [activeSectionId, hasPermission, navigate, location.pathname, user, loading, windows]);

  // Checked after every hook above, so React sees the same hooks on each render.
  if (loading) return <GifLoader />;
  if (!user) { navigate('/login', { replace: true }); return null; }

  const effectiveExpandedSidebar = viewportWidth < 1366 ? 240 : SIDEBAR_EXPANDED;
  const sidebarPx = collapsed ? SIDEBAR_COLLAPSED : effectiveExpandedSidebar, offsetPx = isDesktop ? sidebarPx : 0;
  // Defensive navigation invariant: a path can only appear once in a sidebar group.
  // This mirrors the [...new Set(sectionIds)] guard already used for the top module tabs
  // (renderSectionTabs below) — that guard existed there, but the sidebar list itself had
  // no equivalent check, which is what allowed a single item (e.g. "Backup & Restore") to be
  // rendered more than once. buildVisibleItems() is the single place sidebar items are
  // filtered, and it enforces uniqueness by path in addition to the permission check.
  const buildVisibleItems = (items, groupId) => {
    const seenPaths = new Set();
    const out = [];
    for (const item of items) {
      const itemPath = String(item?.path || '').trim();
      const itemLabel = String(item?.label || '').trim().toLowerCase();
      // Backup & Restore lives only in Admin. Keep this guard at render time,
      // not only in NAV_GROUPS initialization, so stale/dynamic items cannot
      // leak back into the Settings sidebar.
      const isSettingsBackupItem = groupId === 'settings' && (
        itemPath.toLowerCase().includes('backup') ||
        /back\s*up\s*&\s*restore/i.test(itemLabel)
      );
      if (isSettingsBackupItem || !checkNavPermission(item)) continue;
      if (seenPaths.has(itemPath)) continue;
      seenPaths.add(itemPath);
      out.push(item);
    }
    return out;
  };
  const NavItem = ({ item, groupId, items }) => { if (!checkNavPermission(item)) return null; const isActive = shownPath === item.path || (!item.exact && shownPath.startsWith(item.path + '/') && item.path !== '/'); const isOpen = windows && !isActive && Object.values(windows.wins).some((w) => w.path.split(/[?#]/)[0] === item.path); const Icon = item.icon; return <div key={`${groupId}::${item.path}`} {...sidebarDragProps(item, groupId, items)}><motion.div ref={isActive ? activeItemRef : null} whileHover={{ x: collapsed ? 0 : 3 }} whileTap={{ scale: 0.97 }} transition={springSnap}><Link to={item.path} draggable={false} onClick={(e) => { if (windows && !(e.metaKey || e.ctrlKey || e.shiftKey) && openInLive(item.path)) e.preventDefault(); }} onMouseEnter={item.path === '/tasks' ? () => { import('@/pages/Tasks.jsx').catch(() => {}); } : undefined} onFocus={item.path === '/tasks' ? () => { import('@/pages/Tasks.jsx').catch(() => {}); } : undefined} title={collapsed ? item.label : undefined} className={`relative flex items-center gap-3 min-w-0 ${collapsed ? 'justify-center px-0 py-3' : 'px-3 py-2.5'} rounded-lg transition-colors duration-150 group ${isActive ? 'bg-white/[0.09] text-white' : isOpen ? 'bg-white/[0.045] text-slate-100 hover:bg-white/[0.07]' : 'text-slate-300 hover:text-white hover:bg-white/[0.07]'}`}>{isActive && <span className={`absolute left-0 rounded-r-full ${collapsed ? 'top-1/2 -translate-y-1/2 w-[3px] h-7' : 'top-1/2 -translate-y-1/2 w-[3px] h-5'}`} style={{ background: COLORS.mediumBlue }} />}<Icon className={`flex-shrink-0 transition-colors ${collapsed ? 'h-5 w-5' : 'h-4 w-4'} ${isActive ? 'text-white' : 'text-slate-400 group-hover:text-slate-100'}`} />{!collapsed && <span className="font-medium text-sm whitespace-nowrap tracking-tight truncate">{item.label}</span>}{!collapsed && item.badge && <span className="ml-auto flex-shrink-0 bg-green-500 px-1.5 py-0.5 text-[9px] font-extrabold leading-none tracking-wider text-white">{item.badge}</span>}{collapsed && <div className="absolute left-full ml-3 px-2.5 py-1.5 bg-slate-800 text-white text-xs font-medium rounded-lg whitespace-nowrap pointer-events-none opacity-0 group-hover:opacity-100 translate-x-1 group-hover:translate-x-0 transition-all duration-200 z-[100] shadow-lg">{item.label}<span className="absolute right-full top-1/2 -translate-y-1/2 border-4 border-transparent border-r-slate-800" /></div>}</Link></motion.div></div>; };
  // ── Arrange Menu: the user's own order of the left-menu items (saved to the account) ──
  const arranging = arrangeMode && !collapsed;
  const orderedSidebarItems = (groupId, items) => { const byPath = new Map(items.map((it) => [it.path, it])); return applyTabOrder(items.map((it) => it.path), sidebarPrefs.order[groupId] || []).map((path) => byPath.get(path)).filter(Boolean); };
  const moveSidebarItem = (groupId, items, path, step) => { const paths = orderedSidebarItems(groupId, items).map((it) => it.path); const from = paths.indexOf(path); const to = from + step; if (from < 0 || to < 0 || to >= paths.length) return; [paths[from], paths[to]] = [paths[to], paths[from]]; sidebarPrefs.setGroupOrder(groupId, paths); };
  const dropSidebarItem = (groupId, items, dragged, target) => { const paths = orderedSidebarItems(groupId, items).map((it) => it.path); const from = paths.indexOf(dragged); const at = paths.indexOf(target); if (from < 0 || at < 0 || from === at) return; const before = from < at ? (paths[at + 1] ?? null) : target; sidebarPrefs.setGroupOrder(groupId, moveTab(paths, dragged, before)); };
  // Drag an item straight from the normal menu (no need to switch on Arrange Menu first).
  const sidebarDragProps = (item, groupId, items) => {
    // without a menu order to change (closed menu, a single page) an item can still be dragged into the work area
    if (collapsed || !items || items.length < 2) return { draggable: true, onDragStart: (e) => { e.dataTransfer.effectAllowed = 'move'; e.dataTransfer.setData('text/plain', item.path); setDragPath(item.path); }, onDragEnd: () => setDragPath(null) };
    const dragging = dragPath && dragPath !== item.path; const paths = items.map((it) => it.path);
    const goingDown = dragging && paths.indexOf(dragPath) < paths.indexOf(item.path);
    const marker = overPath === item.path && dragging ? (goingDown ? 'shadow-[inset_0_-2px_0_0_#60a5fa]' : 'shadow-[inset_0_2px_0_0_#60a5fa]') : '';
    return {
      draggable: true,
      className: `${dragPath === item.path ? 'opacity-40' : ''} ${marker}`,
      onDragStart: (e) => { e.dataTransfer.effectAllowed = 'move'; e.dataTransfer.setData('text/plain', item.path); setDragPath(item.path); },
      onDragOver: (e) => { if (dragPath) { e.preventDefault(); if (overPath !== item.path) setOverPath(item.path); } },
      onDrop: (e) => { e.preventDefault(); if (dragPath && dragPath !== item.path) dropSidebarItem(groupId, items, dragPath, item.path); setDragPath(null); setOverPath(null); },
      onDragEnd: () => { setDragPath(null); setOverPath(null); },
    };
  };
  const ArrangeRow = ({ item, groupId, items }) => { const Icon = item.icon; const dragging = dragPath && dragPath !== item.path; const paths = items.map((it) => it.path); const goingDown = dragging && paths.indexOf(dragPath) < paths.indexOf(item.path); const marker = overPath === item.path && dragging ? (goingDown ? 'shadow-[inset_0_-2px_0_0_#60a5fa]' : 'shadow-[inset_0_2px_0_0_#60a5fa]') : ''; return <div key={`${groupId}::${item.path}`} draggable tabIndex={0} title="Drag to change the order" aria-label={`${item.label}. Drag to reorder, or press Alt with the up or down arrow.`} onKeyDown={(e) => { if (e.altKey && (e.key === 'ArrowUp' || e.key === 'ArrowDown')) { e.preventDefault(); moveSidebarItem(groupId, items, item.path, e.key === 'ArrowUp' ? -1 : 1); } }} onDragStart={(e) => { e.dataTransfer.effectAllowed = 'move'; e.dataTransfer.setData('text/plain', item.path); setDragPath(item.path); }} onDragOver={(e) => { if (dragPath) { e.preventDefault(); if (overPath !== item.path) setOverPath(item.path); } }} onDrop={(e) => { e.preventDefault(); if (dragPath && dragPath !== item.path) dropSidebarItem(groupId, items, dragPath, item.path); setDragPath(null); setOverPath(null); }} onDragEnd={() => { setDragPath(null); setOverPath(null); }} className={`flex items-center gap-3 border border-white/[0.12] bg-white/[0.04] px-3 py-2.5 cursor-grab active:cursor-grabbing text-slate-300 ${dragPath === item.path ? 'opacity-40' : ''} ${marker}`}><Icon className="h-4 w-4 flex-shrink-0 text-slate-400" /><span className="min-w-0 flex-1 truncate text-sm font-medium tracking-tight">{item.label}</span><GripVertical className="h-4 w-4 flex-shrink-0 text-slate-500" /></div>; };
  // A tab is shown when the user may use it and has not hidden it (the open module always shows).
  const tabAvailable = (sectionId) => {
    const meta = SECTION_META[sectionId];
    if (!meta || !shouldShowSectionTab(sectionId)) return false;
    if (sectionId === 'aiweave') return true;
    const group = NAV_GROUPS.find((g) => g.id === sectionId);
    return !!group?.items.some((item) => checkNavPermission(item));
  };
  const orderedGroup = (groupIds) => applyTabOrder(groupIds, tabPrefs.order);
  const saveGroupOrder = (groupIds, nextGroupOrder) => {
    const other = applyTabOrder(SECTION_ORDER, tabPrefs.order).filter((id) => !groupIds.includes(id));
    const isLeft = groupIds === LEFT_SECTIONS;
    tabPrefs.setOrder(isLeft ? [...nextGroupOrder, ...other] : [...other, ...nextGroupOrder]);
  };
  const shiftTab = (groupIds, sectionId, step) => {
    const visible = orderedGroup(groupIds).filter((id) => tabAvailable(id) && (!tabPrefs.hidden.includes(id) || id === activeSectionId));
    const i = visible.indexOf(sectionId);
    const j = i + step;
    if (i < 0 || j < 0 || j >= visible.length) return;
    const full = orderedGroup(groupIds);
    const target = visible[j];
    const next = step < 0 ? moveTab(full, sectionId, target) : moveTab(full, sectionId, full[full.indexOf(target) + 1] ?? null);
    saveGroupOrder(groupIds, next);
  };
  const renderSectionTabs = (groupIds) => {
    const compactTabs = viewportWidth < 1360;
    // The phone app shows each module's name too; its tabs are swiped sideways (mobile-app.css).
    const iconOnlyTabs = viewportWidth < 900 && !window.Capacitor?.isNativePlatform?.();
    const sectionIds = orderedGroup(groupIds);
    return sectionIds.map((sectionId) => {
      const meta = SECTION_META[sectionId];
      if (!meta) return null;
      if (!shouldShowSectionTab(sectionId)) return null;
      if (tabPrefs.hidden.includes(sectionId) && sectionId !== activeSectionId) return null;
      const group = NAV_GROUPS.find((g) => g.id === sectionId);
      const hasVisibleItems =
        sectionId === 'aiweave'
          ? true
          : group?.items.some((item) => checkNavPermission(item));
      if (!hasVisibleItems) return null;
      const Icon = meta.icon,
        isActive = sectionId === activeSectionId;
      const activeColor = isDark ? meta.colorDark : meta.color;
      const activeBg = isDark ? meta.bgDark : meta.bgLight;
      const activeText = isDark ? meta.textDark : meta.textLight;
      const activeBorder = isDark ? meta.borderDark : meta.borderLight;

      return (
        <button
          key={sectionId}
          id={`nav-tab-${sectionId}`}
          data-module={sectionId}
          data-active={isActive ? 'true' : 'false'}
          title={iconOnlyTabs ? `${meta.label} — ${meta.tagline}` : undefined}
          aria-label={meta.label}
          aria-current={isActive ? 'page' : undefined}
          onClick={() => { peeking.hide(); if (windows) showMenu(sectionId); else navigate(meta.landingPath); }}
          onPointerEnter={sectionId === activeSectionId ? undefined : peeking.over(sectionId)}
          onPointerLeave={peeking.leave}
          draggable
          onDragStart={(e) => { peeking.hide(); setDragTab({ id: sectionId, groupIds }); e.dataTransfer.effectAllowed = 'move'; try { e.dataTransfer.setData('text/plain', sectionId); } catch { /* some browsers */ } }}
          onDragOver={(e) => {
            if (!dragTab || dragTab.groupIds !== groupIds || dragTab.id === sectionId) return;
            e.preventDefault();
            e.dataTransfer.dropEffect = 'move';
            const r = e.currentTarget.getBoundingClientRect();
            const side = e.clientX < r.left + r.width / 2 ? 'before' : 'after';
            if (dropHint?.id !== sectionId || dropHint?.side !== side) setDropHint({ id: sectionId, side });
          }}
          onDragLeave={() => { if (dropHint?.id === sectionId) setDropHint(null); }}
          onDrop={(e) => {
            e.preventDefault();
            if (!dragTab || dragTab.groupIds !== groupIds || dragTab.id === sectionId) return;
            const full = orderedGroup(groupIds);
            const side = dropHint?.side || 'before';
            const before = side === 'before' ? sectionId : (full[full.indexOf(sectionId) + 1] ?? null);
            saveGroupOrder(groupIds, moveTab(full, dragTab.id, before === dragTab.id ? full[full.indexOf(before) + 1] ?? null : before));
            setDragTab(null); setDropHint(null);
          }}
          onDragEnd={() => { setDragTab(null); setDropHint(null); }}
          onKeyDown={(e) => {
            if (e.altKey && e.shiftKey && (e.key === 'ArrowLeft' || e.key === 'ArrowRight')) {
              e.preventDefault();
              shiftTab(groupIds, sectionId, e.key === 'ArrowLeft' ? -1 : 1);
              window.setTimeout(() => document.getElementById(`nav-tab-${sectionId}`)?.focus(), 0);
            }
          }}
          className={`group relative flex items-center justify-center gap-1.5 h-[32px] my-[4px] text-[13px] whitespace-nowrap flex-shrink-0 cursor-pointer rounded-none font-medium transition-all duration-200 select-none ${dragTab?.id === sectionId ? 'opacity-40' : ''} ${
            iconOnlyTabs ? 'w-9 px-1' : compactTabs ? 'px-2' : 'px-3 sm:px-3.5'
          } ${
            isActive
              ? 'font-semibold active-app-tab'
              : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-slate-100'
          }`}
          style={{
            ...(isActive
              ? { backgroundColor: activeBg, color: activeText, borderBottom: `3px solid ${activeBorder}`, borderRadius: 0 }
              : { borderRadius: 0 }),
            ...(dropHint?.id === sectionId
              ? { boxShadow: `${dropHint.side === 'before' ? 'inset 3px 0 0' : 'inset -3px 0 0'} ${isDark ? '#60A5FA' : '#2563EB'}` }
              : {}),
          }}
        >
          <Icon
            className={`h-4 w-4 flex-shrink-0 transition-transform duration-150 ${
              isActive ? 'scale-105' : 'group-hover:scale-105'
            }`}
            style={{ color: isActive ? activeColor : undefined }}
          />
          {!iconOnlyTabs && (
            <span
              className={`tracking-tight font-medium ${
                compactTabs ? 'text-[12px]' : 'text-[13px]'
              }`}
              style={isActive ? { color: activeText, fontWeight: 600 } : undefined}
            >
              {meta.label}
            </span>
          )}
        </button>
      );
    });
  };
  // Windows need room and more than one page to choose from. On a phone or a narrow screen everything stays as it was.
  const pagesOpenToUser = NAV_GROUPS.reduce((n, g) => n + (tabAvailable(g.id) ? buildVisibleItems(g.items, g.id).length : 0), 0);
  const canHaveWindows = isDesktop && !isNativeApp && pagesOpenToUser > 1;
  const workBox = { x: offsetPx, y: TOTAL_HEADER_H, w: screen.w - offsetPx, h: screen.h - TOTAL_HEADER_H };
  const draggedPage = canHaveWindows && !arranging ? dragPath || (dragTab ? SECTION_META[dragTab.id]?.landingPath : null) : null;
  const peekGroup = peeking.peek && NAV_GROUPS.find((g) => g.id === peeking.peek.id);
  const brand = SECTION_BRANDING[activeSectionId] || TASKOSPHERE_BRAND;
  const currentMeta = SECTION_META[activeSectionId] || SECTION_META.core;
  const brandCollapsed = isDesktop && collapsed;
  const BrandWordmarkIcon = brand.wordmark ? brand.icon : null;
  const brandSrc = brand.wordmark ? null : (brandCollapsed ? ((isDark && brand.iconDark) || brand.icon) : (isDark ? brand.dark : brand.light));
  const brandFallbackSrc = brand.wordmark ? null : (brandCollapsed ? brand.iconFallback : (isDark ? brand.darkFallback : brand.lightFallback)) || null;
  const brandFilter = isDark && (brandCollapsed ? brand.iconInvert : brand.darkInvert) ? BRAND_INVERT_FILTER : undefined;
  const brandBlend = brand.transparent ? 'normal' : isDark ? 'lighten' : (brand.flatLight && !brandCollapsed) ? 'normal' : 'multiply';
  return <div className={`min-h-screen relative ${isDark ? 'bg-[#0f172a]' : 'bg-[#F4F6FA]'}`} style={{ overflowX: 'hidden' }}><AnimatePresence>{sidebarOpen && !isDesktop && <motion.div className="fixed inset-0 bg-emerald-900/50 z-40 lg:hidden backdrop-blur-sm" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} onClick={() => setSidebarOpen(false)} />}</AnimatePresence><aside className={`fixed left-0 z-[45] flex flex-col transition-all duration-300 ease-in-out ${isDesktop ? 'translate-x-0' : sidebarOpen ? 'translate-x-0' : '-translate-x-full'}`} style={{ top: TOTAL_HEADER_H, height: `calc(100% - ${TOTAL_HEADER_H}px)`, width: sidebarPx, background: `linear-gradient(180deg, ${COLORS.sidebarBg} 0%, ${COLORS.sidebarBgSoft} 100%)`, borderRight: `1px solid ${COLORS.sidebarBorder}`, boxShadow: '10px 0 30px rgba(0,0,0,0.25)' }}><div ref={sidebarNavRef} className="flex-1 overflow-y-auto overflow-x-hidden slim-scroll sidebar-scroll py-4">{NAV_GROUPS.filter(group => group.id === activeSectionId).map(group => { const visibleGroupItems = orderedSidebarItems(group.id, buildVisibleItems(group.items, group.id)); if (!visibleGroupItems.length) return null; return <div key={group.id} className="mb-2">{arranging && <div className="mx-3 mb-2 flex items-center justify-between gap-2 border border-white/[0.14] bg-white/[0.04] px-2.5 py-2"><span className="text-[11px] leading-snug text-slate-300">Drag items to change the order.</span><button type="button" onClick={() => sidebarPrefs.resetGroup(group.id)} title="Back to the standard order" className="flex flex-shrink-0 items-center gap-1 text-[11px] font-semibold text-slate-300 hover:text-white"><RotateCcw className="h-3 w-3" />Reset</button></div>}<div className={`space-y-1 ${collapsed ? 'px-2' : 'px-3'}`}>{visibleGroupItems.map((item) => arranging ? ArrangeRow({ item, groupId: group.id, items: visibleGroupItems }) : NavItem({ item, groupId: group.id, items: visibleGroupItems }))}</div></div>; })}</div><div className="p-4 border-t hidden lg:block" style={{ borderColor: COLORS.sidebarBorder }}>{isPlatformOwner && <div className="space-y-1 mb-1">{PLATFORM_OWNER_TOOLS.map(item => { const isToolActive = location.pathname === item.path || location.pathname.startsWith(item.path + '/'), ToolIcon = item.icon; return <motion.div key={item.path} whileHover={{ x: collapsed ? 0 : 3 }} whileTap={{ scale: 0.97 }} transition={springSnap}><Button variant="ghost" onClick={() => navigate(item.path)} title={collapsed ? item.label : undefined} className={`w-full flex items-center ${collapsed ? 'justify-center' : 'justify-start gap-3'} h-11 rounded-xl transition-all ${isToolActive ? 'bg-white/[0.09] text-white' : 'text-slate-300 hover:text-white hover:bg-white/[0.07]'}`}><ToolIcon className="h-4 w-4 flex-shrink-0" />{!collapsed && <span className="text-sm font-medium">{item.label}</span>}</Button></motion.div>; })}</div>}{!collapsed && <Button variant="ghost" onClick={() => setArrangeMode((v) => !v)} title={arranging ? 'Finish arranging' : 'Change the order of these menu items'} className={`w-full flex items-center justify-start gap-3 h-11 rounded-xl transition-all mb-1 ${arranging ? 'bg-white/[0.12] text-white' : 'text-slate-300 hover:text-white hover:bg-white/[0.07]'}`}>{arranging ? <Check className="h-4 w-4" /> : <ArrowUpDown className="h-4 w-4" />}<span className="text-sm font-medium">{arranging ? 'Done' : 'Arrange Menu'}</span></Button>}<Button variant="ghost" onClick={() => setCollapsed(!collapsed)} className={`w-full flex items-center ${collapsed ? 'justify-center' : 'justify-start gap-3'} h-11 rounded-xl text-slate-300 hover:text-white hover:bg-white/[0.07] transition-all`}>{collapsed ? <PanelLeftOpen className="h-5 w-5" /> : <><PanelLeftClose className="h-4 w-4" /><span className="text-sm font-medium">Collapse Sidebar</span></>}</Button></div></aside><header className="fixed top-0 left-0 right-0 z-50 flex items-center transition-all duration-300 ease-in-out backdrop-blur-md" style={{ height: HEADER_H, background: isDark ? 'rgba(11,19,41,0.96)' : 'rgba(255,255,255,0.96)', borderBottom: isDark ? '1px solid #1e293b' : '1px solid #e2e8f0', overflow: 'visible' }}><div data-brand-column className="flex items-center justify-center flex-shrink-0 h-full transition-all duration-300 ease-in-out overflow-hidden" style={{ width: isDesktop ? sidebarPx : 'auto', background: isDesktop ? (isDark ? '#0b1329' : '#ffffff') : 'transparent', borderRight: isDesktop ? (isDark ? '1px solid #1e293b' : '1px solid #e2e8f0') : 'none' }}>{!isDesktop && <button onClick={() => setSidebarOpen(prev => !prev)} className="flex items-center justify-center w-10 h-10 ml-2 mr-2 rounded-xl text-slate-600 dark:text-slate-300 hover:bg-slate-100/70 dark:hover:bg-slate-800/60 transition-colors flex-shrink-0" aria-label="Toggle sidebar"><Menu className="h-5 w-5" /></button>}{isDesktop && <button type="button" onClick={() => navigate(brand.landing)} title={brand.label} aria-label={brand.label} className="flex items-center justify-center w-full h-full min-w-0 px-2 cursor-pointer">{brand.wordmark ? <span className={`inline-flex min-w-0 items-center justify-center ${brandCollapsed ? 'w-10' : 'gap-2 px-3'}`} style={{ color: isDark ? '#F8FAFC' : '#0D3B66' }}>{BrandWordmarkIcon && <BrandWordmarkIcon className={`${brandCollapsed ? 'h-6 w-6' : 'h-5 w-5'} flex-shrink-0`} strokeWidth={2.25} />}{!brandCollapsed && <span className="text-xl font-extrabold tracking-tight leading-none">{brand.label}</span>}</span> : brandCollapsed && brand.crop ? <span role="img" aria-label={brand.label} style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', flexShrink: 0, width: sidebarPx - 24, height: 56 }}><span style={{ display: 'block', backgroundImage: `url(${brand.light})`, backgroundRepeat: 'no-repeat', mixBlendMode: brandBlend, filter: brandFilter, ...brandCropStyle(brand.crop, 56) }} /></span> : <><img key={brandSrc} src={brandSrc} alt={brand.label} draggable={false} onError={(e) => { if (brandFallbackSrc && !e.currentTarget.dataset.fellBack) { e.currentTarget.dataset.fellBack = '1'; e.currentTarget.src = brandFallbackSrc; return; } e.currentTarget.style.display = 'none'; const fb = e.currentTarget.nextElementSibling; if (fb) fb.style.display = 'block'; }} style={{ display: 'block', objectFit: 'contain', objectPosition: 'center', flexShrink: 0, height: 56, width: brandCollapsed ? sidebarPx - 24 : 'auto', maxWidth: sidebarPx - 24, mixBlendMode: brandBlend, filter: brandFilter, clipPath: isDark && !brandCollapsed ? 'inset(2px 0)' : undefined }} /><span style={{ display: 'none' }} className={`text-sm font-bold tracking-tight truncate ${isDark ? 'text-slate-100' : 'text-[#0D3B66]'}`}>{brandCollapsed ? brand.label.slice(0, 1) : brand.label}</span></>}</button>}</div><div className="flex-1 flex items-center justify-between px-3 sm:px-5 min-w-0 gap-2 h-full"><div className="flex items-center gap-2 sm:gap-3.5 min-w-0"><motion.h1 key={location.pathname} className={`text-xs sm:text-sm font-bold truncate min-w-0 tracking-tight max-w-[80px] xs:max-w-[130px] sm:max-w-[220px] ${isDark ? 'text-slate-100' : 'text-slate-800'}`} initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} transition={{ type: 'spring', stiffness: 400, damping: 26 }}>{/dashboard/i.test(activeLabel) ? null : activeLabel}</motion.h1><div className="hidden tablet:inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-[11px] font-semibold tracking-tight whitespace-nowrap min-w-0 max-w-[60vw] transition-all duration-300" style={{ backgroundColor: isDark ? currentMeta?.bgDark : currentMeta?.bgLight, color: isDark ? currentMeta?.textDark : currentMeta?.textLight, border: `1px solid ${isDark ? currentMeta?.borderDark : currentMeta?.borderLight}40` }}><span className="w-1.5 h-1.5 rounded-full flex-shrink-0 animate-pulse" style={{ backgroundColor: isDark ? currentMeta?.colorDark : currentMeta?.color }} /><span className="font-semibold flex-shrink-0 whitespace-nowrap">{currentMeta?.label}</span><span className="hidden tablet-md:inline opacity-35 text-[9px] flex-shrink-0">|</span><span className="hidden tablet-md:inline opacity-75 font-normal truncate max-w-[130px] lg:max-w-[240px]">{currentMeta?.tagline}</span></div></div><div className="flex items-center gap-1.5 sm:gap-3 flex-shrink-0"><DesktopAppButtons isDark={isDark} /><motion.button whileTap={{ scale: 0.95 }} onClick={() => setSearchOpen(true)} className={`p-2 rounded-lg border flex items-center justify-center transition-all cursor-pointer ${isDark ? 'border-slate-600 hover:border-slate-500 hover:bg-slate-800 text-slate-300' : 'border-slate-200 hover:border-slate-300 hover:bg-slate-100 text-slate-600'}`} title="Search" aria-label="Search"><Search className="h-4 w-4" /></motion.button><motion.button whileHover={{ scale: 1.05 }} whileTap={{ scale: 0.95 }} onClick={() => setCopilotOpen(true)} className="relative p-2 rounded-lg flex items-center justify-center transition-all cursor-pointer shadow-[0_1px_2px_rgba(15,23,42,0.15)]" style={{ background: 'linear-gradient(135deg, #2563eb 0%, #1d4ed8 55%, #4338ca 100%)' }} title="AI Search"><BrainCircuit className="h-4 w-4 text-white" strokeWidth={2.25} /><span className="absolute -top-1 -right-1 w-2.5 h-2.5 rounded-full bg-emerald-400 border-2 border-white dark:border-slate-900 animate-pulse" /></motion.button><NotificationBell /><motion.button onClick={() => setIsDark(!isDark)} className={`relative flex-shrink-0 w-8 tablet:w-[54px] h-8 tablet:h-7 rounded-xl tablet:rounded-full flex items-center justify-center tablet:justify-start border transition-colors shadow-inner ${isDark ? 'bg-slate-800 hover:bg-slate-700/60 border-slate-600 text-slate-300' : 'bg-white hover:bg-slate-50 border-slate-300 text-slate-600'}`} whileTap={{ scale: 0.93 }} transition={springMed} aria-label="Toggle theme"><div className="tablet:hidden flex items-center justify-center">{isDark ? <Moon className="h-4 w-4 text-amber-400" /> : <Sun className="h-4 w-4 text-amber-500" />}</div><div className="hidden tablet:block"><Sun className="absolute left-1.5 h-3 w-3 text-amber-400" style={{ top: '50%', marginTop: -6 }} /><Moon className="absolute right-1.5 h-3 w-3 text-slate-400" style={{ top: '50%', marginTop: -6 }} /><motion.div className={`absolute w-5 h-5 rounded-full shadow flex items-center justify-center z-10 ${isDark ? 'bg-slate-200' : 'bg-white'}`} animate={{ x: isDark ? 28 : 3 }} transition={springSnap} style={{ top: '50%', marginTop: -10 }}><AnimatePresence mode="wait" initial={false}><motion.div key={isDark ? 'moon' : 'sun'} initial={{ rotate: -30, opacity: 0, scale: 0.7 }} animate={{ rotate: 0, opacity: 1, scale: 1 }} exit={{ rotate: 30, opacity: 0, scale: 0.7 }} transition={{ duration: 0.15 }}>{isDark ? <Moon className="h-3 w-3 text-slate-700" /> : <Sun className="h-3 w-3 text-amber-500" />}</motion.div></AnimatePresence></motion.div></div></motion.button><div className="relative flex-shrink-0" data-user-menu><motion.button onClick={() => setUserMenuOpen(prev => !prev)} className={`flex items-center gap-1.5 sm:gap-2 pl-1.5 pr-2 sm:pr-3 py-1 sm:py-1.5 rounded-xl border transition-all ${isDark ? 'border-slate-600 hover:border-slate-500 hover:bg-slate-700/60 bg-slate-800/60' : 'border-slate-200 hover:border-slate-300 hover:bg-slate-50'}`} whileHover={{ scale: 1.01 }} whileTap={{ scale: 0.98 }} aria-label="Open user menu"><div data-avatar-frame className="flex items-center justify-center flex-shrink-0" style={{ position: 'relative', marginLeft: -6, width: 32, height: 32, border: `1px solid ${(shownIdentity(user) ? IDENTITY[shownIdentity(user)].color : (isDark ? '#3B82F6' : '#1A6FB5'))}`, background: isDark ? '#1e293b' : '#ffffff', boxSizing: 'border-box' }}><UserAvatar user={user} size={26} bare noBadge style={{ position: 'absolute', inset: 2, display: 'block', width: 'auto', height: 'auto', minWidth: 0, flex: 'none' }} /></div><span className={`hidden md:block text-xs sm:text-sm font-semibold max-w-[100px] truncate ${isDark ? 'text-slate-200' : 'text-slate-700'}`}>{user?.full_name?.split(' ')[0]}</span><motion.div animate={{ rotate: userMenuOpen ? 180 : 0 }} transition={springSoft}><ChevronDown className="h-3.5 w-3.5 text-slate-400" /></motion.div></motion.button><AnimatePresence>{userMenuOpen && <motion.div initial={{ opacity: 0, y: -8, scale: 0.96 }} animate={{ opacity: 1, y: 0, scale: 1 }} exit={{ opacity: 0, y: -8, scale: 0.96 }} transition={springSoft} className="absolute right-0 mt-2 z-[200] overflow-hidden" style={{ width: 'min(240px, calc(100vw - 2rem))', background: isDark ? '#1e293b' : '#ffffff', borderRadius: '16px', boxShadow: isDark ? '0 8px 32px rgba(0,0,0,0.4), 0 0 0 1px rgba(51,65,85,0.8)' : '0 8px 32px rgba(0,0,0,0.12), 0 0 0 1px rgba(0,0,0,0.06)' }}><div className="px-4 py-3.5" style={{ borderBottom: isDark ? '1px solid #334155' : '1px solid #f1f5f9' }}><div className="flex items-center gap-3 min-w-0"><div data-avatar-frame className="flex items-center justify-center flex-shrink-0" style={{ position: 'relative', width: 52, height: 52, border: `2px solid ${(shownIdentity(user) ? IDENTITY[shownIdentity(user)].color : (isDark ? '#3B82F6' : '#1A6FB5'))}`, background: isDark ? '#1e293b' : '#ffffff', boxSizing: 'border-box' }}><UserAvatar user={user} size={42} bare style={{ position: 'absolute', inset: 3, display: 'block', width: 'auto', height: 'auto', minWidth: 0, flex: 'none' }} /></div><div className="min-w-0 flex-1"><p className={`font-semibold text-sm truncate ${isDark ? 'text-slate-100' : 'text-slate-800'}`}>{user?.full_name}</p><p className="text-xs truncate mt-0.5 text-slate-400">{user?.email}</p>{shownIdentity(user) && <span className="inline-block mt-1 px-1.5 py-0.5 text-[9.5px] font-bold uppercase tracking-wider text-white" style={{ background: IDENTITY[shownIdentity(user)].color }}>{IDENTITY[shownIdentity(user)].label}</span>}</div></div></div><div className="p-1.5"><motion.button onClick={() => { setUserMenuOpen(false); navigate('/settings'); }} whileHover={{ x: 2 }} transition={springSnap} className={`w-full flex items-center gap-3 px-3 py-2 rounded-xl text-sm font-medium transition-colors mb-0.5 ${isDark ? 'text-slate-300 hover:bg-slate-700' : 'text-slate-600 hover:bg-slate-50'}`}><Settings className="h-4 w-4 flex-shrink-0" /> Settings</motion.button><motion.button onClick={() => { setUserMenuOpen(false); setSwitchOpen(true); }} whileHover={{ x: 2 }} transition={springSnap} className={`w-full flex items-center gap-3 px-3 py-2 rounded-xl text-sm font-medium transition-colors mb-0.5 ${isDark ? 'text-slate-300 hover:bg-slate-700' : 'text-slate-600 hover:bg-slate-50'}`}><Building2 className="h-4 w-4 flex-shrink-0" /> Switch organisation</motion.button><motion.button onClick={handleLogout} whileHover={{ x: 2 }} transition={springSnap} className={`w-full flex items-center gap-3 px-3 py-2.5 rounded-xl text-sm font-medium transition-colors ${isDark ? 'text-red-400 hover:bg-red-900/30' : 'text-red-600 hover:bg-red-50'}`}><LogOut className="h-4 w-4 flex-shrink-0" /> Sign out</motion.button></div></motion.div>}</AnimatePresence></div></div></div></header><div id="top-module-switcher-bar" className="top-module-switcher fixed left-0 right-0 z-[44] flex items-center px-2 sm:px-4 overflow-x-auto overflow-y-hidden slim-scroll" data-active-module={activeSectionId} style={{ top: HEADER_H, height: SECTION_BAR_H, background: isDark ? '#0b1329' : '#ffffff', borderBottom: isDark ? '1px solid #1e293b' : '1px solid #e2e8f0', borderTop: `2.5px solid ${isDark ? (currentMeta?.colorDark || '#3B82F6') : (currentMeta?.color || '#2563EB')}`, transition: 'border-top-color 0.25s ease, background-color 0.2s ease' }}><div className="flex items-center h-full gap-0.5 sm:gap-1 min-w-0 overflow-x-auto slim-scroll" style={{ flex: '1 1 auto' }}>{renderSectionTabs(LEFT_SECTIONS)}</div><div aria-hidden="true" className="flex-1 min-w-[4px]" style={{ flex: '0 1 9999px' }} /><div className="flex items-center h-full gap-0.5 sm:gap-1 flex-shrink-0 min-w-max">{renderSectionTabs(RIGHT_SECTIONS)}{canHaveWindows && <button type="button" onClick={() => setGuideOpen(true)} title="Windows guide" aria-label="Windows guide" className={`flex items-center gap-1.5 h-[32px] px-2 text-[13px] font-medium whitespace-nowrap ${isDark ? 'text-slate-300 hover:bg-slate-800' : 'text-slate-600 hover:bg-slate-100'}`}><Columns2 className="h-4 w-4" />{viewportWidth >= 1500 && 'Windows guide'}</button>}<ModuleTabCustomizer isDark={isDark} hidden={tabPrefs.hidden} activeId={activeSectionId}
            groups={[{ key: 'left', ids: LEFT_SECTIONS, title: 'Modules' }, { key: 'right', ids: RIGHT_SECTIONS, title: 'Admin & settings' }].map((g) => ({
              key: g.key, title: g.title,
              tabs: orderedGroup(g.ids).filter(tabAvailable).map((id) => ({ id, label: SECTION_META[id].label, icon: SECTION_META[id].icon, color: isDark ? SECTION_META[id].colorDark : SECTION_META[id].color, groupIds: g.ids })),
            })).filter((g) => g.tabs.length)}
            onMove={(id, step) => {
              const groupIds = LEFT_SECTIONS.includes(id) ? LEFT_SECTIONS : RIGHT_SECTIONS;
              const full = orderedGroup(groupIds).filter(tabAvailable);
              const i = full.indexOf(id); const j = i + step;
              if (i < 0 || j < 0 || j >= full.length) return;
              const all = orderedGroup(groupIds);
              const target = full[j];
              saveGroupOrder(groupIds, step < 0 ? moveTab(all, id, target) : moveTab(all, id, all[all.indexOf(target) + 1] ?? null));
            }}
            onToggleHidden={(id) => tabPrefs.setHidden(tabPrefs.hidden.includes(id) ? tabPrefs.hidden.filter((x) => x !== id) : [...tabPrefs.hidden, id])}
            onReset={() => tabPrefs.reset()} /></div></div><div className="transition-all duration-300 ease-in-out" style={{ marginLeft: offsetPx, paddingTop: TOTAL_HEADER_H, minWidth: 0, maxWidth: '100%', overflowX: 'hidden' }}><main ref={mainRef} style={{ ...(pageInApp ? {} : { display: 'none' }), padding: 'clamp(0.75rem, 1.5vw, 1.5rem)', position: 'relative', height: `calc(100vh - ${TOTAL_HEADER_H}px)`, overflowY: 'auto', overflowX: 'auto', WebkitOverflowScrolling: 'touch' }}><div className="mx-auto w-full min-w-0" style={{ maxWidth: 'var(--content-max, 1400px)' }}><div className="w-full min-w-0">{pageInApp ? children : null}</div></div></main></div>{canHaveWindows && <><WorkWindows box={workBox} nameOf={labelFor} dragged={draggedPage} onDropped={() => { setDragPath(null); setDragTab(null); setOverPath(null); }} mainRef={mainRef} /><WindowsGuide user={user?.id} box={workBox} ready open={guideOpen} onClose={() => setGuideOpen(false)} mainRef={mainRef} /></>}{canHaveWindows && <ModulePeek peek={peeking.peek} items={peekGroup ? orderedSidebarItems(peekGroup.id, buildVisibleItems(peekGroup.items, peekGroup.id)) : null} label={SECTION_META[peeking.peek?.id]?.label} dragging={Boolean(dragPath)} keep={peeking.keep} leave={peeking.leave} hide={peeking.hide} isDark={isDark} onOpen={(path) => { if (!openInLive(path)) navigate(path); }} onDrag={setDragPath} onDragEnd={() => { setDragPath(null); setOverPath(null); }} />}<EnterpriseSearchModal isOpen={searchOpen} onClose={() => setSearchOpen(false)} isDark={isDark} /><DesktopAppGate /><AgentUpdatePopup /><AICopilotDrawer isOpen={copilotOpen} onClose={() => setCopilotOpen(false)} isDark={isDark} user={user} /><SwitchAccountDialog open={switchOpen} onClose={() => setSwitchOpen(false)} /><CampaignDock /><MeetrixConsent /></div>;
};
function EnterpriseSearchModal({ isOpen, onClose, isDark }) { const navigate = useNavigate(); const [query, setQuery] = useState(''); const [category, setCategory] = useState('all'); const [data, setData] = useState(null); const [loading, setLoading] = useState(false); const [searched, setSearched] = useState(false); const [openClientId, setOpenClientId] = useState(null); const [profile, setProfile] = useState(null); const [profileLoading, setProfileLoading] = useState(false); const CATEGORIES = [{ key: 'all', label: 'All' }, { key: 'clients', label: 'Companies & People' }, { key: 'tasks', label: 'Tasks' }, { key: 'compliance', label: 'Compliance' }, { key: 'documents', label: 'Documents' }, { key: 'ledger', label: 'Invoices' }]; const runSearch = async (e, catOverride) => { if (e) e.preventDefault(); const q = query.trim(); if (!q) return; setLoading(true); setOpenClientId(null); setProfile(null); try { const { data: res } = await api.get('/v2/search', { params: { query: q, category: catOverride || category } }); setData(res || null); setSearched(true); } catch { toast.error('The search did not work. Please try again.'); setData(null); } finally { setLoading(false); } }; const openClient = async (clientId) => { if (!clientId) return; if (openClientId === clientId) { setOpenClientId(null); setProfile(null); return; } setOpenClientId(clientId); setProfile(null); setProfileLoading(true); try { const { data: res } = await api.get(`/v2/search/client/${clientId}`); setProfile(res); } catch { toast.error("Could not load this client's details"); setOpenClientId(null); } finally { setProfileLoading(false); } }; const goTo = (path, params) => { if (!path) return; const qs = params ? `?${new URLSearchParams(params).toString()}` : ''; onClose(); navigate(`${path}${qs}`); }; useEffect(() => { if (isOpen) { setQuery(''); setData(null); setSearched(false); setOpenClientId(null); setProfile(null); } }, [isOpen]); useEffect(() => { if (!isOpen) return undefined; const key = (e) => { if (e.key === 'Escape') onClose(); }; window.addEventListener('keydown', key); return () => window.removeEventListener('keydown', key); }, [isOpen, onClose]); if (!isOpen) return null; const groups = data ? [{ key: 'clients', label: 'Companies', icon: Building2, rows: data.clients || [] }, { key: 'individuals', label: 'Directors & Individuals', icon: Users, rows: data.individuals || [] }, { key: 'tasks', label: 'Tasks', icon: CheckSquare, rows: data.tasks || [] }, { key: 'compliance', label: 'Compliance', icon: ShieldCheck, rows: data.compliance || [] }, { key: 'documents', label: 'Documents', icon: FileText, rows: data.documents || [] }, { key: 'ledger_entries', label: 'Invoices', icon: Receipt, rows: data.ledger_entries || [] }].filter(g => g.rows.length > 0) : []; const total = data?.total ?? 0; const card = isDark ? 'bg-slate-950/60 border-slate-800' : 'bg-white border-slate-200'; const sub = isDark ? 'text-slate-400' : 'text-slate-500'; const strong = isDark ? 'text-slate-100' : 'text-slate-800'; return <div className="fixed inset-0 z-[300] flex items-start justify-center pt-[6%] px-4"><div className="absolute inset-0 bg-emerald-900/60 backdrop-blur-sm" onClick={onClose} /><div className={`relative w-full max-w-3xl rounded-2xl border p-5 shadow-2xl ${isDark ? 'bg-slate-900 border-slate-700 text-white' : 'bg-white border-slate-200 text-slate-800'}`}><div className="flex items-center justify-between mb-4 pb-2 border-b" style={{ borderColor: isDark ? '#334155' : '#f1f5f9' }}><div className="flex items-center gap-2"><Search className="h-5 w-5 text-blue-500" /><h3 className={`font-bold text-sm ${strong}`}>Universal Search</h3>{searched && !loading && <span className={`text-[11px] font-semibold ${sub}`}>{total} record{total === 1 ? '' : 's'}</span>}</div><button onClick={onClose} className="p-1 rounded-lg hover:bg-slate-100 dark:hover:bg-slate-800"><X className="h-4 w-4 text-slate-400" /></button></div><form onSubmit={(e) => runSearch(e)} className="flex gap-2 mb-3"><input autoFocus type="text" value={query} onChange={e => setQuery(e.target.value)} placeholder="Search a company, person, task, due date, document or invoice…" className={`flex-1 h-11 px-3 text-sm rounded-xl border focus:outline-none focus:ring-2 focus:ring-blue-500 ${isDark ? 'bg-slate-950 border-slate-700 text-slate-100' : 'bg-slate-50 border-slate-200 text-slate-800'}`} /><Button type="submit" disabled={loading} className="h-11 px-5 rounded-xl bg-blue-600 hover:bg-blue-700 text-white font-bold text-xs cursor-pointer">{loading ? <Loader2 className="h-4 w-4 animate-spin" /> : 'Search'}</Button></form><div className="flex flex-wrap gap-1 mb-4 p-1 rounded-xl bg-slate-100 dark:bg-slate-950 w-fit">{CATEGORIES.map(cat => <button key={cat.key} type="button" onClick={() => { setCategory(cat.key); if (query.trim()) runSearch(null, cat.key); }} className={`px-3 py-1.5 rounded-lg text-xs font-bold transition-all cursor-pointer ${category === cat.key ? 'bg-blue-600 text-white shadow-sm' : isDark ? 'text-slate-400 hover:text-slate-200' : 'text-slate-500 hover:text-slate-700'}`}>{cat.label}</button>)}</div><div className="max-h-[55vh] overflow-y-auto slim-scroll space-y-4 pr-1">{loading ? <div className="flex flex-col items-center justify-center py-12"><Loader2 className="h-8 w-8 animate-spin text-blue-500 mb-2" /><p className={`text-xs font-semibold ${sub}`}>Searching your records…</p></div> : groups.length > 0 ? groups.map(g => { const Icon = g.icon; return <div key={g.key} className="space-y-2"><div className="flex items-center gap-2"><Icon className="h-3.5 w-3.5 text-blue-500" /><p className={`text-[11px] font-bold uppercase tracking-wide ${sub}`}>{g.label} · {g.rows.length}</p></div>{g.rows.map((r,i)=>{ const isClientRow=g.key==='clients'; const clientId=isClientRow?r.id:r.client_id; const expanded=isClientRow&&openClientId===r.id; return <div key={r.id||i} className={`rounded-xl border overflow-hidden ${card}`}><button type="button" onClick={()=>{if(isClientRow)return openClient(r.id);if(clientId)return openClient(clientId);return goTo(r.link,{q:r.title||query.trim()});}} className="w-full text-left p-3 flex items-start justify-between gap-3 hover:bg-blue-500/5 transition-colors cursor-pointer"><div className="min-w-0"><p className={`text-sm font-bold truncate ${strong}`}>{r.title}</p><p className={`text-[11px] mt-0.5 truncate ${sub}`}>{[r.subtitle,r.company_name&&r.company_name!==r.subtitle?r.company_name:null,r.din?`DIN ${r.din}`:null,r.gstin?`GSTIN ${r.gstin}`:null,r.pan?`PAN ${r.pan}`:null].filter(Boolean).join(' · ')}</p><div className="flex flex-wrap items-center gap-1.5 mt-1.5">{r.assigned_to_name&&<span className="px-2 py-0.5 rounded text-[10px] font-bold bg-blue-500/15 text-blue-500">Assigned: {r.assigned_to_name}</span>}{r.status&&<span className="px-2 py-0.5 rounded text-[10px] font-bold capitalize bg-slate-500/15 text-slate-500">{String(r.status).replace(/_/g,' ')}</span>}{r.due_date&&<span className="px-2 py-0.5 rounded text-[10px] font-bold bg-amber-500/15 text-amber-600">Due {String(r.due_date).slice(0,10)}</span>}{isClientRow&&<><span className="px-2 py-0.5 rounded text-[10px] font-bold bg-emerald-500/15 text-emerald-600">{r.task_count||0} tasks ({r.open_task_count||0} open)</span>{r.compliance_count>0&&<span className="px-2 py-0.5 rounded text-[10px] font-bold bg-indigo-500/15 text-indigo-500">{r.compliance_count||0} compliances ({r.pending_compliance_count||0} pending)</span>}</>}{r.amount!==undefined&&r.amount!==null&&<span className="px-2 py-0.5 rounded text-[10px] font-mono font-bold bg-blue-500/15 text-blue-500">₹{Number(r.amount).toLocaleString('en-IN')}</span>}</div></div><ChevronDown className={`h-4 w-4 shrink-0 mt-1 text-slate-400 transition-transform ${expanded?'rotate-180':''}`} /></button>{expanded&&<div className="border-t px-3 py-3 space-y-3" style={{borderColor:isDark?'#1e293b':'#f1f5f9'}}>{profileLoading?<div className="flex items-center gap-2 py-3"><Loader2 className="h-4 w-4 animate-spin text-blue-500" /><span className={`text-xs ${sub}`}>Loading full profile…</span></div>:profile?<><div className="grid grid-cols-2 md:grid-cols-3 gap-2">{[['Type',profile.client.client_type],['Assigned to',profile.client.assigned_to_name],['Status',profile.client.status],['Email',profile.client.email],['Phone',profile.client.phone],['GSTIN',profile.client.gstin],['PAN',profile.client.pan],['CIN / LLPIN',profile.client.cin],['City',[profile.client.city,profile.client.state].filter(Boolean).join(', ')].filter(Boolean)].map(([k,v])=><div key={k}><p className={`text-[10px] uppercase font-bold ${sub}`}>{k}</p><p className={`text-xs font-semibold break-words ${strong}`}>{v}</p></div>)}</div></>:null}</div>}</div>})}</div>; }) : searched ? <p className={`text-center py-8 text-xs ${sub}`}>No records found for “{query.trim()}”. Try a shorter part of the name, a GSTIN/PAN, or a DIN.</p> : <div className={`text-center py-8 text-xs space-y-1 ${sub}`}><p className="font-bold">Search anything in your office</p><p>· A company name — see who it's assigned to, its compliances and tasks</p><p>· A director or individual (name, DIN, phone, email)</p><p>· A task, due date, document, DSC or invoice number</p></div>}</div></div></div>; }
export default DashboardLayout;
