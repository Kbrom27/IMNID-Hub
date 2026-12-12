import React, { lazy, Suspense } from 'react';
import { useParams, useSearchParams } from 'react-router-dom';
import { Spinner } from '../ui';

const DataManagementIndex = lazy(() => import('./data-management/DataManagementIndex'));
const Dhis2SyncPage = lazy(() => import('./data-management/Dhis2SyncPage'));
const Dhis2SyncSchedulerPage = lazy(() => import('./data-management/Dhis2SyncSchedulerPage'));
const CsvImportPage = lazy(() => import('./data-management/CsvImportPage'));
const MetadataImportPage = lazy(() => import('./data-management/MetadataImportPage'));
const CleaningPage = lazy(() => import('./data-management/CleaningPage'));
const AnalysisExportPage = lazy(() => import('./data-management/AnalysisExportPage'));
const DataExportPage = lazy(() => import('./data-management/DataExportPage'));
const DataDictionaryPage = lazy(() => import('./data-management/DataDictionaryPage'));
const RedcapImportPage = lazy(() => import('./data-management/RedcapImportPage'));
const NcfNidSyncPage = lazy(() => import('./data-management/NcfNidSyncPage'));
const MotherNeonateLinkerPage = lazy(() => import('./data-management/MotherNeonateLinkerPage'));

const SUBPAGES = {
  'dhis2-sync': Dhis2SyncPage,
  dhis2_sync: Dhis2SyncPage,
  'dhis2-sync-scheduler': Dhis2SyncSchedulerPage,
  dhis2_sync_scheduler: Dhis2SyncSchedulerPage,
  'csv-import': CsvImportPage,
  csv_import: CsvImportPage,
  'metadata-import': MetadataImportPage,
  metadata_import: MetadataImportPage,
  cleaning: CleaningPage,
  'analysis-export': AnalysisExportPage,
  analysis_export: AnalysisExportPage,
  'data-export': DataExportPage,
  data_export: DataExportPage,
  export: DataExportPage,
  'data-dictionary': DataDictionaryPage,
  data_dictionary: DataDictionaryPage,
  dictionary: DataDictionaryPage,
  'redcap-import': RedcapImportPage,
  redcap_import: RedcapImportPage,
  'ncf-nid-sync': NcfNidSyncPage,
  ncf_nid_sync: NcfNidSyncPage,
  'mother-neonate-linker': MotherNeonateLinkerPage,
  mother_neonate_linker: MotherNeonateLinkerPage,
};

const SubViewFallback = () => (
  <div className="min-h-[40vh] flex flex-col items-center justify-center p-8 text-slate-400 gap-2.5">
    <Spinner size="lg" />
    <span className="text-xs font-semibold tracking-wider uppercase text-slate-500">
      Loading tool...
    </span>
  </div>
);

const DataManagementPage = () => {
  const { feature } = useParams();
  const [searchParams] = useSearchParams();
  const tab = searchParams.get('tab');

  const TargetPage = SUBPAGES[feature] || SUBPAGES[tab] || DataManagementIndex;
  return (
    <Suspense fallback={<SubViewFallback />}>
      <TargetPage />
    </Suspense>
  );
};

export default DataManagementPage;
