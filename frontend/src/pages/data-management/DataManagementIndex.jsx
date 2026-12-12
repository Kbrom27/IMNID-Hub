import React, { useState, useMemo } from 'react';
import {
  Sparkles,
  BookOpen,
  Download,
  FileSpreadsheet,
  Upload,
  Package,
  RefreshCw,
  Clock,
  Database,
  RotateCcw,
  Link as LinkIcon,
  Search,
  Share2,
  Layers,
  X,
} from 'lucide-react';
import { PageHeader } from '../../ui';
import HubModuleCard from '../../components/HubModuleCard';
import { useI18n } from '../../context/I18nContext';

const TOOL_GROUPS = [
  {
    id: 'transform',
    title: 'Transform & Prepare',
    icon: Sparkles,
    tools: [
      {
        id: 'cleaning',
        title: 'Data Transformation',
        description: 'Reshape raw tracker events into clean One-Row-Per-TEI workbooks for review or import.',
        icon: Sparkles,
        path: '/data-management/cleaning',
      },
      {
        id: 'dictionary',
        title: 'Data Dictionary Generator',
        description: 'Export program stages, data elements, and option sets into a documented Excel dictionary.',
        icon: BookOpen,
        path: '/data-management/data-dictionary',
      },
    ],
  },
  {
    id: 'export',
    title: 'Export & Analytics',
    icon: Download,
    tools: [
      {
        id: 'analysis-export',
        title: 'Analytical Data Export',
        description: 'Wide-format cohort spreadsheets with toggleable DHIS2 codes or human-readable labels.',
        icon: FileSpreadsheet,
        path: '/data-management/analysis-export',
      },
      {
        id: 'export',
        title: 'Data Export for Syncing',
        description: 'Extract facility-filtered DHIS2 Tracker packages ready for offline ↔ online transfer.',
        icon: Download,
        path: '/data-management/data-export',
      },
    ],
  },
  {
    id: 'import',
    title: 'Import & Ingestion',
    icon: Upload,
    tools: [
      {
        id: 'csv-import',
        title: 'DHIS2 Tracker Data Import',
        description: 'Bulk CSV/Excel Tracker importer with pre-flight dry-run checks and value-level logging.',
        icon: Upload,
        path: '/data-management/csv-import',
      },
      {
        id: 'metadata-import',
        title: 'Metadata Importer',
        description: 'Deploy DHIS2 metadata bundles, program stages, and option sets into target servers.',
        icon: Package,
        path: '/data-management/metadata-import',
      },
    ],
  },
  {
    id: 'sync',
    title: 'Sync & Linking',
    icon: Share2,
    tools: [
      {
        id: 'dhis2-sync',
        title: 'DHIS2 Direct Sync',
        description: 'Synchronize enrollments and clinical events bi-directionally between offline and online DHIS2.',
        icon: RefreshCw,
        path: '/data-management/dhis2-sync',
      },
      {
        id: 'dhis2-sync-scheduler',
        title: 'DHIS2 Sync Scheduler',
        description: 'Automate recurring schedules for Offline ↔ Online DHIS2, NCF → NID, and DHIS2 → REDCap.',
        icon: Clock,
        path: '/data-management/dhis2-sync-scheduler',
      },
      {
        id: 'redcap-import',
        title: 'DHIS to REDCap Sync',
        description: 'Extract neonatal Tracker records across facilities and commit mapped eCRFs into REDCap.',
        icon: Database,
        path: '/data-management/redcap-import',
      },
      {
        id: 'ncf-nid-sync',
        title: 'NCF to NID Sync',
        description: 'Cross-program neonatal sync from local NCF to national NID with completion promotion.',
        icon: RotateCcw,
        path: '/data-management/ncf-nid-sync',
      },
      {
        id: 'mother-neonate-linker',
        title: 'Mother-Neonate Linker',
        description: 'Match and link maternal delivery enrollments with newborn NICU records in DHIS2.',
        icon: LinkIcon,
        path: '/data-management/mother-neonate-linker',
      },
    ],
  },
];

