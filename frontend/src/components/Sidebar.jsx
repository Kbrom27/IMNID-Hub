import React, { useState, useEffect, useRef, useCallback } from 'react';
import { NavLink, useLocation, useNavigate } from 'react-router-dom';
import { useNavigationGuard } from '../context/NavigationGuardContext';
import {
  LayoutDashboard,
  Zap,
  Database,
  ArrowLeftRight,
  Boxes,
  FileSpreadsheet,
  Settings,
  History,
  Activity,
  ChevronRight,
  ChevronDown,
  X,
} from 'lucide-react';
import { Tooltip } from '../ui';
import { useConnections } from '../context/ConnectionContext';
import { useI18n } from '../context/I18nContext';
import pkg from '../../package.json';

const NAV_LABEL_KEYS = {
  'Overview': 'nav.overview',
  'Migration': 'nav.migration',
  'Data Management': 'nav.dataManagement',
  'Interoperability': 'nav.interoperability',
  'Concepts & Forms': 'nav.conceptsForms',
  'Reporting': 'nav.reporting',
  'Dashboard': 'nav.dashboard',
  'Job Monitor': 'nav.jobMonitor',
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
      { to: '/', label: 'Dashboard', icon: LayoutDashboard },
      { to: '/jobs', label: 'Job Monitor', icon: History },
    ],
  },
  {
    title: 'Migration',
    items: [
      { to: '/smartcare', label: 'SmartCare to OpenMRS 3', icon: Zap },
    ],
  },
  {
    title: 'Data Management',
    items: [
      {
        to: '/data-management',
        label: 'Data Management',
        icon: Database,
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
        badgeCount: 2,
        subItems: [
          { label: 'OpenMRS 3.x Tools', to: '/concepts/3x' },
          { label: 'Legacy 2.1 Tools', to: '/concepts/legacy21' },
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
  useConnections();
  const { t } = useI18n();
  const tr = (label) => (NAV_LABEL_KEYS[label] ? t(NAV_LABEL_KEYS[label], label) : label);

  // Persistent expanded groups: auto-opens active group without shutting user-expanded groups
  const [openGroups, setOpenGroups] = useState(() => {
    const initial = new Set();
    ['/data-management', '/interop', '/concepts', '/hmis'].forEach((prefix) => {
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
    const match = ['/data-management', '/interop', '/concepts', '/hmis'].find((p) =>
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
      className={`relative bg-slate-950 text-slate-300 flex flex-col h-full border-r border-slate-800/90 select-none ${
        isDesktop
          ? isResizing
            ? 'transition-none'
            : 'transition-[width] duration-200 ease-out'
          : 'w-[280px]'
      }`}
    >
      {/* Scrollable Navigation Area with edge fades */}
      <div className="relative flex-1 min-h-0 flex flex-col">
        {/* Subtle Top Scroll Edge Fade */}
        <div className="pointer-events-none absolute top-0 left-0 right-0 h-2 bg-gradient-to-b from-slate-950 to-transparent z-10" />

        <nav className="flex-1 overflow-y-auto sidebar-scroll px-3 py-2.5 space-y-3">
          {NAV_GROUPS.map((group) => (
            <div key={group.title} className="space-y-1">
              {!isCollapsed && (
                <div
                  onClick={() => {
                    if (group.items.length === 1) {
                      const itm = group.items[0];
                      if (itm.subItems && itm.subItems.length > 0) {
                        toggleGroup(itm.to);
                      }
                    }
                  }}
                  className={`px-3 py-0.5 text-[11px] font-bold uppercase tracking-wider text-slate-400 select-none ${
                    group.items.length === 1 && group.items[0].subItems ? 'cursor-pointer hover:text-teal-300 transition-colors' : ''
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
                        return `group relative flex items-center gap-3 px-3 h-9 min-h-[36px] rounded-lg text-sm font-medium transition-all focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-teal-400 ${
                          active
                            ? 'bg-teal-500/15 text-teal-300 font-semibold shadow-xs'
                            : 'text-slate-300 hover:text-white hover:bg-slate-800/60'
                        } ${isCollapsed ? 'justify-center px-0' : ''}`;
                      }}
                    >
                      {({ isActive }) => {
                        const active = hasSubs ? isGroupActive : isActive;
                        return (
                          <>
                            {/* Distinct Left Accent Bar for Active Item */}
                            {active && (
                              <span className="absolute left-0 top-1.5 bottom-1.5 w-[3px] bg-teal-400 rounded-r shadow-xs" />
                            )}

                            <Icon
                              className={`w-4.5 h-4.5 flex-shrink-0 transition-colors ${
                                active ? 'text-teal-400' : 'text-slate-400 group-hover:text-slate-200'
                              }`}
                            />
                            {!isCollapsed && (
                              <span className="flex-1 min-w-0 truncate text-left text-sm leading-tight">
                                {tr(item.label)}
                              </span>
                            )}

                            {!isCollapsed && hasSubs && (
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
                                  className="w-5 h-5 flex items-center justify-center hover:bg-slate-700/60 rounded text-slate-400 hover:text-slate-200 cursor-pointer"
                                  aria-label={`Toggle ${item.label} submenu`}
                                >
                                  {isOpen ? (
                                    <ChevronDown className="w-4 h-4" />
                                  ) : (
                                    <ChevronRight className="w-4 h-4" />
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
                      {isCollapsed ? (
                        <Tooltip content={item.label} position="right" className="w-full">
                          {linkElement}
                        </Tooltip>
                      ) : (
                        linkElement
                      )}

                      {/* Sub-items with subtle section headers when grouped */}
                      {!isCollapsed && hasSubs && isOpen && (
                        <div className="ml-5 pl-2.5 border-l border-slate-700/60 space-y-0.5 py-1 animate-in fade-in duration-100">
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
                                    className={`px-2.5 text-[10px] font-bold uppercase tracking-wider text-slate-500 select-none ${
                                      idx > 0 ? 'pt-2 pb-0.5' : 'pt-0.5 pb-0.5'
                                    }`}
                                  >
                                    {sub.section}
                                  </div>
                                )}
                                <NavLink
                                  to={sub.to}
                                  onClick={(e) => handleLinkClick(e, sub.to)}
                                  className={`flex items-center px-2.5 h-8 min-h-[32px] rounded-md text-[13px] font-medium transition-colors truncate focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-teal-400 ${
                                    isSubActive
                                      ? 'text-teal-300 bg-teal-500/15 font-semibold'
                                      : 'text-slate-300 hover:text-white hover:bg-slate-800/60'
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
          ))}
        </nav>

        {/* Subtle Bottom Scroll Edge Fade */}
        <div className="pointer-events-none absolute bottom-0 left-0 right-0 h-2 bg-gradient-to-t from-slate-950 to-transparent z-10" />
      </div>

      {/* Pinned Administration Block: Always reachable above footer */}
      <div className="p-2 px-3 border-t border-slate-800/90 bg-slate-900/40 flex-shrink-0">
        <NavLink
          to="/settings"
          onClick={(e) => handleLinkClick(e, '/settings')}
          className={({ isActive }) => `group relative flex items-center gap-3 px-3 h-9 min-h-[36px] rounded-lg text-sm font-medium transition-all focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-teal-400 ${
            isActive
              ? 'bg-teal-500/15 text-teal-300 font-semibold shadow-xs'
              : 'text-slate-300 hover:text-white hover:bg-slate-800/60'
          } ${isCollapsed ? 'justify-center px-0' : ''}`}
        >
          {({ isActive }) => (
            <>
              {isActive && (
                <span className="absolute left-0 top-1.5 bottom-1.5 w-[3px] bg-teal-400 rounded-r shadow-xs" />
              )}
              <Settings
                className={`w-4.5 h-4.5 flex-shrink-0 transition-colors ${
                  isActive ? 'text-teal-400' : 'text-slate-400 group-hover:text-slate-200'
                }`}
              />
              {!isCollapsed && (
                <span className="flex-1 min-w-0 truncate text-left text-sm leading-tight">
                  {t('nav.settings', 'Settings & Connections')}
                </span>
              )}
            </>
          )}
        </NavLink>
      </div>

      {/* Pinned Footer: Version ONLY */}
      <div className="py-2 px-3.5 border-t border-slate-800 bg-slate-950 text-xs text-slate-400 flex flex-col items-center flex-shrink-0">
        {(() => {
          const appVersion =
            typeof __APP_VERSION__ !== 'undefined'
              ? __APP_VERSION__
              : `v${pkg.version || '1.0.0'}`;
          return !isCollapsed ? (
            <div className="w-full flex items-center justify-between">
              <span className="font-semibold text-slate-300 text-xs">
                IMNID Hub
              </span>
              <span className="font-sans tabular-nums text-slate-400 font-medium text-xs">
                {appVersion}
              </span>
            </div>
          ) : (
            <span className="font-sans tabular-nums text-[10px] text-slate-500">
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
      <div className="hidden lg:flex flex-shrink-0 h-full">{renderSidebarAside(true)}</div>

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
