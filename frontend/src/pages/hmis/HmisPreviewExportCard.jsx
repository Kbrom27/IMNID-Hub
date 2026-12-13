import React, { useState, useEffect, useCallback, useMemo, useRef } from 'react';
import {
  Download,
  FolderOpen,
  Search,
  FileSpreadsheet,
  ChevronLeft,
  ChevronRight,
  Eye,
  CheckCircle2,
  Loader2,
  AlertCircle,
  ExternalLink,
  Maximize2,
  X,
  Table2,
  ListFilter,
} from 'lucide-react';
import Card, { CardHeader, CardTitle, CardContent } from '../../ui/Card';
import Button from '../../ui/Button';
import TextInput from '../../ui/TextInput';
import Badge from '../../ui/Badge';
import { useAuth } from '../../context/AuthContext';
import { useToast } from '../../ui/ToastProvider';
import {
  useStoredDirectoryHandle,
  setStoredDirectoryHandle,
  clearStoredDirectoryHandle,
  pickDirectoryHandle,
  pickSaveFileHandle,
  writeBlobToFileHandle,
  saveBlobToDirectory,
  triggerBrowserDownload,
} from '../../utils/localFileSystem';

const stripDir = (p) => {
  if (!p) return '';
  return String(p).split(/[/\\]/).pop() || String(p);
};

