import React from 'react';
import { Link, useLocation } from 'react-router-dom';
import { BookOpen, ChevronRight } from 'lucide-react';
import { useI18n } from '../context/I18nContext';

const ROUTE_LABEL_MAP = {
  '': { key: 'nav.dashboard', label: 'Dashboard' },
  'smartcare': { key: 'nav.smartcare', label: 'SmartCare to OpenMRS 3' },
  'data-management': { key: 'nav.dataManagement', label: 'Data Management' },
  'dhis2-sync': { key: 'nav.dhis2Sync', label: 'DHIS2 Direct Sync' },
  'dhis2-sync-scheduler': { key: 'nav.dhis2SyncScheduler', label: 'DHIS2 Sync Scheduler' },
  'csv-import': { key: 'nav.csvImport', label: 'DHIS2 Tracker Data Import' },
  'metadata-import': { key: 'nav.metadataImport', label: 'Metadata Importer' },
  'cleaning': { key: 'nav.cleaning', label: 'Data Transformation' },
  'analysis-export': { key: 'nav.analysisExport', label: 'Analytical Data Export' },
  'data-export': { key: 'nav.dataExport', label: 'Data Export for Syncing' },
  'data-dictionary': { key: 'nav.dataDictionary', label: 'Data Dictionary Generator' },
  'redcap-import': { key: 'nav.redcapImport', label: 'DHIS to REDCap Sync' },
  'ncf-nid-sync': { key: 'nav.ncfNidSync', label: 'NCF to NID Sync' },
  'mother-neonate-linker': { key: 'nav.motherNeonateLinker', label: 'Mother-Neonate Linker' },
  'interop': { key: 'nav.emrDhis2Pipelines', label: 'EMR-DHIS2 Pipelines' },
  'o3': { key: 'nav.o3Pipeline', label: 'OpenMRS 3 Pipeline' },
  'bahmni': { key: 'nav.bahmniPipeline', label: 'Bahmni Pipeline' },
  'mediator': { key: 'nav.mediatorControl', label: 'Mediator Control' },
  'scheduler': { key: 'nav.syncScheduler', label: 'Sync Scheduler' },
  'schedules': { key: 'nav.syncScheduler', label: 'Sync Scheduler' },
  'concepts': { key: 'nav.conceptsForms', label: 'Concepts & Forms' },
  '3x': { key: 'nav.o3Tools', label: 'OpenMRS 3.x Tools' },
  'openmrs-3x': { key: 'nav.o3Tools', label: 'OpenMRS 3.x Tools' },
  'legacy21': { key: 'nav.legacy21Tools', label: 'Legacy 2.1 Tools' },
  'legacy-21': { key: 'nav.legacy21Tools', label: 'Legacy 2.1 Tools' },
  'designer': { key: 'nav.formDesigner', label: 'Form Designer & Rules' },
  'form-designer': { key: 'nav.formDesigner', label: 'Form Designer & Rules' },
  'hmis': { key: 'nav.hmisReporting', label: 'HMIS Reporting' },
  'rmh-report': { key: 'nav.rmhReport', label: 'HMIS RMH Report (01.2)' },
  'nch-report': { key: 'nav.nchReport', label: 'HMIS NCH Report (04.2)' },
  'nicu-register': { key: 'nav.nicuRegister', label: 'NICU Register' },
  'delivery-register': { key: 'nav.deliveryRegister', label: 'Delivery Register' },
  'moh-aggregate': { key: 'nav.mohAggregate', label: 'MOH Aggregate Exporter' },
  'server-management': { key: 'nav.serverManagement', label: 'Server Management' },
  'db-backup': { key: 'nav.dbBackup', label: 'Database Backup' },
  'db-restore': { key: 'nav.dbRestore', label: 'Database Restore' },
  'jobs': { key: 'nav.jobMonitor', label: 'Job Monitor' },
  'guide': { key: 'nav.userGuide', label: 'User Guide' },
  'settings': { key: 'nav.settings', label: 'Settings & Connections' },
};

