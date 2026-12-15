import React, { useState, useEffect } from 'react';
import {
  FileSpreadsheet,
  Calendar,
  Database,
  Server,
  Table,
} from 'lucide-react';
import {
  PageHeader,
  Card,
  CardHeader,
  CardTitle,
  CardContent,
  Button,
  TextInput,
  DateInput,
  Select,
  Checkbox,
  FormSection,
  JobPanel,
  FileDropzone,
} from '../../ui';
import { useAuth } from '../../context/AuthContext';
import { useHmisJob } from './useHmisJob';
import {
  HmisConnectionCard,
  Dhis2OrgUnitSelect,
  BahmniVisitTypeSelect,
} from './HmisServerSelectors';
import HmisPreviewExportCard from './HmisPreviewExportCard';
import { HMIS_ETH_MONTHS } from './hmisMonths';

const ETH_MONTHS = HMIS_ETH_MONTHS;

const TAB_ITEMS = [
  { key: 'dhis2', label: 'DHIS2 Tracker', icon: Database },
  { key: 'openmrs', label: 'OpenMRS 3', icon: Server },
  { key: 'bahmni', label: 'Bahmni', icon: Server },
  { key: 'csv', label: 'CSV Extract', icon: FileSpreadsheet },
];

const DeliveryRegisterPage = () => {
  const { isViewer, authHeader } = useAuth();
  const {
    ethYear,
    ethMonth,
    calendarInfo,
    handleYearMonthChange,
    handleFileUpload,
    activeJobId,
    jobState,
    liveLogs,
    isStreaming,
    outputArtifacts,
    computedIndicators,
    handleSubmitJob,
    handleCancelJob,
    resetJob,
    previewTabRef,
  } = useHmisJob();

  // Opens a new browser tab synchronously on click; the generated workbook loads there automatically when ready
  const submitAndOpen = (endpoint, payload) =>
    handleSubmitJob(endpoint, payload, { openInNewTab: true, tabTitle: 'Delivery Register' });

  const [sourceTab, setSourceTab] = useState('dhis2');
  const [periodType, setPeriodType] = useState('reporting'); // 'reporting' | 'custom'
  const [customStartDate, setCustomStartDate] = useState('');
  const [customEndDate, setCustomEndDate] = useState('');
  const [facility, setFacility] = useState('');
  const [region, setRegion] = useState('');
  const [sheetPerFacility, setSheetPerFacility] = useState(false);
  const [dhis2System, setDhis2System] = useState('dhis2_online');
  const [programUid, setProgramUid] = useState('Maternal Inpatient Data');
  const [openmrsMode, setOpenmrsMode] = useState('live');
  const [openmrsCsvFile, setOpenmrsCsvFile] = useState(null);
  const [openmrsCsvPath, setOpenmrsCsvPath] = useState('');
  const [bahmniMode, setBahmniMode] = useState('live');
  const [bahmniVisitType, setBahmniVisitType] = useState('Delivery');
  const [bahmniCsvFile, setBahmniCsvFile] = useState(null);
  const [bahmniCsvPath, setBahmniCsvPath] = useState('');
  const [trackerCsvFile, setTrackerCsvFile] = useState(null);
  const [trackerCsvPath, setTrackerCsvPath] = useState('');

  useEffect(() => {
    if (!dhis2System) return;
    let isMounted = true;
    fetch(`/api/hmis/dhis2/programs?system=${dhis2System}`, { headers: authHeader() })
      .then((res) => (res.ok ? res.json() : null))
      .then((data) => {
        if (!isMounted || !data?.programs) return;
        const matched = data.programs.find(
          (p) =>
            p.name?.toLowerCase().includes('maternal') ||
            p.id === 'aLoraiFNkng'
        );
        if (matched) {
          setProgramUid(matched.id);
        }
      })
      .catch(() => {});
    return () => {
      isMounted = false;
    };
  }, [dhis2System, authHeader]);

  const startDate = calendarInfo?.gregorian_start || '';
  const endDate = calendarInfo?.gregorian_end || '';
  const effectiveStart = periodType === 'custom' ? (customStartDate || undefined) : (startDate || undefined);
  const effectiveEnd = periodType === 'custom' ? (customEndDate || undefined) : (endDate || undefined);

  const periodTag = (
    periodType === 'custom'
      ? (customStartDate && customEndDate ? `${customStartDate}_${customEndDate}` : 'custom')
      : (calendarInfo?.period_code || `${ethYear}${String(ethMonth).padStart(2, '0')}`)
  ).replace(/[^a-zA-Z0-9_-]/g, '_');

  const buildDefaultFilename = (sourceSuffix = '') =>
    `delivery_register${sourceSuffix ? `_${sourceSuffix}` : ''}_${periodTag}.xlsx`;

  const handleRunDhis2 = () => {
    submitAndOpen('/api/hmis/rmh/delivery-register-dhis2', {
      system: dhis2System,
      program_uid: programUid || 'Maternal Inpatient Data',
      org_unit: facility || undefined,
      start: effectiveStart,
      end: effectiveEnd,
      sheet_per_facility: sheetPerFacility,
      output_filename: buildDefaultFilename(),
    });
  };

  const handleRunOpenmrs = () => {
    submitAndOpen('/api/hmis/rmh/delivery-register-openmrs', {
      input_file: openmrsMode === 'csv' ? openmrsCsvPath || (openmrsCsvFile?.name || '') : undefined,
      visit_type: 'Delivery',
      start: effectiveStart,
      end: effectiveEnd,
      sheet_per_facility: sheetPerFacility,
      output_filename: buildDefaultFilename('openmrs'),
    });
  };

  const handleRunBahmni = () => {
    submitAndOpen('/api/hmis/rmh/delivery-register-bahmni', {
      input_file: bahmniMode === 'csv' ? bahmniCsvPath || (bahmniCsvFile?.name || '') : undefined,
      visit_type: bahmniVisitType || 'Delivery',
      start: effectiveStart,
      end: effectiveEnd,
      sheet_per_facility: sheetPerFacility,
      output_filename: buildDefaultFilename('bahmni'),
    });
  };

  const handleBahmniCsvSelect = async (file) => {
    setBahmniCsvFile(file);
    if (file) {
      const path = await handleFileUpload(file);
      if (path) setBahmniCsvPath(path);
    }
  };

  const handleRunCsv = () => {
    submitAndOpen('/api/hmis/rmh/delivery-register-csv', {
      input_file: trackerCsvPath || (trackerCsvFile?.name || ''),
      facility: facility || undefined,
      region: region || undefined,
      start: effectiveStart,
      end: effectiveEnd,
      sheet_per_facility: sheetPerFacility,
      output_filename: buildDefaultFilename('csv'),
    });
  };

  const handleTrackerCsvSelect = async (file) => {
    setTrackerCsvFile(file);
    if (file) {
      const path = await handleFileUpload(file);
      if (path) setTrackerCsvPath(path);
    }
  };

  const handleOpenmrsCsvSelect = async (file) => {
    setOpenmrsCsvFile(file);
    if (file) {
      const path = await handleFileUpload(file);
      if (path) setOpenmrsCsvPath(path);
    }
  };

  const renderPeriodSelector = (extraOption = null) => (
    <FormSection
      step="2"
      title="Reporting Period & Format"
      icon={<Calendar className="w-3.5 h-3.5" />}
      action={
        <div className="inline-flex rounded-lg p-0.5 bg-slate-200/70 dark:bg-slate-800 border border-slate-300/60 dark:border-slate-700 text-xs font-semibold">
          <button
            type="button"
            onClick={() => setPeriodType('reporting')}
            className={`px-3 py-1 rounded-md transition-all cursor-pointer ${
              periodType === 'reporting'
                ? 'bg-white dark:bg-slate-900 text-teal-700 dark:text-teal-300 shadow-xs'
                : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-slate-200'
            }`}
          >
            Reporting Period (Ethiopian)
          </button>
          <button
            type="button"
            onClick={() => setPeriodType('custom')}
            className={`px-3 py-1 rounded-md transition-all cursor-pointer ${
              periodType === 'custom'
                ? 'bg-white dark:bg-slate-900 text-teal-700 dark:text-teal-300 shadow-xs'
                : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-slate-200'
            }`}
          >
            Custom Period (Date Range)
          </button>
        </div>
      }
    >
      {periodType === 'reporting' ? (
        <div className={`grid grid-cols-1 ${extraOption ? 'sm:grid-cols-2 xl:grid-cols-4' : 'sm:grid-cols-3'} gap-4 items-end`}>
          <Select
            label="Ethiopian Year"
            value={ethYear}
            onChange={(e) => handleYearMonthChange(Number(e.target.value), ethMonth)}
            options={(calendarInfo?.available_years || ['2016', '2017', '2018', '2019']).map((y) => ({
              label: `${y} E.C.`,
              value: Number(y),
            }))}
          />
          <Select
            label="Ethiopian Month"
            value={ethMonth}
            onChange={(e) => handleYearMonthChange(ethYear, Number(e.target.value))}
            options={ETH_MONTHS.map((m) => ({
              label: m.name,
              value: m.val,
            }))}
          />
          <div className="min-h-[42px] flex items-center gap-2.5 px-3.5 py-2 bg-teal-50 dark:bg-teal-950/40 border border-teal-200 dark:border-teal-800 rounded-xl text-xs">
            <Calendar className="w-4 h-4 text-teal-600 dark:text-teal-400 flex-shrink-0" />
            <div className="truncate">
              <span className="font-bold text-teal-900 dark:text-teal-200">
                {startDate || '—'} → {endDate || '—'}
              </span>
              <span className="text-teal-600 dark:text-teal-400 font-medium ml-1.5">
                ({calendarInfo?.ethiopian_window ? `${calendarInfo.ethiopian_window} · ` : ''}{calendarInfo?.period_code || `${ethYear}${String(ethMonth).padStart(2, '0')}`})
              </span>
            </div>
          </div>
          {extraOption && (
            <div className="min-h-[42px] flex items-center">{extraOption}</div>
          )}
        </div>
      ) : (
        <div className={`grid grid-cols-1 ${extraOption ? 'sm:grid-cols-2 xl:grid-cols-4' : 'sm:grid-cols-3'} gap-4 items-end`}>
          <DateInput
            label="Start Date"
            value={customStartDate}
            onChange={(e) => setCustomStartDate(e.target.value)}
          />
          <DateInput
            label="End Date"
            value={customEndDate}
            onChange={(e) => setCustomEndDate(e.target.value)}
          />
          <div className="min-h-[42px] flex items-center gap-2.5 px-3.5 py-2 bg-teal-50 dark:bg-teal-950/40 border border-teal-200 dark:border-teal-800 rounded-xl text-xs">
            <Calendar className="w-4 h-4 text-teal-600 dark:text-teal-400 flex-shrink-0" />
            <div className="truncate">
              <span className="font-bold text-teal-900 dark:text-teal-200">
                {customStartDate || 'Start'} → {customEndDate || 'End'}
              </span>
              <span className="text-teal-600 dark:text-teal-400 font-medium ml-1.5">
                (Custom Range)
              </span>
            </div>
          </div>
          {extraOption && (
            <div className="min-h-[42px] flex items-center">{extraOption}</div>
          )}
        </div>
      )}
    </FormSection>
  );

  const tallies = computedIndicators || jobState?.artifacts?.tallies || {};
  const tallyEntries = Object.entries(tallies);

  return (
    <div className="space-y-6 w-full">
      <PageHeader
        title="Delivery Register Generator"
        breadcrumbs={[
          { label: 'Reporting', href: '/hmis' },
          { label: 'Delivery Register' },
        ]}
      />

      {/* Source Selection Tabs */}
      <div className="flex gap-2 p-1.5 bg-slate-100 dark:bg-slate-800/70 rounded-xl border border-slate-200/80 dark:border-slate-700/80 w-fit">
        {TAB_ITEMS.map(({ key, label, icon: Icon }) => (
          <button
            key={key}
            type="button"
            onClick={() => setSourceTab(key)}
            className={`flex items-center gap-2 px-5 py-2.5 rounded-lg text-sm font-bold transition-all ${
              sourceTab === key
                ? 'bg-white dark:bg-slate-900 text-teal-700 dark:text-teal-300 shadow-xs border border-slate-200 dark:border-slate-700'
                : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-slate-200'
            }`}
          >
            <Icon className="w-4 h-4" />
            {label}
          </button>
        ))}
      </div>

      {/* DHIS2 Tracker Form */}
      {sourceTab === 'dhis2' && (
        <Card>
          <CardContent className="space-y-5">
            <FormSection step="1" title="Data Source & Facility Scope">
              <HmisConnectionCard
                type="dhis2"
                selectedSystem={dhis2System}
                onSystemChange={setDhis2System}
              />
              <Dhis2OrgUnitSelect
                system={dhis2System}
                value={facility}
                onChange={setFacility}
                label="Facility"
              />
            </FormSection>
            {renderPeriodSelector(
              <Checkbox
                id="dhis2-sheet-split"
                checked={sheetPerFacility}
                onChange={(e) => setSheetPerFacility(e.target.checked)}
                label="Split by Facility"
                tooltip="Create a separate Excel sheet tab for each health facility instead of combining them into one table."
              />
            )}
            <div className="flex flex-col items-center gap-1.5 pt-2">
              <Button variant="primary" onClick={handleRunDhis2} disabled={isViewer || isStreaming}>
                <FileSpreadsheet className="w-4 h-4 mr-1.5" />
                Generate Register
              </Button>
              <span className="text-[11px] text-slate-500 dark:text-slate-400">
                Opens automatically in a new browser tab — choose folder and file name when you download.
              </span>
            </div>
          </CardContent>
        </Card>
      )}

      {/* OpenMRS 3 Form */}
      {sourceTab === 'openmrs' && (
        <Card>
          <CardContent className="space-y-5">
            <FormSection
              step="1"
              title="OpenMRS 3 Extraction Source"
              action={
                <div className="inline-flex rounded-md p-0.5 bg-slate-200/70 dark:bg-slate-800 border border-slate-200 dark:border-slate-700 text-xs font-medium">
                  <button
                    type="button"
                    onClick={() => setOpenmrsMode('live')}
                    className={`px-2.5 py-1 rounded transition-colors cursor-pointer ${
                      openmrsMode === 'live'
                        ? 'bg-white dark:bg-slate-700 text-teal-700 dark:text-teal-300 shadow-sm'
                        : 'text-slate-500 hover:text-slate-700'
                    }`}
                  >
                    Live Server
                  </button>
                  <button
                    type="button"
                    onClick={() => setOpenmrsMode('csv')}
                    className={`px-2.5 py-1 rounded transition-colors cursor-pointer ${
                      openmrsMode === 'csv'
                        ? 'bg-white dark:bg-slate-700 text-teal-700 dark:text-teal-300 shadow-sm'
                        : 'text-slate-500 hover:text-slate-700'
                    }`}
                  >
                    CSV Upload
                  </button>
                </div>
              }
            >
              {openmrsMode === 'live' ? (
                <HmisConnectionCard type="openmrs" />
              ) : (
                <div className="grid grid-cols-1 md:grid-cols-2 gap-4 items-start">
                  <div className="space-y-2">
                    <FileDropzone
                      label="Delivery CSV"
                      tooltip="Upload an OpenMRS 3 delivery register CSV extract to format into the MOH register template."
                      accept=".csv"
                      onFileSelect={handleOpenmrsCsvSelect}
                    />
                    {openmrsCsvFile && (
                      <div className="px-3 py-2 bg-teal-50 dark:bg-teal-950/30 border border-teal-200 dark:border-teal-800 rounded-lg text-xs flex items-center justify-between text-teal-800 dark:text-teal-200">
                        <span className="font-medium truncate">{openmrsCsvFile.name}</span>
                        <span className="text-teal-600/70">{(openmrsCsvFile.size / 1024).toFixed(1)} KB</span>
                      </div>
                    )}
                  </div>
                </div>
              )}
            </FormSection>
            {renderPeriodSelector(
              <Checkbox
                id="openmrs-sheet-split"
                checked={sheetPerFacility}
                onChange={(e) => setSheetPerFacility(e.target.checked)}
                label="Split by Facility"
                tooltip="Create a separate Excel sheet tab for each health facility instead of combining them into one table."
              />
            )}
            <div className="flex flex-col items-center gap-1.5 pt-2">
              <Button variant="primary" onClick={handleRunOpenmrs} disabled={isViewer || isStreaming}>
                <FileSpreadsheet className="w-4 h-4 mr-1.5" />
                Generate Register
              </Button>
              <span className="text-[11px] text-slate-500 dark:text-slate-400">
                Opens automatically in a new browser tab — choose folder and file name when you download.
              </span>
            </div>
          </CardContent>
        </Card>
      )}

      {/* Bahmni Form */}
      {sourceTab === 'bahmni' && (
        <Card>
          <CardContent className="space-y-5">
            <FormSection
              step="1"
              title="Bahmni Extraction Source"
              action={
                <div className="inline-flex rounded-md p-0.5 bg-slate-200/70 dark:bg-slate-800 border border-slate-200 dark:border-slate-700 text-xs font-medium">
                  <button
                    type="button"
                    onClick={() => setBahmniMode('live')}
                    className={`px-2.5 py-1 rounded transition-colors cursor-pointer ${
                      bahmniMode === 'live'
                        ? 'bg-white dark:bg-slate-700 text-teal-700 dark:text-teal-300 shadow-sm'
                        : 'text-slate-500 hover:text-slate-700'
                    }`}
                  >
                    Live Server
                  </button>
                  <button
                    type="button"
                    onClick={() => setBahmniMode('csv')}
                    className={`px-2.5 py-1 rounded transition-colors cursor-pointer ${
                      bahmniMode === 'csv'
                        ? 'bg-white dark:bg-slate-700 text-teal-700 dark:text-teal-300 shadow-sm'
                        : 'text-slate-500 hover:text-slate-700'
                    }`}
                  >
                    CSV Upload
                  </button>
                </div>
              }
            >
              {bahmniMode === 'live' ? (
                <div className="grid grid-cols-1 xl:grid-cols-3 gap-4 items-start">
                  <div className="xl:col-span-2">
                    <HmisConnectionCard type="bahmni" />
                  </div>
                  <BahmniVisitTypeSelect
                    value={bahmniVisitType}
                    onChange={setBahmniVisitType}
                    defaultType="Delivery"
                  />
                </div>
              ) : (
                <div className="grid grid-cols-1 md:grid-cols-2 gap-4 items-start">
                  <div className="space-y-2">
                    <FileDropzone
                      label="Bahmni Delivery CSV"
                      tooltip="Upload a Bahmni delivery CSV export to generate the MOH delivery register."
                      accept=".csv"
                      onFileSelect={handleBahmniCsvSelect}
                    />
                    {bahmniCsvFile && (
                      <div className="px-3 py-2 bg-teal-50 dark:bg-teal-950/30 border border-teal-200 dark:border-teal-800 rounded-lg text-xs flex items-center justify-between text-teal-800 dark:text-teal-200">
                        <span className="font-medium truncate">{bahmniCsvFile.name}</span>
                        <span className="text-teal-600/70">{(bahmniCsvFile.size / 1024).toFixed(1)} KB</span>
                      </div>
                    )}
                  </div>
                </div>
              )}
            </FormSection>
            {renderPeriodSelector(
              <Checkbox
                id="bahmni-delivery-sheet-split"
                checked={sheetPerFacility}
                onChange={(e) => setSheetPerFacility(e.target.checked)}
                label="Split by Facility"
                tooltip="Create a separate Excel sheet tab for each health facility instead of combining them into one table."
              />
            )}
            <div className="flex flex-col items-center gap-1.5 pt-2">
              <Button
                variant="primary"
                onClick={handleRunBahmni}
                disabled={isViewer || isStreaming || (bahmniMode === 'csv' && !bahmniCsvFile && !bahmniCsvPath)}
              >
                <FileSpreadsheet className="w-4 h-4 mr-1.5" />
                Generate Delivery Register from Bahmni
              </Button>
              <span className="text-[11px] text-slate-500 dark:text-slate-400">
                Opens automatically in a new browser tab — choose folder and file name when you download.
              </span>
            </div>
          </CardContent>
        </Card>
      )}

      {/* CSV Extract Form */}
      {sourceTab === 'csv' && (
        <Card>
          <CardContent className="space-y-5">
            <FormSection step="1" title="CSV File & Header Metadata">
              <div className="grid grid-cols-1 lg:grid-cols-2 gap-4 items-start">
                <div className="space-y-2">
                  <FileDropzone
                    label="Delivery CSV File"
                    tooltip="Upload a tracker CSV extract exported from DHIS2 or an EMR to build the delivery register."
                    accept=".csv"
                    onFileSelect={handleTrackerCsvSelect}
                  />
                  {trackerCsvFile && (
                    <div className="px-3 py-2 bg-teal-50 dark:bg-teal-950/30 border border-teal-200 dark:border-teal-800 rounded-lg text-xs flex items-center justify-between text-teal-800 dark:text-teal-200">
                      <span className="font-medium truncate">{trackerCsvFile.name}</span>
                      <span className="text-teal-600/70">{(trackerCsvFile.size / 1024).toFixed(1)} KB</span>
                    </div>
                  )}
                </div>
                <div className="space-y-3">
                  <TextInput
                    label="Facility"
                    tooltip="Optional facility name filter written into the generated register header."
                    value={facility}
                    onChange={(e) => setFacility(e.target.value)}
                    placeholder="Leave blank for all"
                  />
                  <TextInput
                    label="Region"
                    tooltip="Optional region filter written into the generated register header."
                    value={region}
                    onChange={(e) => setRegion(e.target.value)}
                    placeholder="e.g. Amhara"
                  />
                </div>
              </div>
            </FormSection>
            {renderPeriodSelector(
              <Checkbox
                id="csv-sheet-split"
                checked={sheetPerFacility}
                onChange={(e) => setSheetPerFacility(e.target.checked)}
                label="Split by Facility"
                tooltip="Create a separate Excel sheet tab for each health facility instead of combining them into one table."
              />
            )}
            <div className="flex flex-col items-center gap-1.5 pt-2">
              <Button variant="primary" onClick={handleRunCsv} disabled={isViewer || isStreaming || (!trackerCsvFile && !trackerCsvPath)}>
                <FileSpreadsheet className="w-4 h-4 mr-1.5" />
                Generate Register
              </Button>
              <span className="text-[11px] text-slate-500 dark:text-slate-400">
                Opens automatically in a new browser tab — choose folder and file name when you download.
              </span>
            </div>
          </CardContent>
        </Card>
      )}

      {/* Pre-Export Register Browser Viewer & Local Save/Export */}
      <HmisPreviewExportCard
        jobState={jobState}
        outputArtifacts={outputArtifacts}
        computedIndicators={computedIndicators}
        mode="register"
        title="Delivery Register Preview & Export"
        fallbackFilename={buildDefaultFilename()}

        pendingTabRef={previewTabRef}
        autoOpenBrowserTab
      />

      {/* Job Panel */}
      <JobPanel
        jobId={activeJobId}
        jobState={jobState}
        logs={liveLogs}
        liveLogs={liveLogs}
        isStreaming={isStreaming}
        onCancel={handleCancelJob}
        onReset={resetJob}
        onDismiss={resetJob}
        autoSaveOnComplete={false}
        showDownloadButtons={false}
      />

      {/* Tallies */}
      {tallyEntries.length > 0 && (
        <Card>
          <CardHeader className="pb-2">
            <CardTitle className="text-sm">
              <Table className="w-4 h-4 text-teal-600" />
              Summary Tallies
            </CardTitle>
          </CardHeader>
          <CardContent className="pt-0">
            <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-5 gap-2">
              {tallyEntries.map(([label, val]) => (
                <div
                  key={label}
                  className="p-2.5 bg-slate-50 dark:bg-slate-800/50 border border-slate-200 dark:border-slate-700/60 rounded-lg"
                >
                  <span className="text-[11px] text-slate-500 block truncate" title={label}>{label}</span>
                  <span className="font-bold text-sm text-teal-700 dark:text-teal-400 block mt-0.5">{val}</span>
                </div>
              ))}
            </div>
          </CardContent>
        </Card>
      )}
    </div>
  );
};

export default DeliveryRegisterPage;
