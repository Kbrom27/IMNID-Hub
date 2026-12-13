import { useState, useRef, useEffect, useCallback } from 'react';
import { useAuth } from '../../context/AuthContext';
import { useToast } from '../../ui/ToastProvider';

export function gregorianToEthiopian(date = new Date()) {
  const gy = date.getFullYear();
  const gm = date.getMonth() + 1;
  const gd = date.getDate();

  const ethiopianToGregorianDays = (ey, em, ed) => {
    const epoch = new Date(0);
    epoch.setUTCFullYear(8, 7, 27);
    epoch.setUTCHours(0, 0, 0, 0);
    // Ethiopian leap years occur when ey % 4 === 3 -> floor(ey / 4) adds leap day after year ey
    const days = 365 * (ey - 1) + Math.floor(ey / 4) + 30 * (em - 1) + (ed - 1);
    return epoch.getTime() + days * 86400000;
  };

  const targetUtc = Date.UTC(gy, gm - 1, gd);
  let ey = gy - 8;
  for (const candidate of [gy - 9, gy - 8, gy - 7]) {
    const ny = ethiopianToGregorianDays(candidate, 1, 1);
    if (ny <= targetUtc) {
      ey = candidate;
    }
  }

  const daysDiff = Math.round((targetUtc - ethiopianToGregorianDays(ey, 1, 1)) / 86400000);
  let em;
  let ed;
  if (daysDiff < 360) {
    em = Math.floor(daysDiff / 30) + 1;
    ed = (daysDiff % 30) + 1;
  } else {
    em = 13;
    ed = daysDiff - 360 + 1;
  }

  // Official MoH HMIS monthly reporting period runs from 21st of previous Ethiopian month
  // to 20th of the reporting Ethiopian month (Nehase 21 + Pagume roll into Meskerem of ey + 1).
  if (em === 13 || (em === 12 && ed >= 21)) {
    return { year: ey + 1, month: 1 };
  }
  if (ed >= 21) {
    return { year: ey, month: em + 1 };
  }
  return { year: ey, month: em };
}

const escapeTabHtml = (s) =>
  String(s || '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;');

const writeLoadingTabHtml = (win, docTitle) => {
  if (!win || win.closed || !win.document) return;
  try {
    const safeTitle = escapeTabHtml(docTitle || 'HMIS Workbook');
    win.document.open();
    win.document.write(`<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <title>Generating ${safeTitle} — IMNID Hub</title>
  <style>
    body { margin:0; min-height:100vh; display:flex; align-items:center; justify-content:center;
           background:#0f172a; color:#f8fafc; font-family:"Segoe UI",system-ui,-apple-system,sans-serif; }
    .box { text-align:center; max-width:440px; padding:32px; border-radius:16px;
           background:#1e293b; border:1px solid #334155; box-shadow:0 20px 50px rgba(0,0,0,0.4); }
    .spin { width:40px; height:40px; margin:0 auto 18px; border-radius:50%;
            border:3px solid #334155; border-top-color:#14b8a6; animation:sp 0.9s linear infinite; }
    @keyframes sp { to { transform:rotate(360deg); } }
    h1 { margin:0 0 8px; font-size:17px; font-weight:700; }
    p { margin:0; font-size:13px; color:#94a3b8; line-height:1.5; }
  </style>
</head>
<body>
  <div class="box">
    <div class="spin"></div>
    <h1>Generating ${safeTitle}...</h1>
    <p>Please wait — the styled Excel workbook and Save / Download controls will open automatically in this tab once ready.</p>
  </div>
</body>
</html>`);
    win.document.close();
  } catch {
    // Ignore on restricted environments / unit test stubs
  }
};