const ACCENT_ICON_THEMES = {
  teal: 'from-teal-500/15 to-cyan-500/10 text-teal-700 dark:text-teal-300 border-teal-200/80 dark:border-teal-800/70',
  blue: 'from-blue-500/15 to-indigo-500/10 text-blue-700 dark:text-blue-300 border-blue-200/80 dark:border-blue-800/70',
  emerald: 'from-emerald-500/15 to-teal-500/10 text-emerald-700 dark:text-emerald-300 border-emerald-200/80 dark:border-emerald-800/70',
  violet: 'from-violet-500/15 to-purple-500/10 text-violet-700 dark:text-violet-300 border-violet-200/80 dark:border-violet-800/70',
  amber: 'from-amber-500/15 to-orange-500/10 text-amber-700 dark:text-amber-300 border-amber-200/80 dark:border-amber-800/70',
  sky: 'from-sky-500/15 to-blue-500/10 text-sky-700 dark:text-sky-300 border-sky-200/80 dark:border-sky-800/70',
};

const ACCENT_HERO_WASH = {
  teal: 'from-teal-500/[0.08] via-cyan-500/[0.04] to-transparent dark:from-teal-500/[0.12] dark:via-cyan-500/[0.05]',
  blue: 'from-blue-500/[0.08] via-indigo-500/[0.04] to-transparent dark:from-blue-500/[0.12] dark:via-indigo-500/[0.05]',
  emerald: 'from-emerald-500/[0.08] via-teal-500/[0.04] to-transparent dark:from-emerald-500/[0.12] dark:via-teal-500/[0.05]',
  violet: 'from-violet-500/[0.08] via-purple-500/[0.04] to-transparent dark:from-violet-500/[0.12] dark:via-purple-500/[0.05]',
  amber: 'from-amber-500/[0.08] via-orange-500/[0.04] to-transparent dark:from-amber-500/[0.12] dark:via-orange-500/[0.05]',
  sky: 'from-sky-500/[0.08] via-blue-500/[0.04] to-transparent dark:from-sky-500/[0.12] dark:via-blue-500/[0.05]',
};

/**
 * PageHeader Component
 * Luminous modern header with clean breadcrumbs, crisp display typography, optional
 * domain-colored accent hero wash, and aligned actions.
 */
