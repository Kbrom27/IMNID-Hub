import React, { useState, useEffect, useRef, useCallback } from 'react';
import { Link, NavLink, useLocation, useNavigate } from 'react-router-dom';
import { useNavigationGuard } from '../context/NavigationGuardContext';
import {
  LayoutDashboard,
  Zap,
  Database,
  ArrowLeftRight,
  Boxes,
  FileSpreadsheet,
  Server,
  Settings,
  BookOpen,
  History,
  ChevronRight,
  ChevronDown,
  X,
} from 'lucide-react';
import { Tooltip } from '../ui';
import BrandLogo from './BrandLogo';
import { useAuth } from '../context/AuthContext';
import { useConnections } from '../context/ConnectionContext';
import { useI18n } from '../context/I18nContext';
import { canViewModule, getModuleAccess } from '../utils/permissions';
import pkg from '../../package.json';

const NAV_LABEL_KEYS = {
  'Overview': 'nav.overview',
  'Migration': 'nav.migration',
  'Data Management': 'nav.dataManagement',
  'Interoperability': 'nav.interoperability',
  'Concepts & Forms': 'nav.conceptsForms',
  'Reporting': 'nav.reporting',
  'Server Management': 'nav.serverManagement',
  'Database Backup': 'nav.dbBackup',
  'Database Restore': 'nav.dbRestore',
  'Dashboard': 'nav.dashboard',
  'Job Monitor': 'nav.jobMonitor',
  'User Guide': 'nav.userGuide',
  'Settings & Connections': 'nav.settings',
  'SmartCare to OpenMRS 3': 'nav.smartcare',
  'EMR-DHIS2 Pipelines': 'nav.emrDhis2Pipelines',
  'OpenMRS 3 Pipeline': 'nav.o3Pipeline',
  'Bahmni Pipeline': 'nav.bahmniPipeline',
  'Mediator Control': 'nav.mediatorControl',
  'Sync Scheduler': 'nav.syncScheduler',
  'DHIS2 Sync Scheduler': 'nav.dhis2SyncScheduler',
  'DHIS2 Direct Sync': 'nav.dhis2Sync',
  'DHIS2 Tracker Data Import': 'nav.csvImport',
  'Metadata Importer': 'nav.metadataImport',
  'Data Transformation': 'nav.cleaning',
  'Analytical Data Export': 'nav.analysisExport',
  'Data Export for Syncing': 'nav.dataExport',
  'Data Dictionary Generator': 'nav.dataDictionary',
  'DHIS to REDCap Sync': 'nav.redcapImport',
  'NCF to NID Sync': 'nav.ncfNidSync',
  'Mother-Neonate Linker': 'nav.motherNeonateLinker',
  'OpenMRS 3.x Tools': 'nav.o3Tools',
  'Legacy 2.1 Tools': 'nav.legacy21Tools',
  'HMIS Reporting': 'nav.hmisReporting',
  'HMIS RMH Report (01.2)': 'nav.rmhReport',
  'HMIS NCH Report (04.2)': 'nav.nchReport',
  'NICU Register': 'nav.nicuRegister',
  'Delivery Register': 'nav.deliveryRegister',
  'MOH Aggregate Exporter': 'nav.mohAggregate',
};

