import React, { useState } from 'react';
import { Upload, Eye, Play, Globe, Laptop } from 'lucide-react';
import {
  PageHeader,
  Card,
  CardContent,
  Button,
  FileDropzone,
  FormSection,
  JobPanel,
  ConfirmDialog,
} from '../../ui';
import { useToast } from '../../ui/ToastProvider';
import { useAuth } from '../../context/AuthContext';
import { useDataManagementJob } from './useDataManagementJob';
import { extractErrorMessage } from '../../utils/errors';

/**
 * CSV Import Page -> DHIS2 Tracker
 */
const CsvImportPage = () => {
  const { user } = useAuth();
  const isViewer = user?.role === 'viewer';
  const { showToast } = useToast();
  const {
    uploadFile,
    authHeader,
    vaultConns,
    subscribeToJob,
    activeJobId,
    jobState,
    liveLogs,
    isStreaming,
    cancelActiveJob,
    resetJob,
  } = useDataManagementJob();

  const [file, setFile] = useState(null);
  const [targetInstance, setTargetInstance] = useState(null);
  const [loading, setLoading] = useState(false);
  const [showConfirm, setShowConfirm] = useState(false);

  const onlineInfo = vaultConns?.online;
  const offlineInfo = vaultConns?.offline;

  const handleDryRun = async () => {
    if (!file) return;
    if (!targetInstance) {
      showToast('Please select a target DHIS2 instance (Online or Offline)', 'error');
      return;
    }
    setLoading(true);
    try {
      const up = await uploadFile(file);
      const res = await fetch('/api/data-management/csv-import/dry-run', {
        method: 'POST',
        headers: { ...authHeader(), 'Content-Type': 'application/json' },
        body: JSON.stringify({ filepath: up.filepath, target_instance: targetInstance }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(extractErrorMessage(data, 'Dry-run validation failed'));
      subscribeToJob(data.job_id);
      showToast(`Validating CSV with dry-run job #${data.job_id}`, 'info');
    } catch (err) {
      showToast(err.message, 'error');
    } finally {
      setLoading(false);
    }
  };

  const handleCommit = async () => {
    if (!file) return;
    if (!targetInstance) {
      showToast('Please select a target DHIS2 instance (Online or Offline)', 'error');
      return;
    }
    setLoading(true);
    try {
      const up = await uploadFile(file);
      const res = await fetch('/api/data-management/csv-import/run', {
        method: 'POST',
        headers: { ...authHeader(), 'Content-Type': 'application/json' },
        body: JSON.stringify({ filepath: up.filepath, target_instance: targetInstance }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(extractErrorMessage(data, 'Import failed to start'));
      subscribeToJob(data.job_id);
      showToast(`Started DHIS2 tracker data import job #${data.job_id}`, 'success');
    } catch (err) {
      showToast(err.message, 'error');
    } finally {
      setLoading(false);
      setShowConfirm(false);
    }
  };

  const destName = targetInstance === 'dhis2_offline' ? 'Offline DHIS2' : targetInstance === 'dhis2_online' ? 'Online DHIS2' : 'DHIS2';

  return (
    <div className="space-y-6 w-full">
      <PageHeader
        title="DHIS2 Tracker Data Import"
        breadcrumbs={[
          { label: 'Data Management', href: '/data-management' },
          { label: 'Tracker Data Import' },
        ]}
      />

      <Card>
        <CardContent className="space-y-5">
          {/* Step 1: Target Instance Selector */}
          <FormSection step="1" title="Target DHIS2 Instance">
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <button
                type="button"
                onClick={() => setTargetInstance('dhis2_online')}
                className={`p-3 rounded-xl border text-left flex items-center justify-between transition-all ${
                  targetInstance === 'dhis2_online'
                    ? 'border-teal-500 bg-teal-50/70 dark:bg-teal-950/30 ring-1 ring-teal-500'
                    : 'border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/60 hover:bg-slate-50 dark:hover:bg-slate-800/60'
                }`}
              >
                <div className="flex items-center gap-3 min-w-0">
                  <Globe className="w-5 h-5 text-emerald-600 dark:text-emerald-400 shrink-0" />
                  <div className="min-w-0">
                    <span className="font-semibold text-sm text-slate-800 dark:text-slate-100 block">Online DHIS2</span>
                    <span className="font-mono text-xs text-slate-500 truncate block max-w-[220px]">
                      {onlineInfo?.effective_url || 'https://central.dhis2.org'}
                    </span>
                  </div>
                </div>
                <span className="text-xs font-medium px-2 py-0.5 rounded bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-400 shrink-0">
                  {onlineInfo?.source === 'env' ? 'Env' : 'Vault'}
                </span>
              </button>

              <button
                type="button"
                onClick={() => setTargetInstance('dhis2_offline')}
                className={`p-3 rounded-xl border text-left flex items-center justify-between transition-all ${
                  targetInstance === 'dhis2_offline'
                    ? 'border-teal-500 bg-teal-50/70 dark:bg-teal-950/30 ring-1 ring-teal-500'
                    : 'border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/60 hover:bg-slate-50 dark:hover:bg-slate-800/60'
                }`}
              >
                <div className="flex items-center gap-3 min-w-0">
                  <Laptop className="w-5 h-5 text-teal-600 dark:text-teal-400 shrink-0" />
                  <div className="min-w-0">
                    <span className="font-semibold text-sm text-slate-800 dark:text-slate-100 block">Offline DHIS2</span>
                    <span className="font-mono text-xs text-slate-500 truncate block max-w-[220px]">
                      {offlineInfo?.effective_url || 'http://localhost:8080'}
                    </span>
                  </div>
                </div>
                <span className="text-xs font-medium px-2 py-0.5 rounded bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-400 shrink-0">
                  {offlineInfo?.source === 'env' ? 'Env' : 'Vault'}
                </span>
              </button>
            </div>
          </FormSection>

          {/* Step 2: Tracker CSV File */}
          <FormSection step="2" title="Tracker CSV Data File">
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4 items-start">
              <FileDropzone
                label="Tracker CSV File"
                tooltip="Upload a DHIS2 tracker export CSV file to validate or import into the selected instance."
                accept=".csv"
                maxSize={100 * 1024 * 1024}
                value={file}
                onChange={setFile}
              />
            </div>
          </FormSection>

          <div className="flex items-center justify-center gap-3 pt-2">
            <Button
              variant="secondary"
              icon={<Eye className="w-4 h-4 mr-1.5" />}
              loading={loading}
              disabled={!file || !targetInstance || isViewer}
              onClick={handleDryRun}
            >
              Validate & Preview (Dry-Run)
            </Button>
            <Button
              variant="primary"
              icon={<Play className="w-4 h-4 mr-1.5" />}
              loading={loading}
              disabled={!file || !targetInstance || isViewer}
              onClick={() => setShowConfirm(true)}
            >
              Import to DHIS2
            </Button>
          </div>
        </CardContent>
      </Card>

      <JobPanel
        jobId={activeJobId}
        jobState={jobState}
        logs={liveLogs}
        isStreaming={isStreaming}
        onCancel={cancelActiveJob}
        onReset={resetJob}
        title="Tracker Data Import Progress"
      />

      <ConfirmDialog
        open={showConfirm}
        targetSystem={targetInstance}
        title="Confirm DHIS2 Tracker Data Import"
        message={`Are you sure you want to write and commit records from "${file?.name}" into ${destName}?`}
        confirmText="Confirm & Import"
        onConfirm={handleCommit}
        onCancel={() => setShowConfirm(false)}
      />
    </div>
  );
};

export default CsvImportPage;