export const PageHeader = ({
  title,
  subtitle,
  description,
  breadcrumbs,
  actions,
  icon,
  accent = 'teal',
  hero = false,
  showGuide = true,
  className = '',
}) => {
  const location = useLocation();
  const { t } = useI18n();
  const conciseSubtitle = subtitle || description;
  const displayGuideBtn = showGuide && !location.pathname.startsWith('/guide');

  const handleOpenPageGuide = () => {
    if (typeof window === 'undefined') return;
    window.dispatchEvent(
      new CustomEvent('imnid:open-guide', {
        detail: { pathname: location.pathname, search: location.search || '' },
      })
    );
  };

  // Auto-infer tasteful domain accent from route if not explicitly provided
  const resolvedAccent = React.useMemo(() => {
    if (accent && accent !== 'teal') return accent;
    const p = location.pathname;
    if (p.startsWith('/data-management')) return 'blue';
    if (p.startsWith('/hmis')) return 'emerald';
    if (p.startsWith('/concepts')) return 'violet';
    if (p.startsWith('/smartcare')) return 'amber';
    if (p.startsWith('/server-management')) return 'sky';
    return accent || 'teal';
  }, [accent, location.pathname]);

  // Generate unified breadcrumbs starting from Overview
  const autoCrumbs = React.useMemo(() => {
    const overviewLabel = t('nav.overview', 'Overview');
    let list;
    if (breadcrumbs && breadcrumbs.length > 0) {
      list = [...breadcrumbs];
    } else {
      const pathSegments = location.pathname.split('/').filter(Boolean);
      if (pathSegments.length === 0) {
        return [{ label: overviewLabel }];
      }
      list = [];
      let accPath = '';
      pathSegments.forEach((seg, idx) => {
        accPath += `/${seg}`;
        const isLast = idx === pathSegments.length - 1;
        const entry = ROUTE_LABEL_MAP[seg];
        list.push({
          label: entry ? t(entry.key, entry.label) : seg,
          to: isLast ? undefined : accPath,
        });
      });
    }

    if (list.length > 0 && list[0].to !== '/' && list[0].label !== overviewLabel && list[0].label !== 'Overview') {
      list.unshift({ label: overviewLabel, to: '/' });
    }
    return list;
  }, [breadcrumbs, location.pathname, t]);

  const iconTheme = ACCENT_ICON_THEMES[resolvedAccent] || ACCENT_ICON_THEMES.teal;
  const heroWash = ACCENT_HERO_WASH[resolvedAccent] || ACCENT_HERO_WASH.teal;

  return (
    <div
      className={
        hero
          ? `relative overflow-hidden rounded-2xl border border-slate-200/80 dark:border-slate-800/90 bg-white dark:bg-[#0e1525] bg-gradient-to-br ${heroWash} px-5 py-5 sm:px-7 sm:py-6 shadow-card ${className}`
          : `pb-4 border-b border-slate-200/80 dark:border-slate-800/90 ${className}`
      }
    >
      {/* 1. Breadcrumbs rendered above the page title */}
      {autoCrumbs && autoCrumbs.length > 0 && (
        <nav aria-label="Page Breadcrumbs" className="mb-2 flex items-center gap-1.5 text-xs text-slate-500 dark:text-slate-400 font-medium">
          {autoCrumbs.map((bc, idx) => {
            const isLast = idx === autoCrumbs.length - 1;
            return (
              <React.Fragment key={(bc.to || bc.href || bc.label) + idx}>
                {idx > 0 && (
                  <ChevronRight className="w-3.5 h-3.5 text-slate-300 dark:text-slate-600 flex-shrink-0" />
                )}
                {isLast ? (
                  <span className="font-semibold text-slate-800 dark:text-slate-200 truncate">
                    {bc.label}
                  </span>
                ) : (
                  <Link
                    to={bc.to || bc.href || '/'}
                    className="hover:text-teal-700 dark:hover:text-teal-300 transition-colors truncate"
                  >
                    {bc.label}
                  </Link>
                )}
              </React.Fragment>
            );
          })}
        </nav>
      )}

      {/* 2. Title & Right Actions (with optional concise subtitle) */}
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3.5">
        <div className="flex items-start gap-3 min-w-0">
          {icon && (
            <div className={`p-2.5 rounded-xl bg-gradient-to-br border shadow-2xs flex-shrink-0 mt-0.5 ${iconTheme}`}>
              {icon}
            </div>
          )}
          <div className="min-w-0">
            <h1 className="text-xl sm:text-2xl font-extrabold text-slate-900 dark:text-white tracking-tight truncate">
              {title}
            </h1>
            {conciseSubtitle && (
              <p className="text-xs sm:text-sm text-slate-500 dark:text-slate-400 mt-1 leading-relaxed max-w-2xl">
                {conciseSubtitle}
              </p>
            )}
          </div>
        </div>

        {(actions || displayGuideBtn) && (
          <div className="flex items-center gap-2.5 flex-wrap sm:flex-nowrap flex-shrink-0">
            {actions}
            {displayGuideBtn && (
              <button
                type="button"
                onClick={handleOpenPageGuide}
                title="Open step-by-step instructions and field reference for this page"
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border border-slate-200/90 dark:border-slate-700/90 bg-white/90 dark:bg-slate-900/80 hover:bg-teal-50/70 dark:hover:bg-teal-950/40 hover:border-teal-300 dark:hover:border-teal-700 text-xs font-semibold text-slate-600 dark:text-slate-300 hover:text-teal-700 dark:hover:text-teal-300 shadow-2xs transition-all cursor-pointer print:hidden"
              >
                <BookOpen className="w-3.5 h-3.5 text-teal-600 dark:text-teal-400 shrink-0" />
                <span>{t('guide.howToUse', 'How to Use')}</span>
              </button>
            )}
          </div>
        )}
      </div>
    </div>
  );
};

export default PageHeader;
