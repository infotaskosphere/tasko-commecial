import React from 'react';
import { useNavigate, useLocation } from 'react-router-dom';
import { Building2, Users, FileText, MessageSquare, Settings, ExternalLink, ChevronRight, Link2, ArrowLeft, SlidersHorizontal, Loader2, KeyRound } from 'lucide-react';
import { motion } from 'framer-motion';
import { useDark } from '@/hooks/useDark.jsx';
import { useDocumentUploads } from '@/contexts/DocumentUploadContext.jsx';

const COLORS = {
  deepBlue:     '#0D3B66',
  mediumBlue:   '#1F6FB2',
  emeraldGreen: '#1FAF5A',
  lightGreen:   '#5CCB5F',
};

const GRADIENT = `linear-gradient(135deg, ${COLORS.deepBlue} 0%, ${COLORS.mediumBlue} 60%, #1a8fcc 100%)`;

const NAV_ITEMS = [
  { path: '/client-portal-manager',                icon: Building2,          label: 'Overview'            },
  { path: '/client-portal-manager/clients',        icon: Users,              label: 'Clients'             },
  { path: '/client-portal-manager/documents',      icon: FileText,           label: 'Documents'           },
  { path: '/client-portal-manager/smart-connect',  icon: Link2,              label: 'Smart Connect'       },
  { path: '/client-portal-manager/messages',       icon: MessageSquare,      label: 'Messages'            },
  { path: '/client-portal-manager/password-reset', icon: KeyRound,          label: 'Password Reset'      },
  { path: '/client-portal-manager/settings',       icon: Settings,           label: 'Client Portal Setting' },
  { path: '/client-portal-manager/advanced-settings', icon: SlidersHorizontal, label: 'Advanced Settings' },
];

const springSnap = { type: 'spring', stiffness: 500, damping: 28 };

/**
 * ClientPortalHeader
 * A branded header strip that appears at the top of all Client Portal Manager pages.
 * Provides sub-navigation, breadcrumb context, and a quick-link to the live portal.
 */
const ClientPortalHeader = ({ title, subtitle, actions }) => {
  const navigate  = useNavigate();
  const location  = useLocation();
  const isDark = useDark();
  const { items: uploadItems } = useDocumentUploads();
  const activeUploadCount = uploadItems.filter((i) => i.status === 'queued' || i.status === 'uploading').length;

  return (
    <div className="mb-6 -mx-0">
      {/* ── Banner ──────────────────────────────────────────────────────── */}
      <div
        className="app-page-header relative rounded-2xl overflow-hidden mb-4 border border-slate-200/80 shadow-sm"
        style={{ background: GRADIENT }}
      >
        <div className="absolute inset-0 opacity-10 pointer-events-none" style={{ backgroundImage: 'radial-gradient(circle at 80% 20%, white 0%, transparent 60%)' }} />

        <div className="relative px-4 sm:px-6 pt-4 sm:pt-5 pb-4 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
          {/* Left: back + icon + text */}
          <div className="flex items-center gap-3 sm:gap-4 min-w-0 w-full sm:w-auto">
            <motion.button
              type="button"
              onClick={() => navigate(-1)}
              whileHover={{ scale: 1.05 }}
              whileTap={{ scale: 0.95 }}
              transition={springSnap}
              title="Back"
              className="w-10 h-10 rounded-xl bg-white/15 hover:bg-white/25 flex items-center justify-center flex-shrink-0 shadow-sm border border-white/20 hover:border-white/40 transition-all"
            >
              <ArrowLeft className="h-4 w-4 text-white" />
            </motion.button>
            <div className="w-10 h-10 rounded-xl bg-white/15 border border-white/20 flex items-center justify-center flex-shrink-0">
              <Building2 className="h-5 w-5 text-white" />
            </div>
            <div className="min-w-0 flex-1">
              {/* breadcrumb */}
              <div className="flex items-center gap-1.5 mb-1">
                <span className="text-white/50 text-[10px] font-bold uppercase tracking-widest">Admin</span>
                <ChevronRight className="h-3 w-3 text-white/30" />
                <span className="text-white/70 text-[10px] font-bold uppercase tracking-widest">Client Portal</span>
              </div>
              <h1 className="text-2xl font-bold text-white leading-tight tracking-tight truncate">
                {title || 'Client Portal Manager'}
              </h1>
              {subtitle && (
                <p className="text-blue-200 text-sm mt-0.5 truncate">{subtitle}</p>
              )}
            </div>
          </div>

          {/* Right: actions + live portal link */}
          <div className="grid grid-flow-col auto-cols-[minmax(0,1fr)] gap-2 w-full sm:w-auto sm:min-w-[440px]
            [&>*]:h-[38px] [&>*]:justify-center [&>*]:rounded-none [&>*]:bg-white/10 [&>*]:border [&>*]:border-white/25
            [&>*]:text-white [&>*]:text-sm [&>*]:font-semibold [&>*:hover]:bg-white/20">
            {actions}
            <motion.a
              href="/client-portal"
              target="_blank"
              rel="noopener noreferrer"
              whileHover={{ scale: 1.03 }}
              whileTap={{ scale: 0.97 }}
              transition={springSnap}
              className="flex items-center gap-1.5 px-3.5 transition-all"
            >
              <ExternalLink className="h-3.5 w-3.5" />
              <span>View Live Portal</span>
            </motion.a>
          </div>
        </div>

      </div>

      {/* ── Sub-nav — below the header, same tab bar as the rest of the app ── */}
        <div
          className={`grid grid-flow-col auto-cols-fr overflow-x-auto rounded-2xl border shadow-sm ${isDark ? 'bg-slate-800 border-slate-700' : 'bg-white border-slate-200'}`}
          style={{ scrollbarWidth: 'none' }}
        >
          {NAV_ITEMS.map((item) => {
            const Icon     = item.icon;
            const isActive = location.pathname === item.path ||
              (item.path !== '/client-portal-manager' &&
               location.pathname.startsWith(item.path));
            const showUploadBadge = item.path === '/client-portal-manager/documents' && activeUploadCount > 0;

            return (
              <motion.button
                key={item.path}
                onClick={() => navigate(item.path)}
                whileTap={{ scale: 0.96 }}
                transition={springSnap}
                className={`relative flex items-center justify-center gap-1.5 h-11 px-3 text-xs font-semibold whitespace-nowrap transition-colors border-r last:border-r-0 ${isDark ? 'border-slate-700' : 'border-slate-200'} ${
                  isActive
                    ? 'text-white'
                    : isDark ? 'text-slate-300 hover:bg-slate-700' : 'text-slate-600 hover:bg-slate-50'
                }`}
                style={isActive ? { background: COLORS.deepBlue } : undefined}
              >
                <Icon className="h-3.5 w-3.5 flex-shrink-0" />
                {item.label}
                {showUploadBadge && (
                  <span
                    title={`${activeUploadCount} file(s) uploading in the background`}
                    className={`ml-0.5 inline-flex items-center gap-1 text-[10px] font-bold px-1.5 py-0.5 rounded-full ${
                      isActive ? 'bg-white/20 text-white' : 'bg-blue-100 text-blue-700'
                    }`}
                  >
                    <Loader2 className="h-2.5 w-2.5 animate-spin" /> {activeUploadCount}
                  </span>
                )}
              </motion.button>
            );
          })}
        </div>
    </div>
  );
};

export default ClientPortalHeader;
