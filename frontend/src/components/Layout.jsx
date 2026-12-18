import React, { useState, useEffect, useCallback } from 'react';
import { Outlet, useLocation } from 'react-router-dom';
import { WifiOff, RefreshCw, Eye } from 'lucide-react';
import Sidebar from './Sidebar';
import Topbar from './Topbar';
import PageFooter from './PageFooter';
import ActiveJobsTray from './ActiveJobsTray';
import KeyboardShortcutsModal from './KeyboardShortcutsModal';
import GuideDrawer from './GuideDrawer';
import { ErrorBoundary } from '../ui';
import { useAuth } from '../context/AuthContext';
import { useI18n } from '../context/I18nContext';
import { useConnections } from '../context/ConnectionContext';
import { useActiveJobs } from '../context/ActiveJobsContext';
import { getServiceDisconnected, subscribeServiceHealth } from '../utils/queryCache';
import { getModuleAccess, getModuleForPath, getModuleLabel } from '../utils/permissions';

const ROUTE_TITLES = {
  '': 'Dashboard',
  'smartcare': 'SmartCare to OpenMRS 3',
  'data-management': 'Data Management',
  'dhis2-sync': 'DHIS2 Direct Sync',
  'dhis2-sync-scheduler': 'DHIS2 Sync Scheduler',
  'csv-import': 'DHIS2 Tracker Data Import',
  'metadata-import': 'Metadata Importer',
  'cleaning': 'Data Transformation',
  'analysis-export': 'Analytical Data Export',
  'data-export': 'Data Export for Syncing',
  'data-dictionary': 'Data Dictionary Generator',
  'redcap-import': 'DHIS to REDCap Sync',
  'ncf-nid-sync': 'NCF to NID Sync',
  'mother-neonate-linker': 'Mother-Neonate Linker',
  'interop': 'EMR-DHIS2 Pipelines',
  'o3': 'OpenMRS 3 Pipeline',
  'bahmni': 'Bahmni Pipeline',
  'mediator': 'Mediator Control',
  'scheduler': 'Sync Scheduler',
  'concepts': 'Concepts & Forms',
  '3x': 'OpenMRS 3.x Tools',
  'legacy21': 'Legacy 2.1 Tools',
  'hmis': 'HMIS Reporting',
  'rmh-report': 'HMIS RMH Report (01.2)',
  'nch-report': 'HMIS NCH Report (04.2)',
  'nicu-register': 'NICU Register',
  'delivery-register': 'Delivery Register',
  'moh-aggregate': 'MOH Aggregate Exporter',
  'server-management': 'Server Management',
  'db-backup': 'Database Backup',
  'db-restore': 'Database Restore',
  'jobs': 'Job Monitor',
  'guide': 'User Guide',
  'settings': 'Settings & Connections',
};

const DEFAULT_SIDEBAR_WIDTH = 280;
const MIN_SIDEBAR_WIDTH = 200;
const MAX_SIDEBAR_WIDTH = 460;

const clampSidebarWidth = (w) => {
  const num = Number(w);
  if (!Number.isFinite(num)) return DEFAULT_SIDEBAR_WIDTH;
  return Math.min(MAX_SIDEBAR_WIDTH, Math.max(MIN_SIDEBAR_WIDTH, Math.round(num)));
};

