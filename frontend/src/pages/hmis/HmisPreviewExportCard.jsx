import React, { useState, useEffect, useCallback, useMemo } from 'react';
import {
  Download,
  FolderCheck,
  Search,
  FileSpreadsheet,
  ChevronLeft,
  ChevronRight,
  Eye,
  CheckCircle2,
  Loader2,
  AlertCircle,
} from 'lucide-react';
import Card, { CardHeader, CardTitle, CardContent } from '../../ui/Card';
import Button from '../../ui/Button';
import TextInput from '../../ui/TextInput';
import Badge from '../../ui/Badge';
import { useAuth } from '../../context/AuthContext';
import { useToast } from '../../ui/ToastProvider';
import {
  useStoredDirectoryHandle,
  saveBlobToDirectory,
  saveBlobWithPicker,
  triggerBrowserDownload,
} from '../../utils/localFileSystem';

const stripDir = (p) => {
  if (!p) return '';
  return String(p).split(/[/\\]/).pop() || String(p);
};

/**
 * Shared Pre-Export Preview & Explicit Local Save/Export Panel for
 * Delivery Register, NICU Register, 01.2 RMH Report, and 04.2 NCH Report.
 *
 * Ensures generated reports/registers are displayed cleanly in the browser
 * first and only downloaded / saved to the user's computer on explicit click.
 */