const writeTabStatusHtml = (win, heading, message) => {
  if (!win || win.closed || !win.document) return;
  try {
    win.document.open();
    win.document.write(`<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <title>${escapeTabHtml(heading)} — IMNID Hub</title>
  <style>
    body { margin:0; min-height:100vh; display:flex; align-items:center; justify-content:center;
           background:#0f172a; color:#f8fafc; font-family:"Segoe UI",system-ui,-apple-system,sans-serif; }
    .box { text-align:center; max-width:440px; padding:32px; border-radius:16px;
           background:#1e293b; border:1px solid #475569; }
    h1 { margin:0 0 10px; font-size:17px; color:#fca5a5; }
    p { margin:0 0 18px; font-size:13px; color:#cbd5e1; line-height:1.5; }
    button { padding:8px 16px; border-radius:8px; border:1px solid #475569; background:#334155;
             color:#f8fafc; font-weight:600; cursor:pointer; }
  </style>
</head>
<body>
  <div class="box">
    <h1>${escapeTabHtml(heading)}</h1>
    <p>${escapeTabHtml(message)}</p>
    <button type="button" onclick="window.close()">Close Tab</button>
  </div>
</body>
</html>`);
    win.document.close();
  } catch {
    // Ignore on restricted environments
  }
};

/**
 * useHmisJob Hook
 * Manages Ethiopian calendar conversion, DHIS2 discovery connect, file uploads, and SSE execution for HMIS reporting.
 */