const sanitizeExcelFilename = (rawName, fallback = 'hmis_export.xlsx') => {
  const withoutControls = Array.from(String(rawName || ''))
    .filter((ch) => ch.charCodeAt(0) >= 32)
    .join('');
  const cleaned = withoutControls
    .trim()
    .replace(/[<>:"/\\|?*]/g, '_')
    .replace(/^\.+/, '');
  if (!cleaned) return fallback;
  return cleaned.toLowerCase().endsWith('.xlsx') ? cleaned : `${cleaned}.xlsx`;
};

const cssStyleForExcelCell = (style = {}) => {
  const va =
    style.valign === 'center' ? 'middle' : style.valign || 'middle';
  return {
    backgroundColor: style.bg || '#FFFFFF',
    color: style.fg || '#111827',
    fontWeight: style.bold ? 700 : 400,
    fontStyle: style.italic ? 'italic' : 'normal',
    fontSize: style.size ? `${style.size}pt` : '9.5pt',
    textAlign: style.align || 'left',
    verticalAlign: va,
    whiteSpace: style.wrap ? 'pre-wrap' : 'nowrap',
    wordBreak: style.wrap ? 'break-word' : 'normal',
    borderTop: style.bt || '1px solid #CBD5E1',
    borderBottom: style.bb || '1px solid #CBD5E1',
    borderLeft: style.bl || '1px solid #CBD5E1',
    borderRight: style.br || '1px solid #CBD5E1',
    padding: '4px 6px',
    lineHeight: 1.25,
    WebkitPrintColorAdjust: 'exact',
    printColorAdjust: 'exact',
  };
};

/**
 * Renders an authentic Excel-styled sheet directly from openpyxl extracted metadata
 * (fills, font colors/sizes/bold/italic, column widths, merged spans, and borders).
 */
const StyledExcelGrid = ({ styledSheet, zoom = 1, maxHeightClass = 'flex-1 min-h-0' }) => {
  if (!styledSheet) return null;
  const styles = styledSheet.styles || [];
  const colWidths = styledSheet.col_widths || [];
  const headerRows = styledSheet.header_rows || [];
  const rows = styledSheet.rows || [];
  const tallyRow = styledSheet.tally_row || null;

  const renderExcelRows = (rowList, sectionKey) =>
    rowList.map((r, rIdx) => (
      <tr
        key={`${sectionKey}-${r.row ?? rIdx}`}
        style={r.height ? { height: `${r.height}px` } : undefined}
      >
        {(r.cells || []).map((cell, cIdx) => {
          const st = styles[cell.styleIndex] || {};
          const v =
            cell.value === null || cell.value === undefined
              ? ''
              : String(cell.value);
          return (
            <td
              key={`${sectionKey}-${r.row ?? rIdx}-${cell.col ?? cIdx}`}
              colSpan={cell.colSpan > 1 ? cell.colSpan : undefined}
              rowSpan={cell.rowSpan > 1 ? cell.rowSpan : undefined}
              style={cssStyleForExcelCell(st)}
            >
              {v}
            </td>
          );
        })}
      </tr>
    ));

  return (
    <div
      className={`${maxHeightClass} overflow-auto rounded-lg border border-slate-300 dark:border-slate-700 bg-white shadow-inner`}
      data-testid="styled-excel-grid"
    >
      <div
        className="inline-block min-w-full bg-white"
        style={{ zoom: zoom !== 1 ? zoom : undefined }}
      >
        <table
          className="border-collapse table-fixed bg-white text-slate-900"
          style={{ width: 'max-content', minWidth: '100%', fontFamily: 'Calibri, "Segoe UI", Arial, sans-serif' }}
        >
          {colWidths.length > 0 && (
            <colgroup>
              {colWidths.map((w, idx) => (
                <col key={`cw-${idx}`} style={{ width: `${w}px` }} />
              ))}
            </colgroup>
          )}
          {headerRows.length > 0 && (
            <thead className="sticky top-0 z-10">
              {renderExcelRows(headerRows, 'hdr')}
            </thead>
          )}
          <tbody>
            {renderExcelRows(rows, 'body')}
            {rows.length === 0 && (
              <tr>
                <td
                  colSpan={Math.max(1, styledSheet.max_col || colWidths.length || 1)}
                  className="py-8 text-center text-xs text-slate-500 italic bg-white"
                >
                  No rows match the current filter criteria.
                </td>
              </tr>
            )}
          </tbody>
          {tallyRow && (
            <tfoot className="sticky bottom-0 z-10">
              {renderExcelRows([tallyRow], 'tally')}
            </tfoot>
          )}
        </table>
      </div>
    </div>
  );
};

/**
 * Shared Full-Browser Spreadsheet Viewer & Explicit Local Save/Export Panel for
 * Delivery Register, NICU Register, 01.2 RMH Report, and 04.2 NCH Report.
 *
 * Automatically opens in a full-viewport browser spreadsheet viewer with exact Excel
 * colors, merged headers, widths, and multi-sheet tabs when generation finishes, and
 * lets the user inspect everything or open in a dedicated browser tab before deciding
 * whether to save/download `.xlsx`.
 */
const HmisPreviewExportCard = ({
  jobState,
  outputArtifacts,
  computedIndicators,
  mode = 'register',
  title = 'Preview & Export',
  fallbackFilename = 'hmis_export.xlsx',
  pendingTabRef = null,
  autoOpenBrowserTab = false,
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
  const [reportViewMode, setReportViewMode] = useState('excel'); // excel | summary
  const [zoom, setZoom] = useState(1);
  const [viewerOpen, setViewerOpen] = useState(false);
  const [openingTab, setOpeningTab] = useState(false);
  const [saving, setSaving] = useState(false);
  const [savedLabel, setSavedLabel] = useState('');
  const [saveDialogOpen, setSaveDialogOpen] = useState(false);
  const [saveFilename, setSaveFilename] = useState('');
  const [selectedFolder, setSelectedFolder] = useState(null);

  const autoOpenedKeyRef = useRef('');
  const lastTabBlobUrlRef = useRef('');
  const openWorkbookInBrowserTabRef = useRef(null);
  const jobRunId = jobState?.job_id || jobState?.id || '';

  useEffect(() => {
    return () => {
      if (lastTabBlobUrlRef.current && typeof URL.revokeObjectURL === 'function') {
        URL.revokeObjectURL(lastTabBlobUrlRef.current);
        lastTabBlobUrlRef.current = '';
      }
    };
  }, []);

  // Sync saved directory handle from shared storage when available
  useEffect(() => {
    if (localFolder?.handle && !selectedFolder) {
      setSelectedFolder(localFolder);
    }
  }, [localFolder, selectedFolder]);

  const openWorkbookInBrowserTab = useCallback(
    async ({ sheetName = '', reuseTab = null, fallbackToModalOnBlock = false } = {}) => {
      if (!targetFilename) return false;
      setOpeningTab(true);
      try {
        const qs = new URLSearchParams();
        if (sheetName && sheetName !== '__report__') {
          qs.set('sheet', sheetName);
        }
        const viewUrl = `/api/hmis/view/${encodeURIComponent(targetFilename)}${
          qs.toString() ? `?${qs.toString()}` : ''
        }`;
        const res = await fetch(viewUrl, { headers: authHeader() });
        if (!res.ok) {
          const err = await res.json().catch(() => ({}));
          throw new Error(err.detail || `Could not open browser tab view (HTTP ${res.status})`);
        }
        const html = await res.text();
        const blob = new Blob([html], { type: 'text/html;charset=utf-8' });
        const blobUrl = URL.createObjectURL(blob);

        if (lastTabBlobUrlRef.current && typeof URL.revokeObjectURL === 'function') {
          URL.revokeObjectURL(lastTabBlobUrlRef.current);
        }
        lastTabBlobUrlRef.current = blobUrl;

        const targetWin = reuseTab && !reuseTab.closed ? reuseTab : null;
        if (targetWin) {
          if (pendingTabRef && pendingTabRef.current === targetWin) {
            pendingTabRef.current = null;
          }
          if (targetWin.location && typeof targetWin.location.replace === 'function') {
            targetWin.location.replace(blobUrl);
          } else {
            targetWin.location.href = blobUrl;
          }
          if (typeof targetWin.focus === 'function') {
            targetWin.focus();
          }
          return true;
        }

        const win = typeof window !== 'undefined' && typeof window.open === 'function'
          ? window.open(blobUrl, '_blank')
          : null;
        if (!win) {
          if (fallbackToModalOnBlock) {
            setViewerOpen(true);
            showToast(
              'Pop-up blocked — opened spreadsheet viewer here. Allow pop-ups or click "Open in Browser Tab".',
              'warning'
            );
          } else {
            showToast(
              'Pop-up blocked — allow pop-ups or inspect in the full-screen viewer here.',
              'warning'
            );
          }
          return false;
        }
        return true;
      } catch (err) {
        if (reuseTab && !reuseTab.closed) {
          try {
            reuseTab.close();
          } catch {
            // ignore
          }
          if (pendingTabRef && pendingTabRef.current === reuseTab) {
            pendingTabRef.current = null;
          }
        }
        if (fallbackToModalOnBlock) {
          setViewerOpen(true);
        }
        showToast(err.message || 'Could not open workbook in a new tab', 'error');
        return false;
      } finally {
        setOpeningTab(false);
      }
    },
    [targetFilename, authHeader, pendingTabRef, showToast]
  );

  openWorkbookInBrowserTabRef.current = openWorkbookInBrowserTab;

  // Reset state & automatically open generated workbook once per newly completed run
  useEffect(() => {
    setSelectedSheet('');
    setPage(1);
    setSearchInput('');
    setAppliedSearch('');
    setStatusFilter('all');
    setReportViewMode('excel');
    setSavedLabel('');
    setErrorMsg('');
    setSaveDialogOpen(false);
    if (!isCompleted || !targetFilename) {
      setPreviewData(null);
      setViewerOpen(false);
      autoOpenedKeyRef.current = '';
      return;
    }
    const openKey = `${jobRunId}:${targetFilename}`;
    if (autoOpenedKeyRef.current !== openKey) {
      autoOpenedKeyRef.current = openKey;
      setSaveFilename(sanitizeExcelFilename(targetFilename, fallbackFilename));
      if (autoOpenBrowserTab) {
        const preOpened = pendingTabRef?.current || null;
        openWorkbookInBrowserTabRef.current?.({
          reuseTab: preOpened,
          fallbackToModalOnBlock: true,
        });
      } else {
        setViewerOpen(true);
      }
    }
  }, [
    targetFilename,
    isCompleted,
    jobRunId,
    fallbackFilename,
    autoOpenBrowserTab,
    pendingTabRef,
  ]);

  // Allow Escape key to dismiss Save dialog first, then full-screen modal back to inline preview
  useEffect(() => {
    if (!viewerOpen && !saveDialogOpen) return undefined;
    const onKey = (e) => {
      if (e.key !== 'Escape') return;
      if (saveDialogOpen) {
        setSaveDialogOpen(false);
      } else if (viewerOpen) {
        setViewerOpen(false);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [viewerOpen, saveDialogOpen]);

  // Debounce search query slightly for smooth filtering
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

  const fetchExportBlob = useCallback(async () => {
    const fname = targetFilename || fallbackFilename;
    const downloadParam = jobState?.artifacts?.output_file || jobState?.artifacts?.preview_file || fname;
    const res = await fetch(`/api/hmis/download/${encodeURIComponent(downloadParam)}`, {
      headers: authHeader(),
    });
    if (!res.ok) {
      if (downloadParam !== fname) {
        const retry = await fetch(`/api/hmis/download/${encodeURIComponent(fname)}`, {
          headers: authHeader(),
        });
        if (retry.ok) return { blob: await retry.blob(), name: fname };
      }
      throw new Error(`Download failed (HTTP ${res.status})`);
    }
    return { blob: await res.blob(), name: fname };
  }, [targetFilename, fallbackFilename, jobState, authHeader]);

  const canUseSaveFilePicker =
    typeof window !== 'undefined' && typeof window.showSaveFilePicker === 'function';
  const canUseDirectoryPicker =
    typeof window !== 'undefined' && typeof window.showDirectoryPicker === 'function';

  const openSaveDialog = useCallback(() => {
    const defaultName = sanitizeExcelFilename(targetFilename || fallbackFilename, 'hmis_export.xlsx');
    setSaveFilename((prev) => (prev && prev.trim() ? prev : defaultName));
    setSaveDialogOpen(true);
  }, [targetFilename, fallbackFilename]);

  const handleChooseFolder = async () => {
    try {
      const handle = await pickDirectoryHandle();
      if (!handle) return;
      const folderObj = { handle, name: handle.name || 'Selected Folder' };
      setSelectedFolder(folderObj);
      setStoredDirectoryHandle(handle, folderObj.name);
      showToast(`Selected folder "${folderObj.name}"`, 'success');
    } catch (err) {
      if (err?.name === 'AbortError') return;
      showToast(err.message || 'Could not select local folder', 'error');
    }
  };

  const handleClearFolder = () => {
    setSelectedFolder(null);
    clearStoredDirectoryHandle();
  };

  const handleSaveWithOsPicker = async (requestedName) => {
    const finalName = sanitizeExcelFilename(
      requestedName ?? saveFilename,
      targetFilename || fallbackFilename
    );
    setSaving(true);
    try {
      // Acquire OS Save As file handle FIRST while user gesture is still active
      let fileHandle = null;
      if (canUseSaveFilePicker) {
        try {
          fileHandle = await pickSaveFileHandle(finalName);
        } catch (err) {
          if (err?.name === 'AbortError') return;
          throw err;
        }
      }
      const { blob } = await fetchExportBlob();
      if (fileHandle) {
        await writeBlobToFileHandle(fileHandle, blob);
        const savedName = fileHandle.name || finalName;
        setSavedLabel(`Saved "${savedName}" to your computer`);
        showToast(`Saved "${savedName}" cleanly`, 'success');
        setSaveDialogOpen(false);
        return;
      }
      triggerBrowserDownload(blob, finalName);
      setSavedLabel(`Downloaded "${finalName}"`);
      showToast(`Downloaded "${finalName}"`, 'success');
      setSaveDialogOpen(false);
    } catch (err) {
      showToast(err.message || 'Export failed', 'error');
    } finally {
      setSaving(false);
    }
  };

  const handleConfirmSave = async (e) => {
    if (e?.preventDefault) e.preventDefault();
    const finalName = sanitizeExcelFilename(saveFilename, targetFilename || fallbackFilename);
    setSaveFilename(finalName);

    // 1. If the user explicitly selected a destination folder, save directly into it
    if (selectedFolder?.handle) {
      setSaving(true);
      try {
        const { blob } = await fetchExportBlob();
        await saveBlobToDirectory(selectedFolder.handle, finalName, blob);
        setSavedLabel(`Saved "${finalName}" to ${selectedFolder.name}`);
        showToast(`Saved "${finalName}" to folder "${selectedFolder.name}"`, 'success');
        setSaveDialogOpen(false);
        return;
      } catch (err) {
        showToast(err.message || 'Could not write to selected folder', 'error');
      } finally {
        setSaving(false);
      }
      return;
    }

    // 2. Otherwise use OS Save As dialog (lets user choose directory + confirm filename) or browser download
    await handleSaveWithOsPicker(finalName);
  };

  const handleDirectDownloadByName = useCallback(async (customName) => {
    const finalName = sanitizeExcelFilename(customName || targetFilename || fallbackFilename);
    setSaving(true);
    try {
      const { blob } = await fetchExportBlob();
      if (selectedFolder?.handle) {
        try {
          await saveBlobToDirectory(selectedFolder.handle, finalName, blob);
          setSavedLabel(`Saved "${finalName}" to ${selectedFolder.name}`);
          showToast(`Saved "${finalName}" to folder "${selectedFolder.name}"`, 'success');
          return;
        } catch {
          // Fall back to standard browser download
        }
      }
      triggerBrowserDownload(blob, finalName);
      setSavedLabel(`Downloaded "${finalName}"`);
      showToast(`Downloaded "${finalName}"`, 'success');
    } catch (err) {
      showToast(err.message || 'Download failed', 'error');
    } finally {
      setSaving(false);
    }
  }, [fetchExportBlob, selectedFolder, targetFilename, fallbackFilename, showToast]);

  // Listen for download triggers originating from standalone HTML tab opened via window.open
  useEffect(() => {
    if (!targetFilename) return undefined;
    const onMessage = (ev) => {
      if (
        ev?.data?.type === 'imnid-hmis-download' &&
        ev?.data?.filename === targetFilename
      ) {
        if (ev.data.customFilename) {
          handleDirectDownloadByName(ev.data.customFilename);
        } else {
          openSaveDialog();
        }
      }
    };
    window.addEventListener('message', onMessage);
    return () => window.removeEventListener('message', onMessage);
  }, [targetFilename, handleDirectDownloadByName, openSaveDialog]);

  const handleOpenInBrowserTab = async () => {
    await openWorkbookInBrowserTab({ sheetName: activeSheet });
  };

  if (!isCompleted || (!targetFilename && !computedIndicators)) {
    return null;
  }

  const isReportPreview = previewData?.kind === 'aggregate_report';
  const sheets = previewData?.sheets || [];
  const activeSheet = previewData?.selected_sheet || selectedSheet;
  const hasStyledSheet = Boolean(previewData?.styled_sheet);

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

  const shouldShowStyledReport = isReportPreview && hasStyledSheet && reportViewMode === 'excel';

  const renderSpreadsheetBody = (isFullModal) => (
    <div className={isFullModal ? 'flex-1 min-h-0 flex flex-col gap-3' : 'space-y-4'}>
      {/* Sheet Tabs + Filter/Zoom Toolbar */}
      <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-2.5 shrink-0">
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
                MoH Report View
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

        <div className="flex flex-wrap items-center gap-2 lg:ml-auto">
          {isReportPreview && hasStyledSheet && (
            <div className="inline-flex rounded-lg p-0.5 bg-slate-100 dark:bg-slate-800 border border-slate-200 dark:border-slate-700 text-[11px] font-semibold">
              <button
                type="button"
                onClick={() => setReportViewMode('excel')}
                className={`px-2.5 py-1 rounded-md transition-colors flex items-center gap-1 ${
                  reportViewMode === 'excel'
                    ? 'bg-white dark:bg-slate-900 text-teal-700 dark:text-teal-300 shadow-xs'
                    : 'text-slate-600 dark:text-slate-400'
                }`}
              >
                <Table2 className="w-3 h-3" />
                Excel Sheet
              </button>
              <button
                type="button"
                onClick={() => setReportViewMode('summary')}
                className={`px-2.5 py-1 rounded-md transition-colors flex items-center gap-1 ${
                  reportViewMode === 'summary'
                    ? 'bg-white dark:bg-slate-900 text-teal-700 dark:text-teal-300 shadow-xs'
                    : 'text-slate-600 dark:text-slate-400'
                }`}
              >
                <ListFilter className="w-3 h-3" />
                Indicator Filter
              </button>
            </div>
          )}

          {isReportPreview && (!hasStyledSheet || reportViewMode === 'summary') && (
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

          {hasStyledSheet && (
            <select
              aria-label="Spreadsheet zoom"
              value={zoom}
              onChange={(e) => setZoom(Number(e.target.value))}
              className="px-2 py-1.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-xs font-medium text-slate-700 dark:text-slate-200"
            >
              <option value={0.75}>Zoom 75%</option>
              <option value={0.85}>Zoom 85%</option>
              <option value={1}>Zoom 100%</option>
              <option value={1.15}>Zoom 115%</option>
            </select>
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
        <div className="py-12 flex items-center justify-center gap-2 text-xs text-slate-500">
          <Loader2 className="w-4 h-4 animate-spin text-teal-600" />
          <span>Rendering full Excel workbook in browser...</span>
        </div>
      )}

      {errorMsg && (
        <div className="p-3 rounded-lg bg-amber-50 dark:bg-amber-950/30 border border-amber-200 dark:border-amber-800 text-xs text-amber-800 dark:text-amber-300 flex items-center gap-2 shrink-0">
          <AlertCircle className="w-4 h-4 shrink-0" />
          <span>{errorMsg}</span>
        </div>
      )}

      {/* Official MoH Styled Excel Report View */}
      {shouldShowStyledReport && (
        <StyledExcelGrid
          styledSheet={previewData.styled_sheet}
          zoom={zoom}
          maxHeightClass={isFullModal ? 'flex-1 min-h-0' : 'max-h-[38rem]'}
        />
      )}

      {/* Structured MoH Report Table (Fallback / Filterable View for 01.2 RMH / 04.2 NCH) */}
      {isReportPreview && !shouldShowStyledReport && (
        <div className={`${isFullModal ? 'flex-1 min-h-0' : 'max-h-[34rem]'} overflow-y-auto border border-slate-200 dark:border-slate-800 rounded-lg bg-white dark:bg-slate-950`}>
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

      {/* Register / Workbook Sheet View (Exact Excel Styling when styled_sheet present) */}
      {!isReportPreview && previewData?.kind === 'register_sheet' && (
        <>
          {hasStyledSheet ? (
            <StyledExcelGrid
              styledSheet={previewData.styled_sheet}
              zoom={zoom}
              maxHeightClass={isFullModal ? 'flex-1 min-h-0' : 'max-h-[38rem]'}
            />
          ) : (
            <div className={`${isFullModal ? 'flex-1 min-h-0' : 'max-h-[34rem]'} overflow-auto border border-slate-200 dark:border-slate-800 rounded-lg`}>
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
                  {(previewData.rows || []).map((rowVals, rIdx) => (
                    <tr
                      key={`r-${rIdx}`}
                      className="hover:bg-teal-50/40 dark:hover:bg-slate-900/50 transition-colors"
                    >
                      {rowVals.map((val, cIdx) => (
                        <td
                          key={`c-${rIdx}-${cIdx}`}
                          className="py-1.5 px-2.5 border-r border-slate-100 dark:border-slate-800/60 whitespace-nowrap text-slate-700 dark:text-slate-300 max-w-[16rem] truncate"
                          title={val === null || val === undefined ? '' : String(val)}
                        >
                          {val === null || val === undefined || val === '' ? (
                            <span className="text-slate-300 dark:text-slate-700">—</span>
                          ) : (
                            String(val)
                          )}
                        </td>
                      ))}
                    </tr>
                  ))}
                  {(!previewData.rows || previewData.rows.length === 0) && (
                    <tr>
                      <td
                        colSpan={Math.max(1, previewData.columns?.length || 1)}
                        className="py-8 text-center text-slate-400 italic"
                      >
                        No rows match this sheet or search filter.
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
          )}

          {/* Pagination Footer */}
          <div className="flex flex-wrap items-center justify-between gap-3 text-xs text-slate-500 dark:text-slate-400 shrink-0">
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
    </div>
  );

  const renderActionButtons = (includeClose = false) => (
    <div className="flex flex-wrap items-center gap-2 shrink-0">
      {targetFilename && (
        <>
          <Button
            variant="secondary"
            size="sm"
            onClick={handleOpenInBrowserTab}
            loading={openingTab}
            icon={<ExternalLink className="w-3.5 h-3.5" />}
          >
            Open in Browser Tab
          </Button>
          <Button
            variant="primary"
            size="sm"
            onClick={openSaveDialog}
            loading={saving}
            icon={<Download className="w-3.5 h-3.5" />}
          >
            Download / Save Excel (.xlsx)
          </Button>
        </>
      )}
      {includeClose ? (
        <Button
          variant="ghost"
          size="sm"
          onClick={() => setViewerOpen(false)}
          aria-label="Close spreadsheet viewer"
          icon={<X className="w-4 h-4" />}
        >
          Close
        </Button>
      ) : (
        <Button
          variant="secondary"
          size="sm"
          onClick={() => setViewerOpen(true)}
          icon={<Maximize2 className="w-3.5 h-3.5" />}
        >
          Full Screen Viewer
        </Button>
      )}
    </div>
  );

  return (
    <>
      <Card className="border-teal-200/80 dark:border-teal-800/60 shadow-sm">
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

            {viewerOpen ? (
              <div className="flex flex-wrap items-center gap-2 shrink-0">
                <Badge variant="info" className="text-[11px]">
                  Open in Spreadsheet Viewer
                </Badge>
                <Button
                  variant="secondary"
                  size="sm"
                  onClick={handleOpenInBrowserTab}
                  loading={openingTab}
                  icon={<ExternalLink className="w-3.5 h-3.5" />}
                >
                  Open in Browser Tab
                </Button>
                <Button
                  variant="primary"
                  size="sm"
                  onClick={() => setViewerOpen(true)}
                  icon={<Maximize2 className="w-3.5 h-3.5" />}
                >
                  Show Viewer
                </Button>
              </div>
            ) : (
              renderActionButtons(false)
            )}
          </div>
        </CardHeader>

        {!viewerOpen && (
          <CardContent className="pt-4">{renderSpreadsheetBody(false)}</CardContent>
        )}
      </Card>

      {viewerOpen && (
        <div
          className="fixed inset-0 z-50 bg-slate-950/75 backdrop-blur-xs flex items-center justify-center p-2 sm:p-4"
          role="dialog"
          aria-modal="true"
          aria-label={title}
        >
          <div className="w-full h-full max-w-[98vw] max-h-[95vh] rounded-xl bg-white dark:bg-slate-950 border border-slate-200 dark:border-slate-800 shadow-2xl flex flex-col overflow-hidden">
            <div className="px-4 py-3 border-b border-slate-200 dark:border-slate-800 bg-slate-50/90 dark:bg-slate-900/90 flex flex-col lg:flex-row lg:items-center justify-between gap-3 shrink-0">
              <div className="space-y-0.5 min-w-0">
                <div className="flex flex-wrap items-center gap-2">
                  <FileSpreadsheet className="w-4 h-4 text-teal-600 dark:text-teal-400 shrink-0" />
                  <h2 className="text-sm font-bold text-slate-900 dark:text-white truncate">
                    {previewData?.title || previewData?.report || title}
                  </h2>
                  {targetFilename && (
                    <Badge variant="neutral" className="font-mono text-[11px]">
                      {targetFilename}
                    </Badge>
                  )}
                </div>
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

              {renderActionButtons(true)}
            </div>

            <div className="flex-1 min-h-0 p-3 sm:p-4 flex flex-col overflow-hidden">
              {renderSpreadsheetBody(true)}
            </div>
          </div>
        </div>
      )}

      {saveDialogOpen && (
        <div
          className="fixed inset-0 z-[60] bg-slate-950/60 backdrop-blur-xs flex items-center justify-center p-4"
          role="dialog"
          aria-modal="true"
          aria-label="Save Workbook to Local Computer"
          onClick={(e) => {
            if (e.target === e.currentTarget && !saving) setSaveDialogOpen(false);
          }}
        >
          <form
            onSubmit={handleConfirmSave}
            className="w-full max-w-md rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700/80 shadow-2xl overflow-hidden"
          >
            <div className="px-5 py-4 border-b border-slate-100 dark:border-slate-800 flex items-center justify-between gap-3">
              <div className="flex items-center gap-2.5 min-w-0">
                <div className="w-8 h-8 rounded-lg bg-teal-50 dark:bg-teal-950/60 border border-teal-200 dark:border-teal-800/70 flex items-center justify-center text-teal-600 dark:text-teal-400 shrink-0">
                  <Download className="w-4 h-4" />
                </div>
                <div className="min-w-0">
                  <h3 className="text-sm font-bold text-slate-900 dark:text-white truncate">
                    Save Workbook to Computer
                  </h3>
                  <p className="text-[11px] text-slate-500 dark:text-slate-400 truncate">
                    Choose both the file name and destination folder.
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setSaveDialogOpen(false)}
                disabled={saving}
                aria-label="Close save dialog"
                className="p-1.5 rounded-lg text-slate-400 hover:text-slate-600 hover:bg-slate-100 dark:hover:bg-slate-800 transition-colors"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="p-5 space-y-4">
              <TextInput
                label="File Name"
                value={saveFilename}
                onChange={(e) => setSaveFilename(e.target.value)}
                placeholder={targetFilename || fallbackFilename}
                helperText="The .xlsx extension is added automatically if omitted."
                autoFocus
              />

              <div className="space-y-2">
                <span className="block text-xs font-semibold text-slate-700 dark:text-slate-300">
                  Destination Folder
                </span>

                {selectedFolder?.handle ? (
                  <div className="p-3 rounded-xl bg-teal-50/70 dark:bg-teal-950/30 border border-teal-200 dark:border-teal-800/70 flex items-center justify-between gap-2">
                    <div className="flex items-center gap-2 min-w-0 text-xs text-teal-900 dark:text-teal-200">
                      <FolderOpen className="w-4 h-4 text-teal-600 dark:text-teal-400 shrink-0" />
                      <span className="font-semibold truncate" title={selectedFolder.name}>
                        {selectedFolder.name}
                      </span>
                    </div>
                    <div className="flex items-center gap-1.5 shrink-0">
                      {canUseDirectoryPicker && (
                        <Button
                          type="button"
                          variant="secondary"
                          size="sm"
                          onClick={handleChooseFolder}
                          disabled={saving}
                        >
                          Change
                        </Button>
                      )}
                      <button
                        type="button"
                        onClick={handleClearFolder}
                        disabled={saving}
                        className="px-2 py-1 text-[11px] font-medium text-slate-500 hover:text-slate-700 dark:text-slate-400 dark:hover:text-slate-200"
                      >
                        Clear
                      </button>
                    </div>
                  </div>
                ) : canUseSaveFilePicker || canUseDirectoryPicker ? (
                  <div className="p-3 rounded-xl bg-slate-50 dark:bg-slate-800/50 border border-slate-200 dark:border-slate-700/70 flex items-center justify-between gap-3">
                    <div className="text-xs text-slate-600 dark:text-slate-300">
                      {canUseSaveFilePicker
                        ? 'Choose any folder in the Save dialog, or pick a local folder now.'
                        : 'Pick a destination folder on your computer.'}
                    </div>
                    {canUseDirectoryPicker && (
                      <Button
                        type="button"
                        variant="secondary"
                        size="sm"
                        onClick={handleChooseFolder}
                        disabled={saving}
                        icon={<FolderOpen className="w-3.5 h-3.5" />}
                      >
                        Browse Folder
                      </Button>
                    )}
                  </div>
                ) : (
                  <div className="p-3 rounded-xl bg-slate-50 dark:bg-slate-800/50 border border-slate-200 dark:border-slate-700/70 text-xs text-slate-600 dark:text-slate-400 leading-relaxed">
                    Your browser will save with the custom file name above to your Downloads folder (or prompt for a folder if &ldquo;Ask where to save each file&rdquo; is enabled in browser settings).
                  </div>
                )}
              </div>
            </div>

            <div className="px-5 py-3.5 bg-slate-50/80 dark:bg-slate-900/80 border-t border-slate-100 dark:border-slate-800 flex flex-wrap items-center justify-end gap-2">
              <Button
                type="button"
                variant="secondary"
                size="sm"
                onClick={() => setSaveDialogOpen(false)}
                disabled={saving}
              >
                Cancel
              </Button>
              {selectedFolder?.handle && canUseSaveFilePicker && (
                <Button
                  type="button"
                  variant="secondary"
                  size="sm"
                  onClick={() => handleSaveWithOsPicker(saveFilename)}
                  disabled={saving}
                  icon={<FolderOpen className="w-3.5 h-3.5" />}
                >
                  Choose Other Folder...
                </Button>
              )}
              <Button
                type="submit"
                variant="primary"
                size="sm"
                loading={saving}
                icon={<Download className="w-3.5 h-3.5" />}
              >
                {selectedFolder?.handle
                  ? `Save to ${selectedFolder.name}`
                  : canUseSaveFilePicker
                    ? 'Choose Folder & Save (.xlsx)'
                    : 'Download Excel (.xlsx)'}
              </Button>
            </div>
          </form>
        </div>
      )}
    </>
  );
};

export default HmisPreviewExportCard;