const HmisPreviewExportCard = ({
  jobState,
  outputArtifacts,
  computedIndicators,
  mode = 'register',
  title = 'Preview & Export',
  fallbackFilename = 'hmis_export.xlsx',
}) => {
  const { authHeader } = useAuth();
  const { showToast } = useToast();
  const localFolder = useStoredDirectoryHandle();

  const isCompleted = jobState?.status === 'completed';

  const targetFilename = useMemo(() => {
    const raw =
      jobState?.artifacts?.filename ||
      stripDir(jobState?.artifacts?.preview_file) ||
      stripDir(jobState?.artifacts?.output_file) ||
      stripDir(jobState?.result_file) ||
      (Array.isArray(outputArtifacts) && outputArtifacts[0]) ||
      outputArtifacts?.filename ||
      '';
    return stripDir(raw) || '';
  }, [jobState, outputArtifacts]);

  const [previewData, setPreviewData] = useState(null);
  const [loading, setLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState('');
  const [selectedSheet, setSelectedSheet] = useState('');
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(50);
  const [searchInput, setSearchInput] = useState('');
  const [appliedSearch, setAppliedSearch] = useState('');
  const [statusFilter, setStatusFilter] = useState('all'); // all | computed | unavailable (reports)
  const [saving, setSaving] = useState(false);
  const [savedLabel, setSavedLabel] = useState('');

  // Reset state when a new file/job completes
  useEffect(() => {
    setSelectedSheet('');
    setPage(1);
    setSearchInput('');
    setAppliedSearch('');
    setStatusFilter('all');
    setSavedLabel('');
    setErrorMsg('');
    if (!isCompleted || !targetFilename) {
      setPreviewData(null);
    }
  }, [targetFilename, isCompleted]);

  // Debounce search query slightly for smooth register filtering
  useEffect(() => {
    const t = setTimeout(() => {
      setAppliedSearch(searchInput.trim());
      setPage(1);
    }, 200);
    return () => clearTimeout(t);
  }, [searchInput]);

  const loadPreview = useCallback(async () => {
    if (!isCompleted || !targetFilename) return;
    setLoading(true);
    setErrorMsg('');
    try {
      const qs = new URLSearchParams();
      if (selectedSheet) qs.set('sheet', selectedSheet);
      qs.set('page', String(page));
      qs.set('page_size', String(pageSize));
      if (appliedSearch) qs.set('search', appliedSearch);

      const url = `/api/hmis/preview/${encodeURIComponent(targetFilename)}?${qs.toString()}`;
      const res = await fetch(url, { headers: authHeader() });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.detail || `Failed to load preview (HTTP ${res.status})`);
      }
      const data = await res.json();
      setPreviewData(data);
    } catch (err) {
      setErrorMsg(err.message || 'Could not load preview.');
    } finally {
      setLoading(false);
    }
  }, [isCompleted, targetFilename, selectedSheet, page, pageSize, appliedSearch, authHeader]);

  useEffect(() => {
    loadPreview();
  }, [loadPreview]);

  const fetchExportBlob = async () => {
    const fname = targetFilename || fallbackFilename;
    const downloadParam = jobState?.artifacts?.output_file || jobState?.artifacts?.preview_file || fname;
    const res = await fetch(`/api/hmis/download/${encodeURIComponent(downloadParam)}`, {
      headers: authHeader(),
    });
    if (!res.ok) {
      // Retry by bare basename if path param wasn't directly matched
      if (downloadParam !== fname) {
        const retry = await fetch(`/api/hmis/download/${encodeURIComponent(fname)}`, {
          headers: authHeader(),
        });
        if (retry.ok) return { blob: await retry.blob(), name: fname };
      }
      throw new Error(`Download failed (HTTP ${res.status})`);
    }
    return { blob: await res.blob(), name: fname };
  };

  const handleSaveAsPicker = async () => {
    setSaving(true);
    try {
      const { blob, name } = await fetchExportBlob();
      if (typeof window !== 'undefined' && 'showSaveFilePicker' in window) {
        try {
          const handle = await saveBlobWithPicker(name, blob);
          if (handle) {
            const savedName = handle.name || name;
            setSavedLabel(`Saved "${savedName}" to your computer`);
            showToast(`Exported "${savedName}" cleanly`, 'success');
            return;
          }
        } catch (err) {
          if (err?.name === 'AbortError') return;
        }
      }
      if (localFolder?.handle) {
        await saveBlobToDirectory(localFolder.handle, name, blob);
        setSavedLabel(`Saved "${name}" to ${localFolder.name}`);
        showToast(`Saved "${name}" to local folder "${localFolder.name}"`, 'success');
        return;
      }
      triggerBrowserDownload(blob, name);
      setSavedLabel(`Downloaded "${name}"`);
      showToast(`Exported "${name}" to Downloads`, 'success');
    } catch (err) {
      showToast(err.message || 'Export failed', 'error');
    } finally {
      setSaving(false);
    }
  };

  const handleQuickDownload = async () => {
    setSaving(true);
    try {
      const { blob, name } = await fetchExportBlob();
      if (localFolder?.handle) {
        try {
          await saveBlobToDirectory(localFolder.handle, name, blob);
          setSavedLabel(`Saved "${name}" to ${localFolder.name}`);
          showToast(`Saved "${name}" to local folder "${localFolder.name}"`, 'success');
          return;
        } catch {
          // Fall back to standard browser download
        }
      }
      triggerBrowserDownload(blob, name);
      setSavedLabel(`Downloaded "${name}"`);
      showToast(`Downloaded "${name}"`, 'success');
    } catch (err) {
      showToast(err.message || 'Download failed', 'error');
    } finally {
      setSaving(false);
    }
  };

  if (!isCompleted || (!targetFilename && !computedIndicators)) {
    return null;
  }

  const isReportPreview = previewData?.kind === 'aggregate_report';
  const sheets = previewData?.sheets || [];
  const activeSheet = previewData?.selected_sheet || selectedSheet;

  // Report filtered rows
  const reportRows = (previewData?.rows || []).filter((r) => {
    if (statusFilter === 'computed') {
      return r.status === 'HEADER' || (r.value !== 'Not available' && r.value !== null && r.value !== undefined);
    }
    if (statusFilter === 'unavailable') {
      return r.status === 'HEADER' || r.value === 'Not available';
    }
    return true;
  });

  // Fallback indicator entries if report JSON isn't present
  const fallbackIndicatorEntries = Object.entries(computedIndicators || {}).filter(
    ([k]) => !String(k).startsWith('row_')
  );

  return (
    <Card className="border-teal-200/80 dark:border-teal-800/60">
      <CardHeader className="pb-3 border-b border-slate-100 dark:border-slate-800">
        <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-3">
          <div className="space-y-1">
            <CardTitle className="text-sm flex items-center gap-2">
              <Eye className="w-4 h-4 text-teal-600 dark:text-teal-400" />
              <span>{title}</span>
              {targetFilename && (
                <Badge variant="neutral" className="font-mono text-[11px]">
                  {targetFilename}
                </Badge>
              )}
            </CardTitle>
            <div className="flex flex-wrap items-center gap-2 text-xs text-slate-500 dark:text-slate-400">
              {(previewData?.subtitle || previewData?.facility || previewData?.period) && (
                <span>
                  {previewData.subtitle ||
                    [previewData.facility, previewData.period ? `Period: ${previewData.period}` : '']
                      .filter(Boolean)
                      .join(' · ')}
                </span>
              )}
              {typeof previewData?.total_rows === 'number' && !isReportPreview && (
                <span className="font-semibold text-teal-700 dark:text-teal-400">
                  · {previewData.total_rows.toLocaleString()} row(s)
                </span>
              )}
              {savedLabel && (
                <span className="inline-flex items-center gap-1 text-emerald-700 dark:text-emerald-400 font-medium">
                  <CheckCircle2 className="w-3.5 h-3.5" />
                  {savedLabel}
                </span>
              )}
            </div>
          </div>

          {targetFilename && (
            <div className="flex flex-wrap items-center gap-2 shrink-0">
              {typeof window !== 'undefined' && 'showSaveFilePicker' in window && (
                <Button
                  variant="secondary"
                  size="sm"
                  onClick={handleSaveAsPicker}
                  disabled={saving}
                  icon={<FolderCheck className="w-3.5 h-3.5" />}
                >
                  Save As...
                </Button>
              )}
              <Button
                variant="primary"
                size="sm"
                onClick={handleQuickDownload}
                loading={saving}
                icon={<Download className="w-3.5 h-3.5" />}
              >
                {localFolder?.name
                  ? `Export to ${localFolder.name}`
                  : 'Export / Save Excel (.xlsx)'}
              </Button>
            </div>
          )}
        </div>
      </CardHeader>

      <CardContent className="space-y-4 pt-4">
        {/* Sheet Tabs + Search Toolbar */}
        <div className="flex flex-col md:flex-row md:items-center justify-between gap-3">
          {(sheets.length > 0 || isReportPreview) && (
            <div className="flex flex-wrap items-center gap-1.5">
              {mode === 'report' && (
                <button
                  type="button"
                  onClick={() => {
                    setSelectedSheet('__report__');
                    setPage(1);
                  }}
                  className={`px-3 py-1.5 rounded-lg text-xs font-semibold transition-colors border ${
                    !activeSheet || activeSheet === '__report__'
                      ? 'bg-teal-600 text-white border-teal-600'
                      : 'bg-slate-50 dark:bg-slate-800/60 text-slate-700 dark:text-slate-300 border-slate-200 dark:border-slate-700 hover:bg-slate-100 dark:hover:bg-slate-800'
                  }`}
                >
                  MoH Report Summary
                </button>
              )}
              {sheets.map((s) => (
                <button
                  key={s}
                  type="button"
                  onClick={() => {
                    setSelectedSheet(s);
                    setPage(1);
                  }}
                  className={`px-3 py-1.5 rounded-lg text-xs font-semibold transition-colors border flex items-center gap-1.5 ${
                    activeSheet === s
                      ? 'bg-teal-600 text-white border-teal-600'
                      : 'bg-slate-50 dark:bg-slate-800/60 text-slate-700 dark:text-slate-300 border-slate-200 dark:border-slate-700 hover:bg-slate-100 dark:hover:bg-slate-800'
                  }`}
                >
                  <FileSpreadsheet className="w-3.5 h-3.5 opacity-80" />
                  {s}
                </button>
              ))}
            </div>
          )}

          <div className="flex flex-wrap items-center gap-2 ml-auto">
            {isReportPreview && (
              <div className="inline-flex rounded-lg p-0.5 bg-slate-100 dark:bg-slate-800 border border-slate-200 dark:border-slate-700 text-[11px] font-semibold">
                {[
                  { id: 'all', label: 'All Rows' },
                  { id: 'computed', label: 'Computed' },
                  { id: 'unavailable', label: 'Not Available' },
                ].map((opt) => (
                  <button
                    key={opt.id}
                    type="button"
                    onClick={() => setStatusFilter(opt.id)}
                    className={`px-2.5 py-1 rounded-md transition-colors ${
                      statusFilter === opt.id
                        ? 'bg-white dark:bg-slate-900 text-teal-700 dark:text-teal-300 shadow-xs'
                        : 'text-slate-600 dark:text-slate-400'
                    }`}
                  >
                    {opt.label}
                  </button>
                ))}
              </div>
            )}
            <div className="w-56">
              <TextInput
                placeholder={isReportPreview ? 'Search indicator or code...' : 'Search register rows...'}
                value={searchInput}
                onChange={(e) => setSearchInput(e.target.value)}
                leadingIcon={<Search className="w-3.5 h-3.5" />}
                className="text-xs"
              />
            </div>
          </div>
        </div>

        {/* Loading / Error Banner */}
        {loading && !previewData && (
          <div className="py-10 flex items-center justify-center gap-2 text-xs text-slate-500">
            <Loader2 className="w-4 h-4 animate-spin text-teal-600" />
            <span>Loading full preview before export...</span>
          </div>
        )}

        {errorMsg && (
          <div className="p-3 rounded-lg bg-amber-50 dark:bg-amber-950/30 border border-amber-200 dark:border-amber-800 text-xs text-amber-800 dark:text-amber-300 flex items-center gap-2">
            <AlertCircle className="w-4 h-4 shrink-0" />
            <span>{errorMsg}</span>
          </div>
        )}

        {/* Structured MoH Report Table (01.2 RMH / 04.2 NCH) */}
        {isReportPreview && (
          <div className="max-h-[34rem] overflow-y-auto border border-slate-200 dark:border-slate-800 rounded-lg">
            <table className="w-full text-left text-xs border-collapse">
              <thead className="bg-slate-50 dark:bg-slate-900 text-slate-600 dark:text-slate-400 sticky top-0 z-10 border-b border-slate-200 dark:border-slate-800">
                <tr>
                  <th className="py-2.5 px-3 font-semibold w-40">Code / S.No</th>
                  <th className="py-2.5 px-3 font-semibold">Activity / Indicator</th>
                  <th className="py-2.5 px-3 font-semibold text-right w-36">Value</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800/60">
                {reportRows.map((row, idx) => {
                  const isHeader = row.status === 'HEADER';
                  if (isHeader) {
                    return (
                      <tr
                        key={`${row.sno || 'hdr'}-${idx}`}
                        className="bg-slate-100/90 dark:bg-slate-800/70 font-semibold text-slate-800 dark:text-slate-200"
                      >
                        <td className="py-2 px-3 font-mono text-[11px]">{row.sno || ''}</td>
                        <td className="py-2 px-3" colSpan={2}>
                          {row.activity || ''}
                        </td>
                      </tr>
                    );
                  }
                  const val = row.value;
                  return (
                    <tr
                      key={`${row.sno || 'row'}-${idx}`}
                      className="hover:bg-slate-50/80 dark:hover:bg-slate-900/40 transition-colors"
                    >
                      <td className="py-2 px-3 font-mono text-[11px] text-slate-600 dark:text-slate-400">
                        {row.sno || '—'}
                      </td>
                      <td className="py-2 px-3 text-slate-800 dark:text-slate-200">
                        {row.activity || ''}
                      </td>
                      <td className="py-2 px-3 text-right font-mono">
                        {val === null || val === undefined ? (
                          <span className="text-slate-400 italic">—</span>
                        ) : val === 'Not available' ? (
                          <span className="inline-flex items-center px-2 py-0.5 rounded text-[11px] font-sans bg-slate-100 text-slate-500 dark:bg-slate-800 dark:text-slate-400 border border-slate-200 dark:border-slate-700 italic">
                            Not available
                          </span>
                        ) : (
                          <span className="text-teal-700 dark:text-teal-400 font-bold">{val}</span>
                        )}
                      </td>
                    </tr>
                  );
                })}
                {reportRows.length === 0 && (
                  <tr>
                    <td colSpan={3} className="py-6 text-center text-slate-400 italic">
                      No report rows match the current filter.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        )}

        {/* Register / Workbook Sheet Table */}
        {!isReportPreview && previewData?.kind === 'register_sheet' && (
          <>
            <div className="max-h-[34rem] overflow-auto border border-slate-200 dark:border-slate-800 rounded-lg">
              <table className="min-w-full text-left text-[11px] border-collapse">
                <thead className="bg-slate-100 dark:bg-slate-900 text-slate-700 dark:text-slate-300 sticky top-0 z-10 border-b border-slate-200 dark:border-slate-700">
                  {previewData.columns?.some((c) => c.group) && (
                    <tr className="bg-slate-200/80 dark:bg-slate-800 text-[10px] uppercase tracking-wide text-slate-700 dark:text-slate-300">
                      {previewData.columns.map((c) => (
                        <th
                          key={`grp-${c.index}`}
                          className="py-1.5 px-2.5 border-r border-b border-slate-300/70 dark:border-slate-700 whitespace-nowrap font-bold"
                        >
                          {c.group || ''}
                        </th>
                      ))}
                    </tr>
                  )}
                  <tr>
                    {previewData.columns?.map((c) => (
                      <th
                        key={`hdr-${c.index}`}
                        className="py-2 px-2.5 border-r border-slate-200 dark:border-slate-800 whitespace-nowrap font-semibold"
                      >
                        <div>{c.label}</div>
                        {c.number && (
                          <div className="text-[10px] text-slate-400 font-mono font-normal">
                            {c.number}
                          </div>
                        )}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-slate-800/60">
                  {(previewData.rows || []).map((row, rIdx) => (
                    <tr
                      key={`r-${rIdx}`}
                      className="hover:bg-teal-50/40 dark:hover:bg-slate-800/40 transition-colors"
                    >
                      {row.map((cell, cIdx) => {
                        const cellStr = cell === null || cell === undefined ? '' : String(cell);
                        const isTick = cellStr === '√' || cellStr === '✓';
                        return (
                          <td
                            key={`c-${rIdx}-${cIdx}`}
                            className={`py-1.5 px-2.5 border-r border-slate-100 dark:border-slate-800/60 whitespace-nowrap ${
                              isTick
                                ? 'text-center font-bold text-rose-600 dark:text-rose-400'
                                : cIdx <= 1
                                ? 'font-mono font-medium text-slate-800 dark:text-slate-200'
                                : 'text-slate-700 dark:text-slate-300'
                            }`}
                          >
                            {cellStr}
                          </td>
                        );
                      })}
                    </tr>
                  ))}
                  {(!previewData.rows || previewData.rows.length === 0) && (
                    <tr>
                      <td
                        colSpan={Math.max(previewData.columns?.length || 1, 1)}
                        className="py-8 text-center text-slate-400 italic"
                      >
                        No register records in this worksheet match the current filter.
                      </td>
                    </tr>
                  )}
                </tbody>
                {previewData.tally_row && (
                  <tfoot>
                    <tr className="bg-amber-50 dark:bg-amber-950/40 border-t-2 border-amber-300 dark:border-amber-700 font-bold text-amber-900 dark:text-amber-200">
                      {previewData.tally_row.map((cell, idx) => (
                        <td
                          key={`t-${idx}`}
                          className="py-2 px-2.5 border-r border-amber-200/70 dark:border-amber-800/60 whitespace-nowrap"
                        >
                          {cell === null || cell === undefined ? '' : String(cell)}
                        </td>
                      ))}
                    </tr>
                  </tfoot>
                )}
              </table>
            </div>

            {/* Pagination Footer */}
            <div className="flex flex-wrap items-center justify-between gap-3 text-xs text-slate-500 dark:text-slate-400">
              <div>
                Showing page <span className="font-semibold text-slate-700 dark:text-slate-200">{previewData.page}</span> of{' '}
                <span className="font-semibold text-slate-700 dark:text-slate-200">{previewData.total_pages}</span> ({previewData.total_rows} total rows)
              </div>
              <div className="flex items-center gap-2">
                <select
                  aria-label="Rows per page"
                  value={pageSize}
                  onChange={(e) => {
                    setPageSize(Number(e.target.value));
                    setPage(1);
                  }}
                  className="px-2 py-1 rounded border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-xs"
                >
                  {[25, 50, 100].map((n) => (
                    <option key={n} value={n}>
                      {n} / page
                    </option>
                  ))}
                </select>
                <Button
                  variant="secondary"
                  size="sm"
                  disabled={previewData.page <= 1 || loading}
                  onClick={() => setPage((p) => Math.max(1, p - 1))}
                  icon={<ChevronLeft className="w-3.5 h-3.5" />}
                >
                  Prev
                </Button>
                <Button
                  variant="secondary"
                  size="sm"
                  disabled={previewData.page >= previewData.total_pages || loading}
                  onClick={() => setPage((p) => p + 1)}
                  icon={<ChevronRight className="w-3.5 h-3.5" />}
                >
                  Next
                </Button>
              </div>
            </div>
          </>
        )}

        {/* Fallback Report Indicators if JSON/Excel Preview Unavailable */}
        {!previewData && !loading && mode === 'report' && fallbackIndicatorEntries.length > 0 && (
          <div className="max-h-96 overflow-y-auto border border-slate-200 dark:border-slate-800 rounded-lg">
            <table className="w-full text-left text-xs border-collapse">
              <thead className="bg-slate-50 dark:bg-slate-900 text-slate-500 sticky top-0 border-b border-slate-200 dark:border-slate-800">
                <tr>
                  <th className="py-2.5 px-4 font-semibold">Indicator Code</th>
                  <th className="py-2.5 px-4 font-semibold text-right">Computed Value</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800/60 font-mono">
                {fallbackIndicatorEntries
                  .filter(
                    ([code, val]) =>
                      !appliedSearch ||
                      code.toLowerCase().includes(appliedSearch.toLowerCase()) ||
                      String(val).toLowerCase().includes(appliedSearch.toLowerCase())
                  )
                  .map(([code, val]) => (
                    <tr key={code}>
                      <td className="py-2 px-4 text-slate-800 dark:text-slate-200">{code}</td>
                      <td className="py-2 px-4 text-right font-bold text-teal-700 dark:text-teal-400">
                        {val === null || val === undefined ? '—' : String(val)}
                      </td>
                    </tr>
                  ))}
              </tbody>
            </table>
          </div>
        )}
      </CardContent>
    </Card>
  );
};

export default HmisPreviewExportCard;