const Layout = () => {
  const { user, isAdmin, setActivePathname } = useAuth();
  const { t } = useI18n();
  const { fetchStatus } = useConnections();
  const { runningJobs } = useActiveJobs();
  const location = useLocation();

  // Keep AuthContext synchronized with active route for per-module Edit vs View checks
  useEffect(() => {
    if (typeof setActivePathname === 'function') {
      setActivePathname(location.pathname);
    }
  }, [location.pathname, setActivePathname]);

  const currentModuleKey = getModuleForPath(location.pathname);
  const currentAccessLevel = currentModuleKey ? getModuleAccess(user, currentModuleKey) : 'edit';
  const showReadOnlyNotice = Boolean(user && !isAdmin && currentModuleKey && currentAccessLevel === 'view');
  const [isMobileOpen, setIsMobileOpen] = useState(false);
  const [serviceOffline, setServiceOffline] = useState(() => getServiceDisconnected());
  const [retryingConn, setRetryingConn] = useState(false);
  const [isCollapsed, setIsCollapsed] = useState(() => {
    return localStorage.getItem('imnid_sidebar_collapsed') === 'true';
  });
  const [sidebarWidth, setSidebarWidth] = useState(() => {
    const saved = localStorage.getItem('imnid_sidebar_width');
    return saved ? clampSidebarWidth(saved) : DEFAULT_SIDEBAR_WIDTH;
  });

  useEffect(() => {
    return subscribeServiceHealth((offline) => setServiceOffline(offline));
  }, []);

  // Keep browser tab title synchronized with route & active background worker count
  useEffect(() => {
    if (typeof document === 'undefined') return;
    const segments = location.pathname.split('/').filter(Boolean);
    const leaf = segments[segments.length - 1] || '';
    const pageLabel = ROUTE_TITLES[leaf] || 'IMNID Hub';
    const prefix = runningJobs.length > 0 ? `● (${runningJobs.length}) ` : '';
    document.title = pageLabel === 'IMNID Hub' ? `${prefix}IMNID Hub` : `${prefix}${pageLabel} · IMNID Hub`;
  }, [location.pathname, runningJobs.length]);

  const handleRetryService = async () => {
    setRetryingConn(true);
    try {
      if (typeof fetchStatus === 'function') {
        await fetchStatus(false);
      }
    } finally {
      setRetryingConn(false);
    }
  };

  const handleToggleCollapse = useCallback((val) => {
    setIsCollapsed((prev) => {
      const next = typeof val === 'boolean' ? val : !prev;
      localStorage.setItem('imnid_sidebar_collapsed', String(next));
      return next;
    });
  }, []);

  // Global `[` keyboard shortcut to collapse/expand sidebar when not typing
  useEffect(() => {
    const onKeyDown = (e) => {
      if (e.metaKey || e.ctrlKey || e.altKey) return;
      const tag = (e.target?.tagName || '').toUpperCase();
      if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || e.target?.isContentEditable) return;
      if (e.key === '[') {
        e.preventDefault();
        handleToggleCollapse();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [handleToggleCollapse]);

  const handleSidebarWidthChange = (nextWidth) => {
    const clamped = clampSidebarWidth(nextWidth);
    setSidebarWidth(clamped);
    localStorage.setItem('imnid_sidebar_width', String(clamped));
  };

  return (
    <div className="flex h-screen overflow-hidden bg-app text-slate-800 dark:text-slate-100 transition-colors">
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-50 focus:px-4 focus:py-2 focus:rounded-xl focus:bg-teal-600 focus:text-white focus:text-xs focus:font-bold focus:shadow-lg"
      >
        {t('a11y.skipToMain', 'Skip to main content')}
      </a>

      {/* Full-Height Left Navigation Sidebar */}
      <Sidebar
        isMobileOpen={isMobileOpen}
        setIsMobileOpen={setIsMobileOpen}
        isCollapsed={isCollapsed}
        setIsCollapsed={handleToggleCollapse}
        sidebarWidth={sidebarWidth}
        onSidebarWidthChange={handleSidebarWidthChange}
      />

      {/* Right Workspace Column: Frosted Topbar + Luminous Ambient Canvas + Footer */}
      <div className="flex-1 flex flex-col min-w-0 min-h-0 overflow-hidden">
        <Topbar
          onMenuClick={() => setIsMobileOpen(true)}
          isCollapsed={isCollapsed}
          onToggleCollapse={() => handleToggleCollapse(!isCollapsed)}
        />

        {/* Reconnecting service notice (only appears if local backend becomes unreachable) */}
        {serviceOffline && (
          <div
            role="alert"
            className="bg-amber-50/95 dark:bg-amber-950/90 border-b border-amber-200 dark:border-amber-800 px-4 py-2 text-xs text-amber-900 dark:text-amber-200 flex items-center justify-center gap-3 z-20"
          >
            <span className="inline-flex items-center gap-1.5 font-semibold">
              <WifiOff className="w-3.5 h-3.5 text-amber-600 dark:text-amber-400" />
              Unable to reach the local IMNID Hub service. Background checks will retry automatically.
            </span>
            <button
              type="button"
              onClick={handleRetryService}
              disabled={retryingConn}
              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-amber-600 hover:bg-amber-700 text-white font-semibold text-[11px] transition-colors cursor-pointer disabled:opacity-60"
            >
              <RefreshCw className={`w-3 h-3 ${retryingConn ? 'animate-spin' : ''}`} />
              <span>{retryingConn ? 'Retrying...' : 'Retry Now'}</span>
            </button>
          </div>
        )}

        <div className="flex-1 flex flex-col min-w-0 overflow-y-auto imnid-app-canvas">
          <main id="main-content" tabIndex={-1} className="flex-1 px-4 sm:px-6 lg:px-8 py-6 lg:py-7 w-full focus:outline-none">
            <div className="w-full max-w-[1440px] mx-auto space-y-6">
              {showReadOnlyNotice && (
                <div
                  role="status"
                  className="flex flex-wrap items-center justify-between gap-2 px-4 py-3 rounded-2xl bg-sky-50/90 dark:bg-sky-950/40 border border-sky-200/80 dark:border-sky-800/70 text-xs text-sky-900 dark:text-sky-200 shadow-card"
                >
                  <span className="inline-flex items-center gap-2 font-medium">
                    <Eye className="w-4 h-4 text-sky-600 dark:text-sky-400 shrink-0" />
                    <span>
                      <strong>View-Only Access</strong> on {getModuleLabel(currentModuleKey)} — monitoring and previews are enabled, while sync/edit actions are disabled.
                    </span>
                  </span>
                </div>
              )}
              <div key={location.pathname} className="animate-in fade-in duration-150">
                <ErrorBoundary key={location.pathname}>
                  <Outlet />
                </ErrorBoundary>
              </div>
            </div>
          </main>
          <PageFooter />
        </div>
      </div>

      <ActiveJobsTray />
      <KeyboardShortcutsModal />
      <GuideDrawer />
    </div>
  );
};

export default Layout;
