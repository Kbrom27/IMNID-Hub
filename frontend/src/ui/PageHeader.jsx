import React from 'react';
import { Link, useLocation } from 'react-router-dom';
import { ChevronRight } from 'lucide-react';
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
  'hmis': { key: 'nav.hmisReporting', label: 'HMIS Reporting' },
  'rmh-report': { key: 'nav.rmhReport', label: 'HMIS RMH Report (01.2)' },
  'nch-report': { key: 'nav.nchReport', label: 'HMIS NCH Report (04.2)' },
  'nicu-register': { key: 'nav.nicuRegister', label: 'NICU Register' },
  'delivery-register': { key: 'nav.deliveryRegister', label: 'Delivery Register' },
  'moh-aggregate': { key: 'nav.mohAggregate', label: 'MOH Aggregate Exporter' },
  'jobs': { key: 'nav.jobMonitor', label: 'Job Monitor' },
  'settings': { key: 'nav.settings', label: 'Settings & Connections' },
};

/**
 * PageHeader Component
 * Clean header with localized breadcrumbs, prominent title, optional concise subtitle, and aligned actions.
 */
export const PageHeader = ({
  title,
  subtitle,
  description,
  breadcrumbs,
  actions,
  icon,
  className = '',
}) => {
  const location = useLocation();
  const { t } = useI18n();
  const conciseSubtitle = subtitle || description;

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

  return (
    <div className={`pb-3.5 border-b border-slate-200 dark:border-slate-800 ${className}`}>
      {/* 1. Breadcrumbs rendered above the page title */}
      {autoCrumbs && autoCrumbs.length > 0 && (
        <nav aria-label="Page Breadcrumbs" className="mb-1.5 flex items-center gap-1.5 text-xs text-slate-500 dark:text-slate-400 font-medium">
          {autoCrumbs.map((bc, idx) => {
            const isLast = idx === autoCrumbs.length - 1;
            return (
              <React.Fragment key={(bc.to || bc.href || bc.label) + idx}>
                {idx > 0 && (
                  <ChevronRight className="w-3.5 h-3.5 text-slate-300 dark:text-slate-600 flex-shrink-0" />
                )}
                {isLast ? (
                  <span className="font-semibold text-slate-700 dark:text-slate-200 truncate">
                    {bc.label}
                  </span>
                ) : (
                  <Link
                    to={bc.to || bc.href || '/'}
                    className="hover:text-slate-900 dark:hover:text-slate-100 transition-colors truncate"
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
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
        <div className="flex items-start gap-2.5 min-w-0">
          {icon && (
            <div className="p-1.5 rounded-lg bg-teal-50 dark:bg-teal-950/60 text-teal-600 dark:text-teal-400 border border-teal-200 dark:border-teal-900 flex-shrink-0 mt-0.5">
              {icon}
            </div>
          )}
          <div className="min-w-0">
            <h1 className="text-xl sm:text-2xl font-bold text-slate-900 dark:text-slate-100 tracking-tight truncate">
              {title}
            </h1>
            {conciseSubtitle && (
              <p className="text-xs sm:text-sm text-slate-500 dark:text-slate-400 mt-0.5 leading-snug">
                {conciseSubtitle}
              </p>
            )}
          </div>
        </div>

        {actions && (
          <div className="flex items-center gap-2 flex-wrap sm:flex-nowrap flex-shrink-0">
            {actions}
          </div>
        )}
      </div>
    </div>
  );
};

export default PageHeader;
