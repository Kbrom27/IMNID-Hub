import React, { createContext, useContext, useState, useEffect, useRef, useCallback, useMemo } from 'react';
import { useAuth } from './AuthContext';
import { useToast } from '../ui/ToastProvider';

const ActiveJobsContext = createContext({
  jobs: [],
  runningJobs: [],
  recentResumableJobs: [],
  isTrayOpen: false,
  setIsTrayOpen: () => {},
  toggleTray: () => {},
  refreshJobs: async () => {},
  cancelJob: async () => {},
  resumeJob: async () => null,
});

/**
 * ActiveJobsProvider
 * Global background-job observer that keeps the Topbar active-jobs pill and floating
 * ActiveJobsTray synchronized across page transitions, and fires completion/failure
 * toasts when a running job finishes while the operator is on another page.
 */
export const ActiveJobsProvider = ({ children }) => {
  const { token, authHeader } = useAuth();
  const { showToast } = useToast();

  const [jobs, setJobs] = useState([]);
  const [isTrayOpen, setIsTrayOpen] = useState(false);

  const prevStatusByIdRef = useRef(new Map());
  const initializedRef = useRef(false);

  const refreshJobs = useCallback(async () => {
    if (!token) return;
    try {
      const res = await fetch('/api/jobs?limit=25', { headers: authHeader() });
      if (!res.ok) return;
      const data = await res.json();
      const list = Array.isArray(data) ? data : data.jobs || [];

      if (initializedRef.current) {
        for (const j of list) {
          const prev = prevStatusByIdRef.current.get(j.id);
          const cur = (j.status || '').toLowerCase();
          if ((prev === 'running' || prev === 'pending') && cur !== prev) {
            const label = j.action && j.action !== 'general' ? j.action : j.module || `Job #${String(j.id).slice(0, 8)}`;
            if (cur === 'completed') {
              showToast(`Completed: ${label} (#${String(j.id).slice(0, 8)})`, 'success');
            } else if (cur === 'failed') {
              const saved = Number(j.checkpoint_summary?.items_done || 0);
              const resumeHint = j.can_resume
                ? saved > 0
                  ? ` — Checkpoint saved at ${saved.toLocaleString()} items (Resume available)`
                  : ' — Resume from checkpoint available'
                : '';
              showToast(`Failed: ${label} (#${String(j.id).slice(0, 8)})${resumeHint}`, 'error');
            }
          }
        }
      } else {
        initializedRef.current = true;
      }

      const nextMap = new Map();
      for (const j of list) {
        nextMap.set(j.id, (j.status || '').toLowerCase());
      }
      prevStatusByIdRef.current = nextMap;
      setJobs(list);
    } catch {
      // non-fatal background poll error
    }
  }, [token, authHeader, showToast]);

  const runningJobs = useMemo(
    () => jobs.filter((j) => ['running', 'pending'].includes((j.status || '').toLowerCase())),
    [jobs]
  );

  const recentResumableJobs = useMemo(
    () =>
      jobs
        .filter((j) => {
          const s = (j.status || '').toLowerCase();
          return (s === 'failed' || s === 'canceled' || s === 'cancelled') && j.can_resume;
        })
        .slice(0, 4),
    [jobs]
  );

  useEffect(() => {
    if (!token) {
      setJobs([]);
      prevStatusByIdRef.current.clear();
      initializedRef.current = false;
      return;
    }
    refreshJobs();
  }, [token, refreshJobs]);

  // Adaptive polling: 4s when jobs are actively running, 15s when idle
  useEffect(() => {
    if (!token) return;
    const intervalMs = runningJobs.length > 0 ? 4000 : 15000;
    const timer = setInterval(refreshJobs, intervalMs);
    return () => clearInterval(timer);
  }, [token, runningJobs.length, refreshJobs]);

  const cancelJob = useCallback(
    async (jobId) => {
      if (!jobId) return;
      try {
        const res = await fetch(`/api/jobs/${encodeURIComponent(jobId)}/cancel`, {
          method: 'POST',
          headers: authHeader(),
        });
        if (res.ok) {
          showToast(`Cancellation requested for #${String(jobId).slice(0, 8)}`, 'warning');
          refreshJobs();
        }
      } catch (err) {
        showToast(`Could not cancel job: ${String(err)}`, 'error');
      }
    },
    [authHeader, showToast, refreshJobs]
  );

  const resumeJob = useCallback(
    async (job) => {
      if (!job?.id) return null;
      try {
        const res = await fetch(`/api/jobs/${encodeURIComponent(job.id)}/resume`, {
          method: 'POST',
          headers: authHeader(),
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) {
          showToast(data.detail || `Could not resume #${String(job.id).slice(0, 8)}`, 'error');
          return null;
        }
        const newJobId = data.job_id;
        showToast(`Resuming from checkpoint → #${String(newJobId).slice(0, 8)}`, 'success');
        if (typeof window !== 'undefined' && newJobId) {
          window.dispatchEvent(
            new CustomEvent('imnid:job-resumed', {
              detail: { oldJobId: job.id, newJobId, data },
            })
          );
        }
        await refreshJobs();
        return newJobId;
      } catch (err) {
        showToast(`Resume failed: ${String(err)}`, 'error');
        return null;
      }
    },
    [authHeader, showToast, refreshJobs]
  );

  const toggleTray = useCallback(() => setIsTrayOpen((prev) => !prev), []);

  return (
    <ActiveJobsContext.Provider
      value={{
        jobs,
        runningJobs,
        recentResumableJobs,
        isTrayOpen,
        setIsTrayOpen,
        toggleTray,
        refreshJobs,
        cancelJob,
        resumeJob,
      }}
    >
      {children}
    </ActiveJobsContext.Provider>
  );
};

export const useActiveJobs = () => useContext(ActiveJobsContext);

export default ActiveJobsContext;
