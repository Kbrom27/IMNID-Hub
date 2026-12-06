import { useState, useRef, useEffect, useCallback } from 'react';
import { useAuth } from '../../context/AuthContext';
import { useToast } from '../../ui/ToastProvider';

/**
 * useInteropJob Hook
 * Manages background execution, SSE logs, cancel, and facilities/vault for Interoperability.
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
  const [vaultConns, setVaultConns] = useState({ bahmni: null, o3: null, online: null, offline: null });

  useEffect(() => {
    fetch('/api/v1/interop/facilities', { headers: authHeader() })
      .then((res) => res.json())
      .then((data) => {
        if (data && data.facilities) setFacilities(data.facilities);
      })
      .catch((err) => console.error('Failed to load facilities:', err));

    fetch('/api/settings/connections', { headers: authHeader() })
      .then((res) => res.json())
      .then((list) => {
        if (Array.isArray(list)) {
          const b = list.find((c) => c.system === 'bahmni');
          const o = list.find((c) => c.system === 'openmrs' || c.system === 'o3');
          const onl = list.find((c) => c.system === 'dhis2_online' || c.system === 'dhis2');
          const offl = list.find((c) => c.system === 'dhis2_offline');
          setVaultConns({ bahmni: b, o3: o, online: onl, offline: offl });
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
  const activeJobIdRef = useRef(null);
  const isStreamingRef = useRef(false);
  const dismissedJobIdsRef = useRef(new Set());

  const fetchLatestJobState = useCallback(async (jobId) => {
    try {
      const res = await fetch(`/api/jobs/${jobId}`, { headers: authHeader() });
      if (res.ok) {
        const data = await res.json();
        setJobState(data);
        if (data.status === 'completed' || data.status === 'failed' || data.status === 'canceled') {
          isStreamingRef.current = false;
          setIsStreaming(false);
        }
        return data;
      }
    } catch (err) {
      console.error('Failed to fetch latest job state:', err);
    }
    return null;
  }, [authHeader]);

  const subscribeToJob = useCallback((jobId, initialJobData = null) => {
    if (!jobId) return;
    // Avoid tearing down an already-open live SSE connection to the exact same job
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
        es.close();
        if (eventSourceRef.current === es) {
          eventSourceRef.current = null;
        }
        fetchLatestJobState(jobId).then((latest) => {
          onJobCompleteRef.current?.(jobId, latest || stateData);
        });
      }
    };

    // Named SSE events from JobEngine (deduplicated — unnamed fallback events are ignored to avoid double logs)
    es.addEventListener('log', (e) => {
      try {
        const data = JSON.parse(e.data);
        const line = data?.line || data?.item?.text || e.data;
        if (line) setLiveLogs((prev) => [...prev, line]);
      } catch {
        if (e.data) setLiveLogs((prev) => [...prev, e.data]);
      }
    });

    es.addEventListener('progress', (e) => {
      try {
        const data = JSON.parse(e.data);
        setJobState((prev) => ({ ...(prev || {}), ...data }));
      } catch (err) {
        console.error('Progress event parse error:', err);
      }
    });

    es.addEventListener('status', (e) => {
      try {
        const data = JSON.parse(e.data);
        setJobState((prev) => ({ ...(prev || {}), ...data }));
        finishIfTerminal(data);
      } catch (err) {
        console.error('Status event parse error:', err);
      }
    });

    es.onerror = () => {
      isStreamingRef.current = false;
      setIsStreaming(false);
      es.close();
      if (eventSourceRef.current === es) {
        eventSourceRef.current = null;
      }
      fetchLatestJobState(jobId).then((latest) => {
        if (latest && (latest.status === 'completed' || latest.status === 'failed' || latest.status === 'canceled')) {
          onJobCompleteRef.current?.(jobId, latest);
        }
      });
    };
  }, [fetchLatestJobState]);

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
      await fetch(`/api/jobs/${activeJobId}/cancel`, {
        method: 'POST',
        headers: authHeader(),
      });
      isStreamingRef.current = false;
      setIsStreaming(false);
      setJobState((prev) => (prev ? { ...prev, status: 'canceled', message: 'Canceled by user' } : null));
      setLiveLogs((prev) => [...prev, '>>> Cancellation requested by user...']);
    } catch (err) {
      console.error('Cancel job error:', err);
    }
  }, [activeJobId, authHeader]);

  const executeApiJob = useCallback(async (endpoint, payload) => {
    try {
      const res = await fetch(endpoint, {
        method: 'POST',
        headers: { ...authHeader(), 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });

      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        showToast(`Failed to launch operation: ${err.detail || 'Server error'}`, 'error');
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
    if (activeJobIdRef.current) {
      dismissedJobIdsRef.current.add(activeJobIdRef.current);
    }
    activeJobIdRef.current = null;
    isStreamingRef.current = false;
    setActiveJobId(null);
    setJobState(null);
    setLiveLogs([]);
    setIsStreaming(false);
  }, []);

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
    };
  }, []);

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