const DataManagementIndex = () => {
  const { t } = useI18n();
  const [searchTerm, setSearchTerm] = useState('');

  const filteredGroups = useMemo(() => {
    if (!searchTerm.trim()) return TOOL_GROUPS;
    const term = searchTerm.toLowerCase().trim();
    return TOOL_GROUPS.map((group) => {
      const matchingTools = group.tools.filter(
        (tool) =>
          tool.title.toLowerCase().includes(term) ||
          (tool.description && tool.description.toLowerCase().includes(term))
      );
      return {
        ...group,
        tools: matchingTools,
      };
    }).filter((group) => group.tools.length > 0);
  }, [searchTerm]);

  return (
    <div className="space-y-6 w-full">
      {/* Standard PageHeader with Breadcrumb, Title, Subtitle, and Search Filter */}
      <PageHeader
        title={t('nav.dataManagement', 'Data Management')}
        subtitle={t(
          'dm.subtitle',
          'Clean, export, transform, import, and synchronize DHIS2, REDCap, and NCF/NID records.'
        )}
        breadcrumbs={[
          { label: t('nav.overview', 'Overview'), to: '/' },
          { label: t('nav.dataManagement', 'Data Management'), to: '/data-management' },
        ]}
        actions={
          <div className="relative w-full sm:w-72">
            <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
            <input
              type="text"
              placeholder={t('dm.searchPlaceholder', 'Search data management tools...')}
              value={searchTerm}
              onChange={(e) => setSearchTerm(e.target.value)}
              className="w-full pl-9 pr-8 py-2 text-sm rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 text-slate-900 dark:text-slate-100 placeholder-slate-400 focus:outline-none focus:ring-2 focus:ring-teal-500 shadow-xs"
            />
            {searchTerm && (
              <button
                type="button"
                onClick={() => setSearchTerm('')}
                className="absolute right-2.5 top-1/2 -translate-y-1/2 p-0.5 text-slate-400 hover:text-slate-600 dark:hover:text-slate-200 rounded"
                aria-label="Clear search"
              >
                <X className="w-3.5 h-3.5" />
              </button>
            )}
          </div>
        }
      />

      {/* Tool Groups */}
      {filteredGroups.length === 0 ? (
        <div className="p-12 text-center bg-white dark:bg-slate-900 rounded-xl border border-slate-200 dark:border-slate-800">
          <Layers className="w-8 h-8 text-slate-300 dark:text-slate-600 mx-auto mb-2" />
          <p className="text-base font-semibold text-slate-700 dark:text-slate-300">
            No tools match &quot;{searchTerm}&quot;
          </p>
          <p className="text-sm text-slate-500 dark:text-slate-400 mt-1">
            Try a different search keyword or clear the search field.
          </p>
        </div>
      ) : (
        <div className="space-y-8">
          {filteredGroups.map((group) => {
            const GroupIcon = group.icon;
            return (
              <div key={group.id} className="space-y-4">
                <div className="flex items-center gap-2.5 pb-2 border-b border-slate-200 dark:border-slate-800">
                  <div className="w-7 h-7 rounded-lg bg-teal-50 dark:bg-teal-950/60 flex items-center justify-center text-teal-600 dark:text-teal-400 border border-teal-200/60 dark:border-teal-800/60 flex-shrink-0">
                    <GroupIcon className="w-4 h-4" />
                  </div>
                  <h2 className="text-base font-bold text-slate-900 dark:text-slate-100 tracking-tight">
                    {group.title}
                  </h2>
                </div>

                <div className="grid grid-cols-1 md:grid-cols-2 gap-4 sm:gap-5">
                  {group.tools.map((item) => (
                    <HubModuleCard
                      key={item.id}
                      to={item.path}
                      title={item.title}
                      description={item.description}
                      icon={item.icon}
                    />
                  ))}
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
};

export default DataManagementIndex;
