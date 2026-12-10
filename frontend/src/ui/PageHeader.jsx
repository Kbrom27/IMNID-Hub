import React from 'react';
import { Link, useLocation } from 'react-router-dom';
import { ChevronRight } from 'lucide-react';

const ROUTE_LABELS = {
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
  'schedules': 'Sync Scheduler',
  'concepts': 'Concepts & Forms',
  '3x': 'OpenMRS 3.x Tools',
  'openmrs-3x': 'OpenMRS 3.x Tools',
  'legacy21': 'Legacy 2.1 Tools',
  'legacy-21': 'Legacy 2.1 Tools',
  'hmis': 'HMIS Reporting',
  'rmh-report': 'HMIS RMH Report (01.2)',
  'nch-report': 'HMIS NCH Report (04.2)',
  'nicu-register': 'NICU Register',
  'delivery-register': 'Delivery Register',
  'moh-aggregate': 'MOH Aggregate Exporter',
  'jobs': 'Job Monitor',
  'settings': 'Settings & Connections',
};

/**
 * PageHeader Component
 * Clean, minimal header conforming to Section A & B criteria:
 * - Breadcrumb navigation displayed cleanly above the title
 * - Prominent 20-24px title with icon
 * - NO subtitles, descriptions or secondary captions
 * - Actions aligned on the same row
 */
export const PageHeader = ({
  title,
  subtitle, // deprecated: ignored per Section A
  description, // deprecated: ignored per Section A
  breadcrumbs,
  actions,
  icon,
  className = '',
}) => {
  const location = useLocation();

  // Generate unified breadcrumbs conforming to Requirement 3:
  // Starts with "Overview", intermediate crumbs are links, last crumb matches exact sidebar item label
  const autoCrumbs = React.useMemo(() => {
    let list;
    if (breadcrumbs && breadcrumbs.length > 0) {
      list = [...breadcrumbs];
    } else {
      const pathSegments = location.pathname.split('/').filter(Boolean);
      if (pathSegments.length === 0) {
        return [{ label: 'Overview' }];
      }
      list = [];
      let accPath = '';
      pathSegments.forEach((seg, idx) => {
        accPath += `/${seg}`;
        const isLast = idx === pathSegments.length - 1;
        list.push({
          label: ROUTE_LABELS[seg] || seg,
          to: isLast ? undefined : accPath,
        });
      });
    }

    // Ensure trail starts from "Overview"
    if (list.length > 0 && list[0].label !== 'Overview') {
      list.unshift({ label: 'Overview', to: '/' });
    }
    return list;
  }, [breadcrumbs, location.pathname]);

  return (
    <div className={`pb-3 border-b border-slate-200 dark:border-slate-800 ${className}`}>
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

      {/* 2. Title & Right Actions (on the exact same row) */}
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
        <div className="flex items-center gap-2.5 min-w-0">
          {icon && (
            <div className="p-1.5 rounded-lg bg-teal-50 dark:bg-teal-950/60 text-teal-600 dark:text-teal-400 border border-teal-200 dark:border-teal-900 flex-shrink-0">
              {icon}
            </div>
          )}
          <h1 className="text-xl sm:text-2xl font-bold text-slate-900 dark:text-slate-100 tracking-tight truncate">
            {title}
          </h1>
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
