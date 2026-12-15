import React, { useState } from 'react';
import {
  Sparkles,
  FileSpreadsheet,
  FileText,
  X,
} from 'lucide-react';
import {
  PageHeader,
  Card,
  CardContent,
  Button,
  TextInput,
  DirectoryPicker,
  FileDropzone,
  JobPanel,
  Badge,
  FieldLabel,
  FormSection,
} from '../../ui';
import { useToast } from '../../ui/ToastProvider';
import { useAuth } from '../../context/AuthContext';
import { useDataManagementJob } from './useDataManagementJob';
import { extractErrorMessage } from '../../utils/errors';

/**
 * Data Transformation Page — One Row per TEI
 */
const CleaningPage = () => {
  const { user } = useAuth();
  const isViewer = user?.role === 'viewer';
  const { showToast } = useToast();
  const {
    uploadFile,
    authHeader,
    subscribeToJob,
    activeJobId,
    jobState,
    liveLogs,
    isStreaming,
    cancelActiveJob,
    resetJob,
  } = useDataManagementJob();

  const [selectedFile, setSelectedFile] = useState(null);
  const [outputDir, setOutputDir] = useState('/data/exports');
  const [filename, setFilename] = useState('');
  const [loading, setLoading] = useState(false);

  const handleFileChange = (file) => {
    setSelectedFile(file);
    if (file && !filename) {
      const cleanStem = file.name.replace(/\.csv$/i, '');
      setFilename(`transformed_${cleanStem}.csv`);
    }
  };

  const handleRun = async () => {
    if (!selectedFile) return;
    setLoading(true);
    try {
      const up = await uploadFile(selectedFile);
      const res = await fetch('/api/data-management/cleaning/run', {
        method: 'POST',
        headers: { ...authHeader(), 'Content-Type': 'application/json' },
        body: JSON.stringify({
          filepath: up.filepath,
          output_dir: outputDir || null,
          filename: filename.trim() || null,
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(extractErrorMessage(data, 'Data transformation job failed to start'));
      subscribeToJob(data.job_id);
      showToast(`Started data transformation job #${data.job_id}`, 'success');
    } catch (err) {
      showToast(err.message, 'error');
    } finally {
      setLoading(false);
    }
  };

  const effectiveOutFilename = filename.trim() || (selectedFile ? `transformed_${selectedFile.name}` : 'transformed_one_row_per_tei.csv');

  return (
    <div className="space-y-6 w-full">
      <PageHeader
        title="Data Transformation"
        breadcrumbs={[
          { label: 'Data Management', href: '/data-management' },
          { label: 'Data Transformation' },
        ]}
      />

      <Card>
        <CardContent className="space-y-5">
          <FormSection
            step="1"
            title="Input CSV File"
            action={
              selectedFile && (
                <button
                  type="button"
                  onClick={() => {
                    setSelectedFile(null);
                    setFilename('');
                  }}
                  className="text-xs text-slate-400 hover:text-slate-600 dark:hover:text-slate-200 font-semibold inline-flex items-center gap-1 cursor-pointer"
                >
                  <X className="w-3.5 h-3.5" /> Clear file
                </button>
              )
            }
          >
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4 items-start">
              <FileDropzone
                label="Tracker CSV File"
                tooltip="Upload the exported DHIS2 tracker CSV file to pivot into one row per tracked entity (patient)."
                accept=".csv"
                maxSize={100 * 1024 * 1024}
                value={selectedFile}
                onChange={handleFileChange}
              />
            </div>
          </FormSection>

          <FormSection step="2" title="Output Destination">
            <div className="grid grid-cols-1 md:grid-cols-3 gap-4 items-start">
              <div className="md:col-span-2">
                <DirectoryPicker
                  label="Output Directory"
                  tooltip="Folder where the transformed wide-format CSV file will be saved."
                  value={outputDir}
                  onChange={setOutputDir}
                />
              </div>
              <TextInput
                label="Output File Name"
                tooltip="Custom output filename for the transformed CSV."
                value={filename}
                onChange={(e) => setFilename(e.target.value)}
                placeholder={effectiveOutFilename}
                leadingIcon={<FileText className="w-4 h-4 text-slate-400" />}
              />
            </div>
          </FormSection>

          <div className="flex justify-center pt-2">
            <Button
              variant="primary"
              icon={<Sparkles className="w-4 h-4 mr-1.5" />}
              loading={loading}
              disabled={!selectedFile || isViewer}
              onClick={handleRun}
            >
              Start Transformation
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
        title="Transformation Progress"
      />
    </div>
  );
};

export default CleaningPage;
