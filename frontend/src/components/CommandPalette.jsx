import React, { useState, useEffect, useMemo, useRef } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import {
  Search,
  LayoutDashboard,
  Zap,
  Database,
  ArrowLeftRight,
  Boxes,
  FileSpreadsheet,
  Settings,
  BookOpen,
  History,
  ArrowRight,
  X,
  Server,
  Clock,
  Users,
  ShieldCheck,
  Sun,
  Moon,
  Languages,
  RefreshCw,
  RotateCcw,
  Keyboard,
  Activity,
} from 'lucide-react';
import { useAuth } from '../context/AuthContext';
import { useTheme } from '../context/ThemeContext';
import { useI18n } from '../context/I18nContext';
import { useConnections } from '../context/ConnectionContext';
import { useActiveJobs } from '../context/ActiveJobsContext';
import { canViewModule, getModuleForPath } from '../utils/permissions';

const RECENT_STORAGE_KEY = 'imnid_recent_commands';

const SEARCH_ITEMS = [
  { id: 'nav-dashboard', label: 'Dashboard', desc: 'System overview & health status', to: '/', icon: LayoutDashboard, category: 'General' },
  { id: 'nav-jobs', label: 'Job Monitor', desc: 'Execution history, statuses, and live logs', to: '/jobs', icon: History, category: 'General' },
  { id: 'nav-guide', label: 'User Guide & Field Manual', desc: 'Step-by-step instructions and field reference across every module & page', to: '/guide', icon: BookOpen, category: 'General' },
  { id: 'nav-settings', label: 'Settings & Credentials', desc: 'Manage DHIS2, OpenMRS, and REDCap connections', to: '/settings', icon: Settings, category: 'General' },
  { id: 'nav-users', label: 'User Management & RBAC', desc: 'Manage accounts, roles, and facility access scopes', to: '/settings?tab=users', icon: Users, category: 'General' },
  { id: 'nav-audit', label: 'Security Audit Trail', desc: 'Inspect logins, RBAC changes, and vault audit events', to: '/settings?tab=audit', icon: ShieldCheck, category: 'General' },

  { id: 'nav-rmh', label: 'HMIS RMH Report (01.2)', desc: 'Reproductive & Maternal Health hospital aggregate', to: '/hmis/rmh-report', icon: FileSpreadsheet, category: 'Reporting' },
  { id: 'nav-nch', label: 'HMIS NCH Report (04.2)', desc: 'Neonatal & Child Health hospital aggregate', to: '/hmis/nch-report', icon: FileSpreadsheet, category: 'Reporting' },
  { id: 'nav-nicu', label: 'NICU Register', desc: 'Track newborn inpatient register data', to: '/hmis/nicu-register', icon: FileSpreadsheet, category: 'Reporting' },
  { id: 'nav-del', label: 'Delivery Register', desc: 'Track maternal delivery cases and outcomes', to: '/hmis/delivery-register', icon: FileSpreadsheet, category: 'Reporting' },
  { id: 'nav-moh', label: 'MOH Aggregate Exporter', desc: 'Facility aggregate export directly to MOH DHIS2', to: '/hmis/moh-aggregate', icon: FileSpreadsheet, category: 'Reporting' },

  { id: 'nav-dm-sync', label: 'DHIS2 Direct Sync', desc: 'Bi-directional sync between offline and online instances', to: '/data-management/dhis2-sync', icon: Database, category: 'Data Management' },
  { id: 'nav-dm-sched', label: 'DHIS2 Sync Scheduler', desc: 'Automated cron scheduling for Offline ↔ Online DHIS2, NCF → NID, and DHIS2 → REDCap syncs', to: '/data-management/dhis2-sync-scheduler', icon: Clock, category: 'Data Management' },
  { id: 'nav-dm-csv', label: 'DHIS2 Tracker Data Import', desc: 'Bulk CSV tracker importer with dry-run validation', to: '/data-management/csv-import', icon: Database, category: 'Data Management' },
  { id: 'nav-dm-meta', label: 'Metadata Importer', desc: 'Import packages into target DHIS2 instances', to: '/data-management/metadata-import', icon: Database, category: 'Data Management' },
  { id: 'nav-dm-clean', label: 'Data Transformation', desc: 'Convert events to One-Row-Per-TEI format', to: '/data-management/cleaning', icon: Database, category: 'Data Management' },
  { id: 'nav-dm-analyt', label: 'Analytical Data Export', desc: 'Wide format analysis export for research and analytics', to: '/data-management/analysis-export', icon: Database, category: 'Data Management' },
  { id: 'nav-dm-exp', label: 'Data Export for Syncing', desc: 'Sync export with OU filtering (offline DHIS2 packages)', to: '/data-management/data-export', icon: Database, category: 'Data Management' },
  { id: 'nav-dm-dict', label: 'Data Dictionary Generator', desc: 'Export full schema and option sets to Excel', to: '/data-management/data-dictionary', icon: Database, category: 'Data Management' },
  { id: 'nav-dm-redcap', label: 'DHIS to REDCap Sync', desc: 'Automated extraction and pipeline to REDCap forms', to: '/data-management/redcap-import', icon: Database, category: 'Data Management' },
  { id: 'nav-dm-ncf', label: 'NCF to NID Sync', desc: 'Cross-program synchronization pipeline', to: '/data-management/ncf-nid-sync', icon: Database, category: 'Data Management' },
  { id: 'nav-dm-link', label: 'Mother-Neonate Linker', desc: 'Probabilistic and rule-based record linker', to: '/data-management/mother-neonate-linker', icon: Database, category: 'Data Management' },

  { id: 'nav-o3', label: 'OpenMRS 3 Pipeline', desc: 'FHIR/REST extraction to DHIS2 Tracker', to: '/interop/o3', icon: ArrowLeftRight, category: 'Interoperability' },
  { id: 'nav-bahmni', label: 'Bahmni Pipeline', desc: 'Bahmni REST extraction & DHIS2 Tracker sync', to: '/interop/bahmni', icon: ArrowLeftRight, category: 'Interoperability' },
  { id: 'nav-sched', label: 'Sync Scheduler', desc: 'Automated cron scheduling for Bahmni & OpenMRS 3 syncs', to: '/interop/scheduler', icon: Clock, category: 'Interoperability' },
  { id: 'nav-med', label: 'Mediator Control', desc: 'FastAPI sync microservice, checkpoints, and eHIE governance', to: '/interop/mediator', icon: Server, category: 'Interoperability' },

  { id: 'nav-smartcare', label: 'SmartCare to OpenMRS 3', desc: 'Demographics and clinical migration pipeline', to: '/smartcare', icon: Zap, category: 'Migration' },
  { id: 'nav-c3x', label: 'OpenMRS 3.x Tools', desc: 'Forms, schemas, and concept set exporters', to: '/concepts/3x', icon: Boxes, category: 'Concepts' },
  { id: 'nav-c21', label: 'Legacy 2.1 Tools', desc: 'Backwards-compatible form schema converters', to: '/concepts/legacy21', icon: Boxes, category: 'Concepts' },
  { id: 'nav-cdesigner', label: 'Form Designer & Rule Studio', desc: 'Design forms, field behaviors & skip rules for O3 and Bahmni', to: '/concepts/designer', icon: Boxes, category: 'Concepts' },

  { id: 'nav-srv-mgmt', label: 'Server Management', desc: 'OpenMRS 3 & Bahmni container health and server operations', to: '/server-management', icon: Server, category: 'Server Management' },
  { id: 'nav-db-backup', label: 'Database Backup', desc: 'Automated & manual backups for OpenMRS 3 & Bahmni (.sql / .sql.gz)', to: '/server-management/db-backup', icon: Database, category: 'Server Management' },
  { id: 'nav-db-restore', label: 'Database Restore', desc: 'Safely restore OpenMRS 3 & Bahmni databases from saved backups or uploaded files', to: '/server-management/db-restore', icon: RotateCcw, category: 'Server Management' },
];