export const useHmisJob = () => {
  const { authHeader } = useAuth();
  const { showToast } = useToast();

  // Ethiopian Calendar State (dynamically computed from current date)
  const initialEth = gregorianToEthiopian(new Date());
  const [ethYear, setEthYear] = useState(initialEth.year);
  const [ethMonth, setEthMonth] = useState(initialEth.month);
  const [calendarInfo, setCalendarInfo] = useState(null);

  // Connection & Discovery State (HM-01)
  const [dhis2Url, setDhis2Url] = useState('');
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [isConnecting, setIsConnecting] = useState(false);
  const [discoveryData, setDiscoveryData] = useState(null);
  const [discoveryError, setDiscoveryError] = useState(null);

  // Job & SSE Streaming State
  const [activeJobId, setActiveJobId] = useState(null);
  const [jobState, setJobState] = useState(null);
  const [liveLogs, setLiveLogs] = useState([]);
  const [isStreaming, setIsStreaming] = useState(false);
  const [outputArtifacts, setOutputArtifacts] = useState(null);
  const [computedIndicators, setComputedIndicators] = useState(null);

  const eventSourceRef = useRef(null);
  const previewTabRef = useRef(null);

  const fetchCalendar = useCallback(async (y, m) => {
    try {
      const res = await fetch(`/api/hmis/ethiopian-calendar?year=${y}&month=${m}`, {
        headers: authHeader(),
      });
      if (res.ok) {
        const data = await res.json();
        setCalendarInfo(data);
        return data;
      }
    } catch (err) {
      console.error('Failed to load Ethiopian calendar:', err);
    }
    return null;
  }, [authHeader]);

  useEffect(() => {
    fetchCalendar(ethYear, ethMonth);
  }, [ethYear, ethMonth, fetchCalendar]);

  const handleYearMonthChange = (y, m) => {
    setEthYear(y);
    setEthMonth(m);
  };

  // Connect to DHIS2 and discover metadata (HM-01)
  const handleConnectDhis2 = async () => {
    setIsConnecting(true);
    setDiscoveryError(null);
    try {
      const res = await fetch('/api/hmis/connect', {
        method: 'POST',
        headers: { ...authHeader(), 'Content-Type': 'application/json' },
        body: JSON.stringify({
          dhis2_url: dhis2Url || undefined,
          username: username || undefined,
          password: password || undefined,
          verify_ssl: true,
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || 'Connection failed');
      setDiscoveryData(data.discovery);
      showToast('Connected to DHIS2 and discovered programs', 'success');
      return data.discovery;
    } catch (err) {
      setDiscoveryError(err.message);
      showToast(err.message, 'error');
    } finally {
      setIsConnecting(false);
    }
  };

  // Upload helper
  const handleFileUpload = async (file) => {
    const formData = new FormData();
    formData.append('file', file);
    try {
      const res = await fetch('/api/hmis/upload', {
        method: 'POST',
        headers: authHeader(),
        body: formData,
      });
      const data = await res.json();
      if (res.ok) {
        showToast(`Uploaded "${file.name}"`, 'success');
        return data.filepath;
      } else {
        showToast(data.detail || 'Upload failed', 'error');
      }
    } catch (err) {
      showToast('Upload failed: ' + err.message, 'error');
    }
    return null;
  };

  const subscribeToJob = useCallback((jobId) => {
    if (eventSourceRef.current) {
      eventSourceRef.current.close();
    }
    setActiveJobId(jobId);
    setLiveLogs([]);
    setIsStreaming(true);
    setJobState({ status: 'running', progress: 0, message: 'Job initialized...' });
    setOutputArtifacts(null);
    setComputedIndicators(null);

    const token = localStorage.getItem('imnid_token');
    const sseUrl = `/api/jobs/${jobId}/stream${token ? `?token=${encodeURIComponent(token)}` : ''}`;
    const es = new EventSource(sseUrl);
    eventSourceRef.current = es;

    es.addEventListener('log', (e) => {
      try {
        const data = JSON.parse(e.data);
        setLiveLogs((prev) => [...prev, data.line || e.data]);
      } catch {
        setLiveLogs((prev) => [...prev, e.data]);
      }
    });

    es.addEventListener('progress', (e) => {
      try {
        const data = JSON.parse(e.data);
        setJobState((prev) => ({ ...prev, ...data }));
      } catch (err) {
        console.error('Progress error:', err);
      }
    });

    es.addEventListener('status', (e) => {
      try {
        const data = JSON.parse(e.data);
        setJobState((prev) => ({ ...prev, ...data }));
        if (
          data.status === 'completed' ||
          data.status === 'failed' ||
          data.status === 'cancelled' ||
          data.status === 'canceled'
        ) {
          setIsStreaming(false);
          es.close();

          if (data.status === 'failed' || data.status === 'cancelled' || data.status === 'canceled') {
            if (previewTabRef.current && !previewTabRef.current.closed) {
              writeTabStatusHtml(
                previewTabRef.current,
                data.status === 'failed' ? 'Generation Failed' : 'Generation Cancelled',
                data.error || data.message || 'Return to the IMNID Hub tab to inspect the job log.'
              );
              previewTabRef.current = null;
            }
          }

          // Refresh job details to capture artifacts, result_file, and tallies
          fetch(`/api/jobs/${jobId}`, { headers: authHeader() })
            .then((r) => r.json())
            .then((j) => {
              const resFile =
                j.result_file ||
                j.artifacts?.output_xlsx ||
                j.artifacts?.output_file ||
                j.artifacts?.filename ||
                j.result?.output_xlsx ||
                j.result?.output_file ||
                j.result?.filename;

              setJobState((prev) => ({
                ...prev,
                ...j,
                status: j.status || prev?.status || 'completed',
                result_file: resFile || prev?.result_file,
                artifacts: { ...prev?.artifacts, ...j.artifacts, ...j.result },
              }));

              const combined = { ...j.artifacts, ...j.result };
              const newArtifacts = [];
              if (combined.output_file) {
                newArtifacts.push(j.filename || combined.filename || String(combined.output_file).split(/[/\\]/).pop() || 'register_output.xlsx');
              }
              if (combined.output_xlsx) {
                newArtifacts.push(j.filename || combined.filename || String(combined.output_xlsx).split(/[/\\]/).pop() || 'aggregate_export.xlsx');
              }
              if (combined.output_csv) {
                newArtifacts.push(j.csv_filename || combined.csv_filename || 'aggregate_export.csv');
              }
              if (combined.preview_file) {
                newArtifacts.push(String(combined.preview_file).split(/[/\\]/).pop());
              }
              if (combined.export_json_file) {
                newArtifacts.push(String(combined.export_json_file).split(/[/\\]/).pop());
              }
              if (newArtifacts.length > 0) {
                setOutputArtifacts((prev) => [...new Set([...(prev || []), ...newArtifacts])]);
              }
              if (combined.values) {
                setComputedIndicators(combined.values);
              }
              if (combined.tallies) {
                setComputedIndicators(combined.tallies);
              }
            })
            .catch((err) => console.error('Failed to get job detail:', err));
        }
      } catch (err) {
        console.error('Status error:', err);
      }
    });

    es.onerror = () => {
      setIsStreaming(false);
      es.close();
    };
  }, [authHeader]);

  const handleSubmitJob = useCallback(async (endpoint, payload, options = {}) => {
    // Open the target browser tab synchronously inside the click gesture so pop-up blockers never block it
    let openedTab = null;
    if (options?.openInNewTab && typeof window !== 'undefined' && typeof window.open === 'function') {
      const existing = previewTabRef.current;
      openedTab = existing && !existing.closed ? existing : window.open('', '_blank');
      if (openedTab) {
        previewTabRef.current = openedTab;
        writeLoadingTabHtml(openedTab, options.tabTitle || 'HMIS Workbook');
      }
    }

    try {
      const res = await fetch(endpoint, {
        method: 'POST',
        headers: { ...authHeader(), 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || 'Job submission failed');
      if (data.job_id) {
        subscribeToJob(data.job_id);
        showToast(`Started reporting job #${data.job_id}`, 'success');
      } else if (openedTab && !openedTab.closed) {
        openedTab.close();
        previewTabRef.current = null;
      }
      return data;
    } catch (err) {
      if (openedTab && !openedTab.closed) {
        try {
          openedTab.close();
        } catch {
          writeTabStatusHtml(openedTab, 'Could Not Start Job', err.message || 'Job submission failed.');
        }
        previewTabRef.current = null;
      }
      showToast(`Error submitting job: ${err.message}`, 'error');
    }
  }, [authHeader, showToast, subscribeToJob]);

  const handleCancelJob = useCallback(async () => {
    if (!activeJobId) return;
    try {
      await fetch(`/api/jobs/${activeJobId}/cancel`, {
        method: 'POST',
        headers: authHeader(),
      });
      setIsStreaming(false);
      setLiveLogs((prev) => [...prev, '>>> Job cancellation requested by user...']);
    } catch (err) {
      console.error('Cancel error:', err);
    }
  }, [activeJobId, authHeader]);

  const resetJob = useCallback(() => {
    if (eventSourceRef.current) {
      eventSourceRef.current.close();
    }
    setActiveJobId(null);
    setJobState(null);
    setLiveLogs([]);
    setIsStreaming(false);
    setOutputArtifacts(null);
    setComputedIndicators(null);
  }, []);

  useEffect(() => {
    const onJobResumed = (ev) => {
      const { oldJobId, newJobId } = ev.detail || {};
      if (newJobId && oldJobId === activeJobId) {
        subscribeToJob(newJobId);
      }
    };
    window.addEventListener('imnid:job-resumed', onJobResumed);
    return () => window.removeEventListener('imnid:job-resumed', onJobResumed);
  }, [activeJobId, subscribeToJob]);

  useEffect(() => {
    return () => {
      if (eventSourceRef.current) {
        eventSourceRef.current.close();
      }
    };
  }, []);

  return {
    authHeader,
    ethYear,
    ethMonth,
    calendarInfo,
    handleYearMonthChange,
    dhis2Url,
    setDhis2Url,
    username,
    setUsername,
    password,
    setPassword,
    isConnecting,
    discoveryData,
    discoveryError,
    handleConnectDhis2,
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
  };
};

export default useHmisJob;