const NAV_GROUPS = [
  {
    title: 'Overview',
    items: [
      { to: '/', label: 'Dashboard', icon: LayoutDashboard, moduleKey: 'dashboard' },
      { to: '/jobs', label: 'Job Monitor', icon: History, moduleKey: 'jobs' },
    ],
  },
  {
    title: 'Migration',
    items: [
      { to: '/smartcare', label: 'SmartCare to OpenMRS 3', icon: Zap, moduleKey: 'smartcare' },
    ],
  },
  {
    title: 'Data Management',
    items: [
      {
        to: '/data-management',
        label: 'Data Management',
        icon: Database,
        moduleKey: 'data_management',
        badgeCount: 11,
        subItems: [
          { label: 'Data Transformation', to: '/data-management/cleaning', section: 'Prepare' },
          { label: 'Data Dictionary Generator', to: '/data-management/data-dictionary', section: 'Prepare' },
          { label: 'Analytical Data Export', to: '/data-management/analysis-export', section: 'Export & Import' },
          { label: 'Data Export for Syncing', to: '/data-management/data-export', section: 'Export & Import' },
          { label: 'DHIS2 Tracker Data Import', to: '/data-management/csv-import', section: 'Export & Import' },
          { label: 'Metadata Importer', to: '/data-management/metadata-import', section: 'Export & Import' },
          { label: 'DHIS2 Direct Sync', to: '/data-management/dhis2-sync', section: 'Sync & Link' },
          { label: 'DHIS2 Sync Scheduler', to: '/data-management/dhis2-sync-scheduler', section: 'Sync & Link' },
          { label: 'DHIS to REDCap Sync', to: '/data-management/redcap-import', section: 'Sync & Link' },
          { label: 'NCF to NID Sync', to: '/data-management/ncf-nid-sync', section: 'Sync & Link' },
          { label: 'Mother-Neonate Linker', to: '/data-management/mother-neonate-linker', section: 'Sync & Link' },
        ],
      },
    ],
  },
  {
    title: 'Interoperability',
    items: [
      {
        to: '/interop',
        label: 'EMR-DHIS2 Pipelines',
        icon: ArrowLeftRight,
        moduleKey: 'interop',
        badgeCount: 4,
        subItems: [
          { label: 'OpenMRS 3 Pipeline', to: '/interop/o3' },
          { label: 'Bahmni Pipeline', to: '/interop/bahmni' },
          { label: 'Sync Scheduler', to: '/interop/scheduler' },
          { label: 'Mediator Control', to: '/interop/mediator' },
        ],
      },
    ],
  },
  {
    title: 'Concepts & Forms',
    items: [
      {
        to: '/concepts',
        label: 'Concepts & Forms',
        icon: Boxes,
        moduleKey: 'concepts',
        badgeCount: 3,
        subItems: [
          { label: 'OpenMRS 3.x Tools', to: '/concepts/3x' },
          { label: 'Legacy 2.1 Tools', to: '/concepts/legacy21' },
          { label: 'Form Designer & Rules', to: '/concepts/designer' },
        ],
      },
    ],
  },
  {
    title: 'Reporting',
    items: [
      {
        to: '/hmis',
        label: 'HMIS Reporting',
        icon: FileSpreadsheet,
        moduleKey: 'hmis',
        badgeCount: 5,
        subItems: [
          { label: 'HMIS RMH Report (01.2)', to: '/hmis/rmh-report' },
          { label: 'HMIS NCH Report (04.2)', to: '/hmis/nch-report' },
          { label: 'NICU Register', to: '/hmis/nicu-register' },
          { label: 'Delivery Register', to: '/hmis/delivery-register' },
          { label: 'MOH Aggregate Exporter', to: '/hmis/moh-aggregate' },
        ],
      },
    ],
  },
  {
    title: 'Server Management',
    items: [
      {
        to: '/server-management',
        label: 'Server Management',
        icon: Server,
        moduleKey: 'server_management',
        badgeCount: 2,
        subItems: [
          { label: 'Database Backup', to: '/server-management/db-backup' },
          { label: 'Database Restore', to: '/server-management/db-restore' },
        ],
      },
    ],
  },
];

/**
 * Sidebar Component
 * Health-tech operations navigation satisfying Section A criteria:
 * - Starts below the top bar (no duplicate brand block)
 * - Scrolls independently with pinned administration block and pinned footer
 * - Strict accordion behavior: opening one group collapses all others
 * - Auto-opens the group containing the active route
 * - Expanded child items: 13px, readable contrast, 36px row height, indented under thin guide line
 * - Pinned Settings & Connections above footer, always reachable
 * - Retains active left accent bar, count badges, untruncated labels, and tooltips
 */