function readRecentIds() {
  try {
    const raw = localStorage.getItem(RECENT_STORAGE_KEY);
    const parsed = raw ? JSON.parse(raw) : [];
    return Array.isArray(parsed) ? parsed.slice(0, 4) : [];
  } catch {
    return [];
  }
}

function recordRecentId(id) {
  if (!id) return;
  try {
    const next = [id, ...readRecentIds().filter((x) => x !== id)].slice(0, 4);
    localStorage.setItem(RECENT_STORAGE_KEY, JSON.stringify(next));
  } catch {
    // ignore storage errors
  }
}

export const CommandPalette = ({ isOpen, onClose }) => {
  const [query, setQuery] = useState('');
  const [selectedIndex, setSelectedIndex] = useState(0);
  const inputRef = useRef(null);
  const navigate = useNavigate();
  const location = useLocation();
  const auth = useAuth() || {};
  const { theme, toggleTheme } = useTheme();
  const { locale, toggleLocale } = useI18n();
  const { testAll } = useConnections();
  const allowedSearchItems = useMemo(() => {
    const u = auth.user;
    if (!u) return SEARCH_ITEMS;
    return SEARCH_ITEMS.filter((item) => {
      if ((item.id === 'nav-users' || item.id === 'nav-audit') && u.role !== 'admin') {
        return false;
      }
      const mod = getModuleForPath(item.to);
      if (!mod) return true;
      return typeof auth.canView === 'function' ? auth.canView(mod) : canViewModule(u, mod);
    });
  }, [auth]);
  const { jobs } = useActiveJobs();

  useEffect(() => {
    if (isOpen) {
      setQuery('');
      setSelectedIndex(0);
      setTimeout(() => inputRef.current?.focus(), 30);
    }
  }, [isOpen]);

  const allEntries = useMemo(() => {
    const actionItems = [
      {
        id: 'act-theme',
        label: theme === 'dark' ? 'Switch to Light Mode' : 'Switch to Dark Mode',
        desc: 'Toggle workspace appearance immediately',
        icon: theme === 'dark' ? Sun : Moon,
        category: 'Quick Actions',
        onExecute: () => toggleTheme?.(),
      },
      {
        id: 'act-lang',
        label: locale === 'am' ? 'Switch Language to English' : 'Switch Language to አማርኛ (Amharic)',
        desc: 'Toggle application UI language',
        icon: Languages,
        category: 'Quick Actions',
        onExecute: () => toggleLocale?.(),
      },
      {
        id: 'act-test-conns',
        label: 'Test All Server Connections',
        desc: 'Ping OpenMRS, Bahmni, DHIS2, REDCap & Mediator endpoints',
        icon: RefreshCw,
        category: 'Quick Actions',
        onExecute: () => testAll?.(),
      },
      {
        id: 'act-page-guide',
        label: 'How to Use Current Page (User Guide)',
        desc: 'Open interactive manual & field descriptions for the screen you are on',
        icon: BookOpen,
        category: 'Quick Actions',
        onExecute: () =>
          window.dispatchEvent(
            new CustomEvent('imnid:open-guide', {
              detail: {
                pathname: location.pathname,
                search: location.search || '',
              },
            })
          ),
      },
      {
        id: 'act-shortcuts',
        label: 'View Keyboard Shortcuts (?)',
        desc: 'Open global keyboard shortcut reference',
        icon: Keyboard,
        category: 'Quick Actions',
        onExecute: () => window.dispatchEvent(new CustomEvent('imnid:open-shortcuts')),
      },
    ];

    const jobItems = (Array.isArray(jobs) ? jobs : []).slice(0, 5).map((j) => ({
      id: `job-${j.id}`,
      label: `${j.action && j.action !== 'general' ? j.action : j.module || 'Job'} (#${String(j.id).slice(0, 8)})`,
      desc: `Inspect live log & status (${j.status || 'unknown'})`,
      to: `/jobs?job=${encodeURIComponent(j.id)}`,
      icon: Activity,
      category: 'Recent Jobs',
    }));

    return [...actionItems, ...allowedSearchItems, ...jobItems];
  }, [theme, toggleTheme, locale, toggleLocale, testAll, jobs, allowedSearchItems]);

  const filtered = useMemo(() => {
    const q = query.toLowerCase().trim();
    if (!q) {
      const recentIds = readRecentIds();
      const recentEntries = recentIds
        .map((id) => allowedSearchItems.find((item) => item.id === id))
        .filter(Boolean)
        .map((item) => ({ ...item, category: 'Recently Used', _isRecent: true }));
      const actions = allEntries.filter((e) => e.category === 'Quick Actions');
      const rest = SEARCH_ITEMS;
      return [...recentEntries, ...actions, ...rest];
    }
    return allEntries.filter(
      (item) =>
        item.label.toLowerCase().includes(q) ||
        item.desc.toLowerCase().includes(q) ||
        item.category.toLowerCase().includes(q)
    );
  }, [query, allEntries]);

  const handleSelect = (item) => {
    if (!item) return;
    if (typeof item.onExecute === 'function') {
      item.onExecute();
    } else if (item.to) {
      recordRecentId(item.id);
      navigate(item.to);
    }
    onClose();
  };

  const handleKeyDown = (e) => {
    if (e.key === 'ArrowDown') {
      e.preventDefault();
      setSelectedIndex((prev) => (prev + 1) % Math.max(1, filtered.length));
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      setSelectedIndex((prev) => (prev - 1 + filtered.length) % Math.max(1, filtered.length));
    } else if (e.key === 'Enter') {
      e.preventDefault();
      if (filtered[selectedIndex]) {
        handleSelect(filtered[selectedIndex]);
      }
    } else if (e.key === 'Escape') {
      e.preventDefault();
      onClose();
    }
  };

  if (!isOpen) return null;

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="Global Command Palette"
      className="fixed inset-0 z-50 flex items-start justify-center pt-16 sm:pt-20 px-4 bg-slate-950/70 backdrop-blur-sm animate-in fade-in duration-150"
      onClick={onClose}
    >
      <div
        className="w-full max-w-xl bg-white/95 dark:bg-[#0e1525]/95 backdrop-blur-xl border border-slate-200/90 dark:border-slate-800/90 rounded-2xl shadow-[0_24px_70px_-12px_rgba(15,23,42,0.32)] dark:shadow-[0_28px_80px_-12px_rgba(0,0,0,0.85)] overflow-hidden flex flex-col max-h-[75vh] animate-in fade-in zoom-in-95 duration-150"
        onClick={(e) => e.stopPropagation()}
      >
        <div
          aria-hidden="true"
          className="h-[3px] w-full bg-gradient-to-r from-teal-400 via-cyan-400 to-emerald-400 shrink-0"
        />
        {/* Search Input Bar */}
        <div className="flex items-center px-4 py-3.5 border-b border-slate-200/80 dark:border-slate-800/80 gap-3">
          <Search className="w-5 h-5 text-teal-600 dark:text-teal-400 flex-shrink-0" />
          <input
            ref={inputRef}
            type="text"
            value={query}
            onChange={(e) => {
              setQuery(e.target.value);
              setSelectedIndex(0);
            }}
            onKeyDown={handleKeyDown}
            placeholder="Search tools, jobs, or run quick actions (theme, test connections)..."
            className="w-full bg-transparent text-sm font-medium text-slate-900 dark:text-white placeholder-slate-400 focus:outline-none"
          />
          {query && (
            <button
              type="button"
              onClick={() => setQuery('')}
              className="p-1 text-slate-400 hover:text-slate-600 dark:hover:text-slate-200 rounded-lg cursor-pointer"
              aria-label="Clear query"
            >
              <X className="w-4 h-4" />
            </button>
          )}
          <kbd className="hidden sm:inline-block px-2 py-0.5 text-[10px] font-mono font-semibold text-slate-500 dark:text-slate-400 bg-slate-100 dark:bg-slate-800 border border-slate-200 dark:border-slate-700 rounded-md">
            ESC
          </kbd>
        </div>

        {/* Grouped Results List */}
        <div className="flex-1 overflow-y-auto p-2 space-y-0.5">
          {filtered.length === 0 ? (
            <div className="p-8 text-center text-xs text-slate-400">
              No results found for &quot;{query}&quot;. Try searching for HMIS, Sync, Export, Theme, or a Job ID.
            </div>
          ) : (
            filtered.map((item, idx) => {
              const Icon = item.icon;
              const isSelected = idx === selectedIndex;
              const prevCategory = idx > 0 ? filtered[idx - 1].category : null;
              const showGroupHeader = item.category !== prevCategory;
              return (
                <React.Fragment key={(item._isRecent ? 'recent-' : '') + item.id + idx}>
                  {showGroupHeader && (
                    <div
                      className={`px-3 text-[10px] font-bold uppercase tracking-wider text-slate-400 dark:text-slate-500 select-none ${
                        idx > 0 ? 'pt-2.5 pb-1' : 'pt-1 pb-1'
                      }`}
                    >
                      {item.category}
                    </div>
                  )}
                  <button
                    type="button"
                    onClick={() => handleSelect(item)}
                    onMouseEnter={() => setSelectedIndex(idx)}
                    className={`w-full text-left px-3 py-2.5 rounded-xl flex items-center justify-between gap-3 transition-all duration-100 cursor-pointer ${
                      isSelected
                        ? 'bg-gradient-to-r from-teal-50/90 to-cyan-50/40 dark:from-teal-950/60 dark:to-cyan-950/20 text-teal-950 dark:text-teal-50 border border-teal-200/80 dark:border-teal-800/60 shadow-2xs'
                        : 'text-slate-700 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-800/40 border border-transparent'
                    }`}
                  >
                    <div className="flex items-center gap-3 min-w-0">
                      <div
                        className={`w-8 h-8 rounded-xl flex items-center justify-center flex-shrink-0 transition-colors ${
                          isSelected
                            ? 'bg-gradient-to-b from-teal-500 to-teal-600 text-white shadow-xs'
                            : 'bg-slate-100 dark:bg-slate-800 text-slate-500 dark:text-slate-400'
                        }`}
                      >
                        <Icon className="w-4 h-4" />
                      </div>
                      <div className="min-w-0 truncate">
                        <div className="text-sm font-semibold truncate">{item.label}</div>
                        <div className="text-xs text-slate-400 dark:text-slate-500 truncate">
                          {item.desc}
                        </div>
                      </div>
                    </div>
                    <ArrowRight
                      className={`w-4 h-4 flex-shrink-0 transition-transform ${
                        isSelected ? 'text-teal-600 dark:text-teal-400 translate-x-0.5' : 'text-slate-300 dark:text-slate-600'
                      }`}
                    />
                  </button>
                </React.Fragment>
              );
            })
          )}
        </div>

        {/* Footer shortcuts */}
        <div className="px-4 py-2 bg-slate-50 dark:bg-slate-950/50 border-t border-slate-200 dark:border-slate-800 flex items-center justify-between text-[11px] text-slate-400">
          <div className="flex items-center gap-3">
            <span>
              <kbd className="px-1.5 py-0.5 bg-white dark:bg-slate-800 border border-slate-200 dark:border-slate-700 rounded text-[10px] font-mono mr-1">
                ↑
              </kbd>
              <kbd className="px-1.5 py-0.5 bg-white dark:bg-slate-800 border border-slate-200 dark:border-slate-700 rounded text-[10px] font-mono mr-1">
                ↓
              </kbd>
              Navigate
            </span>
            <span>
              <kbd className="px-1.5 py-0.5 bg-white dark:bg-slate-800 border border-slate-200 dark:border-slate-700 rounded text-[10px] font-mono mr-1">
                ↵
              </kbd>
              Run / Open
            </span>
          </div>
          <span>IMNID Hub Quick Palette</span>
        </div>
      </div>
    </div>
  );
};

export default CommandPalette;
