import { useState, useRef, useEffect, useCallback } from 'react';
import { useAuth } from '../../context/AuthContext';
import { useToast } from '../../ui/ToastProvider';

const MAX_LIVE_LOG_LINES = 2000;

function formatApiErrorDetail(detail, fallback = 'Server error') {
  if (!detail) return fallback;
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((item) => {
        if (typeof item === 'string') return item;
        const loc = Array.isArray(item?.loc) ? item.loc.slice(1).join('.') : '';
        return loc ? `${loc}: ${item.msg || JSON.stringify(item)}` : item?.msg || JSON.stringify(item);
      })
      .join('; ');
  }
  if (typeof detail === 'object') {
    return detail.message || JSON.stringify(detail);
  }
  return String(detail);
}

/**
 * useInteropJob Hook
 * Manages background execution, resilient SSE + polling fallback, cancel, and facilities/vault for Interoperability.
 */
export const useInteropJob = (options = {}) => {
  const { authHeader } = useAuth();
  const { showToast } = useToast();

  const modulesKey = Array.isArray(options.autoAttachModules)
    ? options.autoAttachModules.join(',')
    : '';
  const onJobCompleteRef = useRef(options.onJobComplete);
  onJobCompleteRef.current = options.onJobComplete;

  const [facilities, setFacilities] = useState([]);
  const [vaultConns, setVaultConns] = useState({
    bahmni: null,
    o3: null,
    online: null,
    offline: null,
    fhir_shr: null,
  });

  useEffect(() => {
    fetch('/api/v1/interop/facilities', { headers: authHeader() })
      .then((res) => (res.ok ? res.json() : null))
      .then((data) => {
        if (data && data.facilities) setFacilities(data.facilities);
      })
      .catch((err) => console.error('Failed to load facilities:', err));

    fetch('/api/settings/connections', { headers: authHeader() })
      .then((res) => (res.ok ? res.json() : null))
      .then((list) => {
        if (Array.isArray(list)) {
          const b = list.find((c) => c.system === 'bahmni');
          const o = list.find((c) => c.system === 'openmrs' || c.system === 'o3');
          const onl = list.find((c) => c.system === 'dhis2_online' || c.system === 'dhis2');
          const offl = list.find((c) => c.system === 'dhis2_offline');
          const shr = list.find((c) => c.system === 'fhir_shr');
          setVaultConns({ bahmni: b, o3: o, online: onl, offline: offl, fhir_shr: shr });
        }
      })
      .catch((err) => console.error('Failed to load connection settings:', err));
  }, [authHeader]);

  // Shared Job and SSE State
  const [activeJobId, setActiveJobId] = useState(null);
  const [jobState, setJobState] = useState(null);
  const [liveLogs, setLiveLogs] = useState([]);
  const [isStreaming, setIsStreaming] = useState(false);

  const eventSourceRef = useRef(null);
  const fallbackPollRef = useRef(null);
  const activeJobIdRef = useRef(null);
  const isStreamingRef = useRef(false);
  const dismissedJobIdsRef = useRef(new Set());

  const clearFallbackPoll = useCallback(() => {
    if (fallbackPollRef.current) {
      clearInterval(fallbackPollRef.current);
      fallbackPollRef.current = null;
    }
  }, []);

  const appendLogLine = useCallback((line) => {
    if (!line) return;
    setLiveLogs((prev) =>
      prev.length >= MAX_LIVE_LOG_LINES ? [...prev.slice(-(MAX_LIVE_LOG_LINES - 1)), line] : [...prev, line]
    );
  }, []);

  const fetchLatestJobState = useCallback(async (jobId) => {
    try {
      const res = await fetch(`/api/jobs/${jobId}`, { headers: authHeader() });
      if (res.ok) {
        const data = await res.json();
        if (activeJobIdRef.current !== jobId) return data;
        setJobState(data);
        if (data.status === 'completed' || data.status === 'failed' || data.status === 'canceled') {
          isStreamingRef.current = false;
          setIsStreaming(false);
          clearFallbackPoll();
        }
        return data;
      }
    } catch (err) {
      console.error('Failed to fetch latest job state:', err);
    }
    return null;
  }, [authHeader, clearFallbackPoll]);

  const subscribeToJob = useCallback((jobId, initialJobData = null) => {
    if (!jobId) return;
    if (activeJobIdRef.current === jobId && isStreamingRef.current) {
      if (initialJobData) {
        setJobState((prev) => ({ ...(prev || {}), ...initialJobData }));
      }
      return;
    }
    if (eventSourceRef.current) {
      eventSourceRef.current.close();
      eventSourceRef.current = null;
    }
    clearFallbackPoll();

    dismissedJobIdsRef.current.delete(jobId);
    activeJobIdRef.current = jobId;
    setActiveJobId(jobId);
    setLiveLogs([]);

    const initialStatus = initialJobData?.status;
    if (initialStatus === 'completed' || initialStatus === 'failed' || initialStatus === 'canceled') {
      isStreamingRef.current = false;
      setIsStreaming(false);
      setJobState(initialJobData);
      fetchLatestJobState(jobId);
      return;
    }

    isStreamingRef.current = true;
    setIsStreaming(true);
    setJobState(
      initialJobData
        ? { status: 'running', progress: 0, message: 'Attaching to live job...', ...initialJobData }
        : { status: 'running', progress: 0, message: 'Job initialized...' }
    );

    const token = localStorage.getItem('imnid_token');
    const sseUrl = `/api/jobs/${jobId}/stream${token ? `?token=${encodeURIComponent(token)}` : ''}`;
    const es = new EventSource(sseUrl);
    eventSourceRef.current = es;

    const finishIfTerminal = (stateData) => {
      if (
        stateData &&
        (stateData.status === 'completed' || stateData.status === 'failed' || stateData.status === 'canceled')
      ) {
        isStreamingRef.current = false;
        setIsStreaming(false);
        clearFallbackPoll();
        es.close();
        if (eventSourceRef.current === es) {
          eventSourceRef.current = null;
        }
        fetchLatestJobState(jobId).then((latest) => {
          onJobCompleteRef.current?.(jobId, latest || stateData);
        });
      }
    };

    es.addEventListener('log', (e) => {
      if (activeJobIdRef.current !== jobId) return;
      try {
        const data = JSON.parse(e.data);
        const line = data?.line || data?.item?.text || e.data;
        appendLogLine(line);
      } catch {
        appendLogLine(e.data);
      }
    });

    es.addEventListener('progress', (e) => {
      if (activeJobIdRef.current !== jobId) return;
      try {
        const data = JSON.parse(e.data);
        setJobState((prev) => ({ ...(prev || {}), ...data }));
      } catch (err) {
        console.error('Progress event parse error:', err);
      }
    });

    es.addEventListener('status', (e) => {
      if (activeJobIdRef.current !== jobId) return;
      try {
        const data = JSON.parse(e.data);
        setJobState((prev) => ({ ...(prev || {}), ...data }));
        finishIfTerminal(data);
      } catch (err) {
        console.error('Status event parse error:', err);
      }
    });

    es.onerror = () => {
      es.close();
      if (eventSourceRef.current === es) {
        eventSourceRef.current = null;
      }
      if (activeJobIdRef.current !== jobId) return;

      fetchLatestJobState(jobId).then((latest) => {
        if (activeJobIdRef.current !== jobId) return;
        if (latest && (latest.status === 'completed' || latest.status === 'failed' || latest.status === 'canceled')) {
          isStreamingRef.current = false;
          setIsStreaming(false);
          clearFallbackPoll();
          onJobCompleteRef.current?.(jobId, latest);
        } else if (latest && (latest.status === 'running' || latest.status === 'pending')) {
          // Stream dropped mid-job (e.g. proxy timeout); fall back to polling until terminal
          isStreamingRef.current = true;
          setIsStreaming(true);
          clearFallbackPoll();
          fallbackPollRef.current = setInterval(async () => {
            if (activeJobIdRef.current !== jobId) {
              clearFallbackPoll();
              return;
            }
            const polled = await fetchLatestJobState(jobId);
            if (polled && (polled.status === 'completed' || polled.status === 'failed' || polled.status === 'canceled')) {
              clearFallbackPoll();
              onJobCompleteRef.current?.(jobId, polled);
            }
          }, 2500);
        } else {
          isStreamingRef.current = false;
          setIsStreaming(false);
        }
      });
    };
  }, [appendLogLine, clearFallbackPoll, fetchLatestJobState]);

  // Auto-attach to any active running/pending job for the requested module(s) on mount
  useEffect(() => {
    if (!modulesKey) return;
    const allowedModules = new Set(modulesKey.split(',').filter(Boolean));
    let cancelled = false;

    const checkRunningJob = async () => {
      try {
        const res = await fetch('/api/jobs?limit=25', { headers: authHeader() });
        if (!res.ok || cancelled) return;
        const data = await res.json();
        const jobs = Array.isArray(data?.jobs) ? data.jobs : [];
        const running = jobs.find(
          (j) =>
            j &&
            allowedModules.has(j.module) &&
            (j.status === 'running' || j.status === 'pending') &&
            !dismissedJobIdsRef.current.has(j.id)
        );
        if (running && !cancelled && activeJobIdRef.current !== running.id) {
          subscribeToJob(running.id, running);
        }
      } catch {
        // non-fatal
      }
    };

    checkRunningJob();
    return () => {
      cancelled = true;
    };
  }, [modulesKey, authHeader, subscribeToJob]);

  const cancelActiveJob = useCallback(async () => {
    if (!activeJobId) return;
    try {
      const res = await fetch(`/api/jobs/${activeJobId}/cancel`, {
        method: 'POST',
        headers: authHeader(),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        showToast(`Failed to cancel job: ${formatApiErrorDetail(err.detail, `HTTP ${res.status}`)}`, 'error');
        return;
      }
      if (eventSourceRef.current) {
        eventSourceRef.current.close();
        eventSourceRef.current = null;
      }
      clearFallbackPoll();
      isStreamingRef.current = false;
      setIsStreaming(false);
      setJobState((prev) => (prev ? { ...prev, status: 'canceled', message: 'Canceled by user' } : null));
      appendLogLine('>>> Cancellation requested by user...');
    } catch (err) {
      console.error('Cancel job error:', err);
      showToast(`Cancel error: ${String(err)}`, 'error');
    }
  }, [activeJobId, appendLogLine, authHeader, clearFallbackPoll, showToast]);

  const executeApiJob = useCallback(async (endpoint, payload) => {
    try {
      const res = await fetch(endpoint, {
        method: 'POST',
        headers: { ...authHeader(), 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });

      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        showToast(`Failed to launch operation: ${formatApiErrorDetail(err.detail)}`, 'error');
        return false;
      }

      const data = await res.json();
      subscribeToJob(data.job_id, data.title ? { action: data.title, status: 'running', progress: 0 } : null);
      showToast(`Started operation #${data.job_id}`, 'success');
      return data;
    } catch (err) {
      showToast(`Submission error: ${String(err)}`, 'error');
      return false;
    }
  }, [authHeader, showToast, subscribeToJob]);

  const resetJob = useCallback(() => {
    if (eventSourceRef.current) {
      eventSourceRef.current.close();
      eventSourceRef.current = null;
    }
    clearFallbackPoll();
    if (activeJobIdRef.current) {
      dismissedJobIdsRef.current.add(activeJobIdRef.current);
    }
    activeJobIdRef.current = null;
    isStreamingRef.current = false;
    setActiveJobId(null);
    setJobState(null);
    setLiveLogs([]);
    setIsStreaming(false);
  }, [clearFallbackPoll]);

  const isJobDismissed = useCallback((jobId) => dismissedJobIdsRef.current.has(jobId), []);

  useEffect(() => {
    const onJobResumed = (ev) => {
      const { oldJobId, newJobId } = ev.detail || {};
      if (newJobId && oldJobId === activeJobIdRef.current) {
        subscribeToJob(newJobId, { status: 'running', progress: 0, message: 'Resuming from checkpoint...' });
      }
    };
    window.addEventListener('imnid:job-resumed', onJobResumed);
    return () => window.removeEventListener('imnid:job-resumed', onJobResumed);
  }, [subscribeToJob]);

  useEffect(() => {
    return () => {
      if (eventSourceRef.current) {
        eventSourceRef.current.close();
      }
      clearFallbackPoll();
    };
  }, [clearFallbackPoll]);

  return {
    authHeader,
    facilities,
    vaultConns,
    activeJobId,
    jobState,
    liveLogs,
    isStreaming,
    subscribeToJob,
    cancelActiveJob,
    executeApiJob,
    resetJob,
    isJobDismissed,
  };
};

export default useInteropJob;