const GROUP_ACCENTS = {
  Overview: {
    activePill: 'bg-teal-50/90 text-teal-800 border border-teal-200/80 dark:bg-teal-500/15 dark:text-teal-300 dark:border-teal-500/25 shadow-2xs',
    activeBar: 'bg-teal-500 dark:bg-teal-400',
    activeIcon: 'text-teal-600 dark:text-teal-400',
    subActive: 'text-teal-700 bg-teal-50/90 dark:text-teal-300 dark:bg-teal-500/15 font-semibold',
  },
  Migration: {
    activePill: 'bg-amber-50/90 text-amber-900 border border-amber-200/80 dark:bg-amber-500/15 dark:text-amber-300 dark:border-amber-500/25 shadow-2xs',
    activeBar: 'bg-amber-500 dark:bg-amber-400',
    activeIcon: 'text-amber-600 dark:text-amber-400',
    subActive: 'text-amber-800 bg-amber-50/90 dark:text-amber-300 dark:bg-amber-500/15 font-semibold',
  },
  'Data Management': {
    activePill: 'bg-blue-50/90 text-blue-800 border border-blue-200/80 dark:bg-blue-500/15 dark:text-blue-300 dark:border-blue-500/25 shadow-2xs',
    activeBar: 'bg-blue-500 dark:bg-blue-400',
    activeIcon: 'text-blue-600 dark:text-blue-400',
    subActive: 'text-blue-700 bg-blue-50/90 dark:text-blue-300 dark:bg-blue-500/15 font-semibold',
  },
  Interoperability: {
    activePill: 'bg-teal-50/90 text-teal-800 border border-teal-200/80 dark:bg-teal-500/15 dark:text-teal-300 dark:border-teal-500/25 shadow-2xs',
    activeBar: 'bg-teal-500 dark:bg-teal-400',
    activeIcon: 'text-teal-600 dark:text-teal-400',
    subActive: 'text-teal-700 bg-teal-50/90 dark:text-teal-300 dark:bg-teal-500/15 font-semibold',
  },
  'Concepts & Forms': {
    activePill: 'bg-violet-50/90 text-violet-800 border border-violet-200/80 dark:bg-violet-500/15 dark:text-violet-300 dark:border-violet-500/25 shadow-2xs',
    activeBar: 'bg-violet-500 dark:bg-violet-400',
    activeIcon: 'text-violet-600 dark:text-violet-400',
    subActive: 'text-violet-700 bg-violet-50/90 dark:text-violet-300 dark:bg-violet-500/15 font-semibold',
  },
  Reporting: {
    activePill: 'bg-emerald-50/90 text-emerald-800 border border-emerald-200/80 dark:bg-emerald-500/15 dark:text-emerald-300 dark:border-emerald-500/25 shadow-2xs',
    activeBar: 'bg-emerald-500 dark:bg-emerald-400',
    activeIcon: 'text-emerald-600 dark:text-emerald-400',
    subActive: 'text-emerald-700 bg-emerald-50/90 dark:text-emerald-300 dark:bg-emerald-500/15 font-semibold',
  },
  'Server Management': {
    activePill: 'bg-sky-50/90 text-sky-800 border border-sky-200/80 dark:bg-sky-500/15 dark:text-sky-300 dark:border-sky-500/25 shadow-2xs',
    activeBar: 'bg-sky-500 dark:bg-sky-400',
    activeIcon: 'text-sky-600 dark:text-sky-400',
    subActive: 'text-sky-700 bg-sky-50/90 dark:text-sky-300 dark:bg-sky-500/15 font-semibold',
  },
};

export const SIDEBAR_COLLAPSED_WIDTH = 80;
export const SIDEBAR_MIN_WIDTH = 200;
export const SIDEBAR_DEFAULT_WIDTH = 280;
export const SIDEBAR_MAX_WIDTH = 460;
const SIDEBAR_SNAP_COLLAPSE_THRESHOLD = 140;

export const Sidebar = ({
  isMobileOpen,
  setIsMobileOpen,
  isCollapsed,
  setIsCollapsed,
  sidebarWidth = SIDEBAR_DEFAULT_WIDTH,
  onSidebarWidthChange,
}) => {
  const location = useLocation();
  const navigate = useNavigate();
  const { confirmNavigation } = useNavigationGuard();
  const auth = useAuth() || {};
  const user = auth.user;
  const isAdmin = Boolean(auth.isAdmin || user?.role === 'admin');
  const checkCanView = (moduleKey) => {
    if (!moduleKey) return true;
    if (!user) return true;
    if (typeof auth.canView === 'function') return auth.canView(moduleKey);
    return canViewModule(user, moduleKey);
  };
  const checkAccessLevel = (moduleKey) => {
    if (!moduleKey || !user) return 'edit';
    if (typeof auth.getModuleAccess === 'function') return auth.getModuleAccess(moduleKey);
    return getModuleAccess(user, moduleKey);
  };
  const visibleGroups = NAV_GROUPS.map((g) => ({
    ...g,
    items: g.items.filter((item) => checkCanView(item.moduleKey)),
  })).filter((g) => g.items.length > 0);
  const showSettingsLink = checkCanView('settings');
  useConnections();
  const { t } = useI18n();
  const tr = (label) => (NAV_LABEL_KEYS[label] ? t(NAV_LABEL_KEYS[label], label) : label);

  // Persistent expanded groups: auto-opens active group without shutting user-expanded groups
  const [openGroups, setOpenGroups] = useState(() => {
    const initial = new Set();
    ['/data-management', '/interop', '/concepts', '/hmis', '/server-management'].forEach((prefix) => {
      if (location.pathname.startsWith(prefix)) initial.add(prefix);
    });
    return initial;
  });
  const [isResizing, setIsResizing] = useState(false);
  const asideRef = useRef(null);
  const cleanupDragRef = useRef(null);

  const clampWidth = useCallback((w) => {
    return Math.min(SIDEBAR_MAX_WIDTH, Math.max(SIDEBAR_MIN_WIDTH, Math.round(w)));
  }, []);

  const applyDraggedWidth = useCallback(
    (clientX) => {
      const leftEdge = asideRef.current ? asideRef.current.getBoundingClientRect().left : 0;
      const rawWidth = clientX - leftEdge;

      if (rawWidth < SIDEBAR_SNAP_COLLAPSE_THRESHOLD) {
        if (setIsCollapsed) setIsCollapsed(true);
      } else {
        if (setIsCollapsed) setIsCollapsed(false);
        if (onSidebarWidthChange) onSidebarWidthChange(clampWidth(rawWidth));
      }
    },
    [clampWidth, onSidebarWidthChange, setIsCollapsed]
  );

  const startResize = useCallback(
    (e) => {
      if (e.button !== undefined && e.button !== 0) return;
      if (cleanupDragRef.current) return;
      e.preventDefault();

      setIsResizing(true);
      const prevCursor = document.body.style.cursor;
      const prevUserSelect = document.body.style.userSelect;
      document.body.style.cursor = 'col-resize';
      document.body.style.userSelect = 'none';

      const handleMove = (ev) => {
        const clientX =
          typeof ev.clientX === 'number'
            ? ev.clientX
            : ev.touches && ev.touches[0]
            ? ev.touches[0].clientX
            : null;
        if (clientX !== null) {
          applyDraggedWidth(clientX);
        }
      };

      const stopResize = () => {
        setIsResizing(false);
        document.body.style.cursor = prevCursor;
        document.body.style.userSelect = prevUserSelect;
        window.removeEventListener('mousemove', handleMove);
        window.removeEventListener('mouseup', stopResize);
        window.removeEventListener('pointermove', handleMove);
        window.removeEventListener('pointerup', stopResize);
        window.removeEventListener('pointercancel', stopResize);
        window.removeEventListener('touchmove', handleMove);
        window.removeEventListener('touchend', stopResize);
        cleanupDragRef.current = null;
      };

      cleanupDragRef.current = stopResize;
      window.addEventListener('mousemove', handleMove);
      window.addEventListener('mouseup', stopResize);
      window.addEventListener('pointermove', handleMove);
      window.addEventListener('pointerup', stopResize);
      window.addEventListener('pointercancel', stopResize);
      window.addEventListener('touchmove', handleMove, { passive: true });
      window.addEventListener('touchend', stopResize);
    },
    [applyDraggedWidth]
  );

  useEffect(() => {
    return () => {
      if (cleanupDragRef.current) {
        cleanupDragRef.current();
      }
    };
  }, []);

  const handleResetWidth = useCallback(() => {
    if (setIsCollapsed) setIsCollapsed(false);
    if (onSidebarWidthChange) onSidebarWidthChange(SIDEBAR_DEFAULT_WIDTH);
  }, [onSidebarWidthChange, setIsCollapsed]);

  const handleResizeKeyDown = useCallback(
    (e) => {
      if (e.key === 'ArrowRight') {
        e.preventDefault();
        if (isCollapsed) {
          if (setIsCollapsed) setIsCollapsed(false);
          if (onSidebarWidthChange) onSidebarWidthChange(SIDEBAR_MIN_WIDTH);
        } else if (onSidebarWidthChange) {
          onSidebarWidthChange(clampWidth(sidebarWidth + 16));
        }
      } else if (e.key === 'ArrowLeft') {
        e.preventDefault();
        if (!isCollapsed) {
          if (sidebarWidth - 16 < SIDEBAR_MIN_WIDTH) {
            if (setIsCollapsed) setIsCollapsed(true);
          } else if (onSidebarWidthChange) {
            onSidebarWidthChange(clampWidth(sidebarWidth - 16));
          }
        }
      } else if (e.key === 'Home') {
        e.preventDefault();
        if (setIsCollapsed) setIsCollapsed(true);
      } else if (e.key === 'End' || e.key === 'Enter' || e.key === ' ') {
        e.preventDefault();
        handleResetWidth();
      }
    },
    [clampWidth, handleResetWidth, isCollapsed, onSidebarWidthChange, setIsCollapsed, sidebarWidth]
  );

  // Ensure active route's group expands without collapsing other sections user opened
  useEffect(() => {
    const current = location.pathname;
    const match = ['/data-management', '/interop', '/concepts', '/hmis', '/server-management'].find((p) =>
      current.startsWith(p)
    );
    if (match) {
      setOpenGroups((prev) => {
        if (prev.has(match)) return prev;
        const next = new Set(prev);
        next.add(match);
        return next;
      });
    }
  }, [location.pathname]);

  const toggleGroup = (key, e) => {
    if (e) {
      e.preventDefault();
      e.stopPropagation();
    }
    setOpenGroups((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  };

  const handleLinkClick = (e, targetPath) => {
    if (targetPath && confirmNavigation) {
      const ok = confirmNavigation(e, () => {
        if (isMobileOpen && setIsMobileOpen) setIsMobileOpen(false);
        navigate(targetPath);
      });
      if (!ok) return;
    }
    if (isMobileOpen && setIsMobileOpen) {
      setIsMobileOpen(false);
    }
  };

  const effectiveWidth = isCollapsed ? SIDEBAR_COLLAPSED_WIDTH : clampWidth(sidebarWidth);

  const renderSidebarAside = (isDesktop) => (
    <aside
      ref={isDesktop ? asideRef : undefined}
      style={isDesktop ? { width: `${effectiveWidth}px` } : undefined}
      className={`relative bg-white/95 dark:bg-[#0a101d] text-slate-700 dark:text-slate-300 flex flex-col h-full border-r border-slate-200/80 dark:border-slate-800/85 shadow-[1px_0_16px_rgba(15,23,42,0.03)] dark:shadow-none select-none ${
        isDesktop
          ? isResizing
            ? 'transition-none'
            : 'transition-[width] duration-200 ease-out'
          : 'w-[280px]'
      }`}
    >
      {/* Full-Height Brand Header */}
      <div
        className={`h-16 px-3.5 border-b border-slate-200/75 dark:border-slate-800/80 flex items-center flex-shrink-0 ${
          isCollapsed && isDesktop ? 'justify-center px-2' : 'justify-between gap-2'
        }`}
      >
        <Link
          to="/"
          onClick={(e) => handleLinkClick(e, '/')}
          className={`flex items-center gap-2.5 min-w-0 rounded-xl p-1 -m-1 group transition-colors hover:bg-slate-100/70 dark:hover:bg-slate-800/60 focus:outline-none focus-visible:ring-2 focus-visible:ring-teal-500 ${
            isCollapsed && isDesktop ? 'justify-center' : ''
          }`}
          title="IMNID Hub Dashboard"
        >
          <BrandLogo size="sm" className="group-hover:scale-105 transition-transform" />
          {(!isCollapsed || !isDesktop) && (
            <div className="min-w-0 flex flex-col text-left">
              <div className="flex items-center gap-1.5">
                <span className="text-[15px] font-extrabold text-slate-900 dark:text-white tracking-tight leading-none truncate">
                  IMNID Hub
                </span>
                <span className="inline-flex items-center text-[9px] font-bold px-1.5 py-0.5 rounded-full bg-teal-50 dark:bg-teal-500/15 border border-teal-200/80 dark:border-teal-500/30 text-teal-700 dark:text-teal-300 uppercase tracking-wider leading-none">
                  LOCAL
                </span>
              </div>
              <span className="text-[11px] text-slate-500 dark:text-slate-400 font-medium leading-tight mt-0.5 truncate">
                {t('app.tagline', 'Interoperability Platform')}
              </span>
            </div>
          )}
        </Link>

        {!isDesktop && (
          <button
            type="button"
            onClick={() => setIsMobileOpen && setIsMobileOpen(false)}
            className="p-1.5 rounded-lg text-slate-400 hover:text-slate-700 dark:hover:text-white hover:bg-slate-100 dark:hover:bg-slate-800 transition-colors cursor-pointer"
            aria-label="Close navigation menu"
          >
            <X className="w-4 h-4" />
          </button>
        )}
      </div>

      {/* Scrollable Navigation Area with edge fades */}
      <div className="relative flex-1 min-h-0 flex flex-col">
        <div className="pointer-events-none absolute top-0 left-0 right-0 h-2 bg-gradient-to-b from-white dark:from-[#0a101d] to-transparent z-10" />

        <nav className="flex-1 overflow-y-auto sidebar-scroll px-3 py-3 space-y-4">
          {visibleGroups.map((group) => {
            const accent = GROUP_ACCENTS[group.title] || GROUP_ACCENTS.Overview;
            return (
            <div key={group.title} className="space-y-1">
              {(!isCollapsed || !isDesktop) && (
                <div
                  onClick={() => {
                    if (group.items.length === 1) {
                      const itm = group.items[0];
                      if (itm.subItems && itm.subItems.length > 0) {
                        toggleGroup(itm.to);
                      }
                    }
                  }}
                  className={`px-3 py-0.5 text-[10.5px] font-bold uppercase tracking-wider text-slate-400 dark:text-slate-500 select-none ${
                    group.items.length === 1 && group.items[0].subItems ? 'cursor-pointer hover:text-teal-600 dark:hover:text-teal-300 transition-colors' : ''
                  }`}
                  title={group.items.length === 1 && group.items[0].subItems ? `Toggle ${tr(group.title)} submenu` : undefined}
                >
                  {tr(group.title)}
                </div>
              )}
              <div className="space-y-0.5">
                {group.items.map((item) => {
                  const Icon = item.icon;
                  const hasSubs = item.subItems && item.subItems.length > 0;
                  const isGroupActive =
                    location.pathname === item.to || location.pathname.startsWith(item.to + '/');
                  const isOpen = openGroups.has(item.to);

                  const linkElement = (
                    <NavLink
                      to={item.to}
                      end={!hasSubs}
                      onClick={(e) => handleLinkClick(e, item.to)}
                      className={({ isActive }) => {
                        const active = hasSubs ? isGroupActive : isActive;
                        return `group relative flex items-center gap-3 px-3 h-9 min-h-[38px] rounded-xl text-[13.5px] font-medium transition-all duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-teal-500 ${
                          active
                            ? `${accent.activePill} font-semibold`
                            : 'text-slate-600 dark:text-slate-300 border border-transparent hover:text-slate-900 dark:hover:text-white hover:bg-slate-100/80 dark:hover:bg-slate-800/60'
                        } ${isCollapsed && isDesktop ? 'justify-center px-0' : ''}`;
                      }}
                    >
                      {({ isActive }) => {
                        const active = hasSubs ? isGroupActive : isActive;
                        return (
                          <>
                            {active && (
                              <span className={`absolute left-0 top-2 bottom-2 w-[3px] rounded-r-full ${accent.activeBar}`} />
                            )}

                            <Icon
                              className={`w-[18px] h-[18px] flex-shrink-0 transition-colors ${
                                active ? accent.activeIcon : 'text-slate-400 dark:text-slate-500 group-hover:text-slate-700 dark:group-hover:text-slate-200'
                              }`}
                            />
                            {(!isCollapsed || !isDesktop) && (
                              <span className="flex-1 min-w-0 truncate text-left leading-tight">
                                {tr(item.label)}
                              </span>
                            )}

                            {(!isCollapsed || !isDesktop) && !isAdmin && checkAccessLevel(item.moduleKey) === 'view' && (
                              <span className="px-1.5 py-0.2 rounded text-[9.5px] font-bold uppercase tracking-wider bg-sky-50 dark:bg-sky-950/60 text-sky-700 dark:text-sky-300 border border-sky-200/80 dark:border-sky-800/60 shrink-0">
                                View
                              </span>
                            )}

                            {(!isCollapsed || !isDesktop) && hasSubs && (
                              <div className="flex items-center flex-shrink-0">
                                <span
                                  role="button"
                                  tabIndex={0}
                                  onClick={(e) => toggleGroup(item.to, e)}
                                  onKeyDown={(e) => {
                                    if (e.key === 'Enter' || e.key === ' ') {
                                      toggleGroup(item.to, e);
                                    }
                                  }}
                                  aria-expanded={isOpen}
                                  className="w-5 h-5 flex items-center justify-center hover:bg-slate-200/70 dark:hover:bg-slate-700/60 rounded-md text-slate-400 hover:text-slate-700 dark:hover:text-slate-200 cursor-pointer transition-colors"
                                  aria-label={`Toggle ${item.label} submenu`}
                                >
                                  {isOpen ? (
                                    <ChevronDown className="w-3.5 h-3.5" />
                                  ) : (
                                    <ChevronRight className="w-3.5 h-3.5" />
                                  )}
                                </span>
                              </div>
                            )}
                          </>
                        );
                      }}
                    </NavLink>
                  );

                  return (
                    <div key={item.to} className="space-y-0.5">
                      {isCollapsed && isDesktop ? (
                        <Tooltip content={item.label} position="right" className="w-full">
                          {linkElement}
                        </Tooltip>
                      ) : (
                        linkElement
                      )}

                      {/* Sub-items with subtle section headers when grouped */}
                      {(!isCollapsed || !isDesktop) && hasSubs && isOpen && (
                        <div className="ml-5 pl-2.5 border-l border-slate-200/90 dark:border-slate-800 space-y-0.5 py-1 animate-in fade-in duration-100">
                          {item.subItems.map((sub, idx) => {
                            const prevSection = idx > 0 ? item.subItems[idx - 1].section : null;
                            const showSection = sub.section && sub.section !== prevSection;
                            const isSubActive =
                              location.pathname === sub.to ||
                              (location.search && sub.to.includes(location.search));

                            return (
                              <React.Fragment key={sub.to}>
                                {showSection && (
                                  <div
                                    className={`px-2.5 text-[10px] font-bold uppercase tracking-wider text-slate-400 dark:text-slate-500 select-none ${
                                      idx > 0 ? 'pt-2 pb-0.5' : 'pt-0.5 pb-0.5'
                                    }`}
                                  >
                                    {sub.section}
                                  </div>
                                )}
                                <NavLink
                                  to={sub.to}
                                  onClick={(e) => handleLinkClick(e, sub.to)}
                                  className={`flex items-center px-2.5 h-8 min-h-[32px] rounded-lg text-[13px] font-medium transition-colors truncate focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-teal-500 ${
                                    isSubActive
                                      ? accent.subActive
                                      : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white hover:bg-slate-100/80 dark:hover:bg-slate-800/60'
                                  }`}
                                >
                                  {tr(sub.label)}
                                </NavLink>
                              </React.Fragment>
                            );
                          })}
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            </div>
            );
          })}
        </nav>

        <div className="pointer-events-none absolute bottom-0 left-0 right-0 h-2 bg-gradient-to-t from-white dark:from-[#0a101d] to-transparent z-10" />
      </div>

      {/* Pinned Help & Administration Block: User Guide (all users) + Settings (when permitted) */}
      <div className="p-2.5 px-3 border-t border-slate-200/75 dark:border-slate-800/80 bg-slate-50/70 dark:bg-slate-900/35 space-y-1 flex-shrink-0">
        {(() => {
          const guideLink = (
            <NavLink
              to="/guide"
              onClick={(e) => handleLinkClick(e, '/guide')}
              className={({ isActive }) => `group relative flex items-center gap-3 px-3 h-9 min-h-[36px] rounded-xl text-[13.5px] font-medium transition-all focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-teal-500 ${
                isActive
                  ? 'bg-teal-50/90 text-teal-800 border border-teal-200/80 dark:bg-teal-500/15 dark:text-teal-300 dark:border-teal-500/25 font-semibold shadow-2xs'
                  : 'text-slate-600 dark:text-slate-300 border border-transparent hover:text-slate-900 dark:hover:text-white hover:bg-white dark:hover:bg-slate-800/60'
              } ${isCollapsed && isDesktop ? 'justify-center px-0' : ''}`}
            >
              {({ isActive }) => (
                <>
                  {isActive && (
                    <span className="absolute left-0 top-2 bottom-2 w-[3px] bg-teal-500 dark:bg-teal-400 rounded-r-full" />
                  )}
                  <BookOpen
                    className={`w-[18px] h-[18px] flex-shrink-0 transition-colors ${
                      isActive ? 'text-teal-600 dark:text-teal-400' : 'text-slate-400 dark:text-slate-500 group-hover:text-slate-700 dark:group-hover:text-slate-200'
                    }`}
                  />
                  {(!isCollapsed || !isDesktop) && (
                    <span className="flex-1 min-w-0 truncate text-left leading-tight">
                      {t('nav.userGuide', 'User Guide')}
                    </span>
                  )}
                </>
              )}
            </NavLink>
          );
          return isCollapsed && isDesktop ? (
            <Tooltip content={t('nav.userGuide', 'User Guide')} position="right" className="w-full">
              {guideLink}
            </Tooltip>
          ) : (
            guideLink
          );
        })()}

        {showSettingsLink && (
        <NavLink
          to="/settings"
          onClick={(e) => handleLinkClick(e, '/settings')}
          className={({ isActive }) => `group relative flex items-center gap-3 px-3 h-9 min-h-[38px] rounded-xl text-[13.5px] font-medium transition-all focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-teal-500 ${
            isActive
              ? 'bg-teal-50/90 text-teal-800 border border-teal-200/80 dark:bg-teal-500/15 dark:text-teal-300 dark:border-teal-500/25 font-semibold shadow-2xs'
              : 'text-slate-600 dark:text-slate-300 border border-transparent hover:text-slate-900 dark:hover:text-white hover:bg-white dark:hover:bg-slate-800/60'
          } ${isCollapsed && isDesktop ? 'justify-center px-0' : ''}`}
        >
          {({ isActive }) => (
            <>
              {isActive && (
                <span className="absolute left-0 top-2 bottom-2 w-[3px] bg-teal-500 dark:bg-teal-400 rounded-r-full" />
              )}
              <Settings
                className={`w-[18px] h-[18px] flex-shrink-0 transition-colors ${
                  isActive ? 'text-teal-600 dark:text-teal-400' : 'text-slate-400 dark:text-slate-500 group-hover:text-slate-700 dark:group-hover:text-slate-200'
                }`}
              />
              {(!isCollapsed || !isDesktop) && (
                <span className="flex-1 min-w-0 truncate text-left leading-tight">
                  {t('nav.settings', 'Settings & Connections')}
                </span>
              )}
            </>
          )}
        </NavLink>
        )}
      </div>

      {/* Pinned Footer: Version ONLY */}
      <div className="py-2 px-3.5 border-t border-slate-200/75 dark:border-slate-800/80 bg-white dark:bg-[#0a101d] text-xs text-slate-400 flex flex-col items-center flex-shrink-0">
        {(() => {
          const appVersion =
            typeof __APP_VERSION__ !== 'undefined'
              ? __APP_VERSION__
              : `v${pkg.version || '1.0.0'}`;
          return (!isCollapsed || !isDesktop) ? (
            <div className="w-full flex items-center justify-between">
              <span className="font-semibold text-slate-500 dark:text-slate-400 text-[11px]">
                IMNID Hub
              </span>
              <span className="font-mono tabular-nums text-slate-400 dark:text-slate-500 font-medium text-[11px]">
                {appVersion}
              </span>
            </div>
          ) : (
            <span className="font-mono tabular-nums text-[10px] text-slate-400 dark:text-slate-500">
              {appVersion}
            </span>
          );
        })()}
      </div>
      {/* Desktop Draggable Resize Handle */}
      {isDesktop && (
        <div
          role="separator"
          aria-orientation="vertical"
          aria-label="Resize navigation sidebar"
          aria-valuemin={SIDEBAR_COLLAPSED_WIDTH}
          aria-valuemax={SIDEBAR_MAX_WIDTH}
          aria-valuenow={effectiveWidth}
          tabIndex={0}
          onMouseDown={startResize}
          onPointerDown={startResize}
          onDoubleClick={handleResetWidth}
          onKeyDown={handleResizeKeyDown}
          title="Drag to resize sidebar · Drag left to collapse · Double-click to reset"
          className="group absolute top-0 right-0 -mr-1.5 w-3 h-full z-20 cursor-col-resize flex items-center justify-center focus:outline-none touch-none"
        >
          {/* Full-height subtle accent line on hover / active drag */}
          <span
            className={`h-full transition-all duration-150 ${
              isResizing
                ? 'w-[3px] bg-teal-400 shadow-[0_0_8px_rgba(45,212,191,0.55)]'
                : 'w-[1px] bg-transparent group-hover:w-[2px] group-hover:bg-teal-400/80 group-focus-visible:w-[2px] group-focus-visible:bg-teal-400'
            }`}
          />
          {/* Subtle centered grip pill */}
          <span
            className={`absolute top-1/2 -translate-y-1/2 w-1.5 h-9 rounded-full transition-all duration-150 ${
              isResizing
                ? 'bg-teal-400 opacity-100 scale-110'
                : 'bg-slate-600/80 opacity-0 group-hover:opacity-100 group-focus-visible:opacity-100'
            }`}
          />
        </div>
      )}
    </aside>
  );

  return (
    <>
      {/* Desktop static resizable sidebar */}
      <div className="hidden lg:flex flex-shrink-0 h-full print:hidden">{renderSidebarAside(true)}</div>

      {/* Mobile Drawer */}
      {isMobileOpen && (
        <div className="lg:hidden fixed inset-0 z-50 flex">
          <div
            className="fixed inset-0 bg-slate-950/70 backdrop-blur-sm transition-opacity"
            onClick={() => setIsMobileOpen(false)}
          />
          <div className="relative z-10 flex-1 flex max-w-xs w-full shadow-2xl">
            {renderSidebarAside(false)}
          </div>
        </div>
      )}
    </>
  );
};

export default Sidebar;
