import React, { useState, useEffect, useRef, useMemo, useCallback } from 'react';
import { useSearchParams } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import { useI18n } from '../context/I18nContext';
import {
  Activity,
  RotateCcw,
  Terminal,
  Download,
  X,
  StopCircle,
  Search,
  ChevronDown,
  ChevronUp,
  AlertCircle,
  RotateCw,
  Clock,
  ArrowUpDown,
  AlignJustify,
  Rows3,
} from 'lucide-react';
import { PageHeader, StatusBadge, Tooltip, LogViewer, Skeleton } from '../ui';

function formatRelativeTime(isoString) {
  if (!isoString) return 'Just now';
  try {
    const diffSec = Math.floor((Date.now() - new Date(isoString).getTime()) / 1000);
    if (diffSec < 60) return `${Math.max(1, diffSec)}s ago`;
    const diffMin = Math.floor(diffSec / 60);
    if (diffMin < 60) return `${diffMin}m ago`;
    const diffHr = Math.floor(diffMin / 60);
    if (diffHr < 24) return `${diffHr}h ago`;
    const diffDay = Math.floor(diffHr / 24);
    return `${diffDay}d ago`;
  } catch {
    return 'Recently';
  }
}

function formatDateTime(isoString) {
  if (!isoString) return 'N/A';
  try {
    const d = new Date(isoString);
    return d.toLocaleString(undefined, {
      year: 'numeric',
      month: 'short',
      day: 'numeric',
      hour: '2-digit',
      minute: '2-digit',
      second: '2-digit',
    });
  } catch {
    return isoString;
  }
}

function formatDuration(startIso, endIso) {
  if (!startIso) return '—';
  try {
    const start = new Date(startIso).getTime();
    const end = endIso ? new Date(endIso).getTime() : Date.now();
    const durationSec = Math.max(0, Math.floor((end - start) / 1000));
    if (durationSec < 60) return `${durationSec}s`;
    const min = Math.floor(durationSec / 60);
    const sec = durationSec % 60;
    return `${min}m ${sec}s`;
  } catch {
    return '—';
  }
}

function getDurationSeconds(startIso, endIso) {
  if (!startIso) return -1;
  try {
    const start = new Date(startIso).getTime();
    const end = endIso ? new Date(endIso).getTime() : Date.now();
    return Math.max(0, Math.floor((end - start) / 1000));
  } catch {
    return -1;
  }
}

export const JobHistory = () => {
  const { authHeader, isViewer } = useAuth();
  const { t } = useI18n();
  const [searchParams, setSearchParams] = useSearchParams();

  const [jobs, setJobs] = useState([]);
  const [loading, setLoading] = useState(true);
  const [filterStatus, setFilterStatus] = useState(() => searchParams.get('status') || 'all');
  const [filterModule, setFilterModule] = useState(() => searchParams.get('module') || '');
  const [searchQuery, setSearchQuery] = useState(() => searchParams.get('q') || '');
  const [sortBy, setSortBy] = useState('created_at');
  const [sortDir, setSortDir] = useState('desc');
  const [dense, setDense] = useState(() => localStorage.getItem('imnid_table_density') === 'compact');
  const [pageSize, setPageSize] = useState(15);
  const [expandedErrorRow, setExpandedErrorRow] = useState(null);
  const [resumingJobId, setResumingJobId] = useState(null);
  const [resumeBanner, setResumeBanner] = useState(null);

  // Telemetry refresh age
  const [lastRefreshedAt, setLastRefreshedAt] = useState(Date.now());
  const [secondsAgo, setSecondsAgo] = useState(0);

  // Active Streaming Log modal
  const [activeJob, setActiveJob] = useState(null);
  const [liveLogs, setLiveLogs] = useState([]);
  const [liveState, setLiveState] = useState(null);
  const [isStreaming, setIsStreaming] = useState(false);
  const eventSourceRef = useRef(null);
  const autoOpenedJobRef = useRef(null);

  const toggleDensity = () => {
    setDense((prev) => {
      const next = !prev;
      localStorage.setItem('imnid_table_density', next ? 'compact' : 'comfortable');
      return next;
    });
  };

  const toggleSort = (col) => {
    if (sortBy === col) {
      setSortDir((prev) => (prev === 'asc' ? 'desc' : 'asc'));
    } else {
      setSortBy(col);
      setSortDir(col === 'created_at' || col === 'progress' || col === 'duration' ? 'desc' : 'asc');
    }
  };

  // Sync filters into URL search params (preserving ?job=<id> if present)
  useEffect(() => {
    const next = new URLSearchParams();
    if (filterStatus && filterStatus !== 'all') next.set('status', filterStatus);
    if (filterModule) next.set('module', filterModule);
    if (searchQuery.trim()) next.set('q', searchQuery.trim());
    const currentJobParam = searchParams.get('job');
    if (currentJobParam) next.set('job', currentJobParam);
    if (next.toString() !== searchParams.toString()) {
      setSearchParams(next, { replace: true });
    }
  }, [filterStatus, filterModule, searchQuery, searchParams, setSearchParams]);

  const fetchJobs = useCallback(async () => {
    setLoading(true);
    try {
      const url = filterModule ? `/api/jobs?module=${filterModule}&limit=100` : '/api/jobs?limit=100';
      const res = await fetch(url, { headers: authHeader() });
      if (res.ok) {
        const data = await res.json();
        setJobs(data.jobs || []);
        setLastRefreshedAt(Date.now());
        setSecondsAgo(0);
      }
    } catch (e) {
      console.error('Failed to fetch jobs:', e);
    } finally {
      setLoading(false);
    }
  }, [filterModule, authHeader]);

  useEffect(() => {
    fetchJobs();
    const timer = setInterval(fetchJobs, 12000);
    return () => clearInterval(timer);
  }, [fetchJobs]);

  // Seconds ago tracker
  useEffect(() => {
    const timer = setInterval(() => {
      setSecondsAgo(Math.floor((Date.now() - lastRefreshedAt) / 1000));
    }, 1000);
    return () => clearInterval(timer);
  }, [lastRefreshedAt]);

  // Filtered, searched, and sorted jobs
  const filteredJobs = useMemo(() => {
    const list = jobs.filter((j) => {
      const status = (j.status || '').toLowerCase();
      if (filterStatus === 'completed' && status !== 'completed') return false;
      if (filterStatus === 'failed' && status !== 'failed') return false;
      if (filterStatus === 'running' && status !== 'running') return false;
      if (filterStatus === 'cancelled' && status !== 'cancelled' && status !== 'canceled') return false;

      if (searchQuery.trim()) {
        const q = searchQuery.toLowerCase().trim();
        const idMatch = String(j.id || '').toLowerCase().includes(q);
        const actionMatch = String(j.action || '').toLowerCase().includes(q);
        const pipeMatch = String(j.pipeline || '').toLowerCase().includes(q);
        const modMatch = String(j.module || '').toLowerCase().includes(q);
        if (!idMatch && !actionMatch && !pipeMatch && !modMatch) return false;
      }
      return true;
    });

    const getVal = (j) => {
      if (sortBy === 'created_at') return String(j.created_at || j.started_at || '');
      if (sortBy === 'action') return String(j.action || j.pipeline || '').toLowerCase();
      if (sortBy === 'module') return String(j.module || '').toLowerCase();
      if (sortBy === 'status') return String(j.status || '').toLowerCase();
      if (sortBy === 'progress') return Number(j.progress || 0);
      if (sortBy === 'duration') return getDurationSeconds(j.created_at || j.started_at, j.completed_at);
      return String(j.created_at || '');
    };

    list.sort((a, b) => {
      const av = getVal(a);
      const bv = getVal(b);
      if (av === bv) return 0;
      const cmp = av < bv ? -1 : 1;
      return sortDir === 'asc' ? cmp : -cmp;
    });
    return list;
  }, [jobs, filterStatus, searchQuery, sortBy, sortDir]);

  const visibleJobs = useMemo(() => {
    return filteredJobs.slice(0, pageSize);
  }, [filteredJobs, pageSize]);

  // Counts by status
  const counts = useMemo(() => {
    return {
      all: jobs.length,
      running: jobs.filter((j) => (j.status || '').toLowerCase() === 'running').length,
      completed: jobs.filter((j) => (j.status || '').toLowerCase() === 'completed').length,
      failed: jobs.filter((j) => (j.status || '').toLowerCase() === 'failed').length,
      cancelled: jobs.filter((j) => {
        const s = (j.status || '').toLowerCase();
        return s === 'cancelled' || s === 'canceled';
      }).length,
    };
  }, [jobs]);

  const startStream = useCallback((jobId) => {
    if (eventSourceRef.current) {
      eventSourceRef.current.close();
    }

    setIsStreaming(true);
    const token = localStorage.getItem('imnid_token');
    const es = new EventSource(`/api/jobs/${jobId}/stream${token ? `?token=${encodeURIComponent(token)}` : ''}`);
    eventSourceRef.current = es;

    const applyStateUpdate = (stateData) => {
      if (!stateData) return;
      setLiveState((prev) => ({ ...(prev || {}), ...stateData }));
      if (['completed', 'failed', 'canceled'].includes(stateData.status)) {
        setIsStreaming(false);
        es.close();
        fetchJobs();
      }
    };

    const formatLogEntry = (raw) => {
      if (!raw) return '';
      if (typeof raw === 'string') return raw;
      const item = raw.item && typeof raw.item === 'object' ? raw.item : raw;
      if (item && typeof item === 'object' && item.text) {
        if (item.timestamp && item.level) {
          return `[${item.timestamp}] [${item.level}] ${item.text}`;
        }
        return String(item.text);
      }
      return String(raw.line || raw.text || raw.message || '');
    };

    es.onmessage = (event) => {
      try {
        const parsed = JSON.parse(event.data);
        // Backend emits every log line both as named `event: log` and unnamed `data: {type: 'log'}`.
        // Handle logs strictly in the named `log` listener below to avoid duplicate raw-JSON lines.
        if (parsed.type === 'progress') {
          setLiveState((prev) => ({ ...(prev || {}), ...(parsed.data || parsed) }));
        } else if (parsed.type === 'state' || parsed.type === 'status') {
          applyStateUpdate(parsed.data || parsed);
        }
      } catch (e) {
        console.error(e);
      }
    };

    es.addEventListener('log', (event) => {
      try {
        const data = JSON.parse(event.data);
        const line = formatLogEntry(data);
        if (line) setLiveLogs((prev) => [...prev, line]);
      } catch {
        if (event.data) setLiveLogs((prev) => [...prev, event.data]);
      }
    });

    es.addEventListener('progress', (event) => {
      try {
        const data = JSON.parse(event.data);
        setLiveState((prev) => ({ ...(prev || {}), ...data }));
      } catch (e) {
        console.error(e);
      }
    });

    es.addEventListener('status', (event) => {
      try {
        const data = JSON.parse(event.data);
        applyStateUpdate(data);
      } catch (e) {
        console.error(e);
      }
    });

    es.onerror = () => {
      setIsStreaming(false);
      es.close();
    };
  }, [fetchJobs]);

  const openLogViewer = useCallback((job) => {
    setActiveJob(job);
    setLiveLogs([]);
    setLiveState(job);
    startStream(job.id);
    const next = new URLSearchParams(searchParams);
    next.set('job', job.id);
    setSearchParams(next, { replace: true });
  }, [startStream, searchParams, setSearchParams]);

  const closeLogViewer = useCallback(() => {
    if (eventSourceRef.current) {
      eventSourceRef.current.close();
      eventSourceRef.current = null;
    }
    setActiveJob(null);
    setIsStreaming(false);
    autoOpenedJobRef.current = null;
    const next = new URLSearchParams(searchParams);
    if (next.has('job')) {
      next.delete('job');
      setSearchParams(next, { replace: true });
    }
    fetchJobs();
  }, [fetchJobs, searchParams, setSearchParams]);

  // Deep-link support: /jobs?job=<id> auto-opens the streaming log viewer
  const deepLinkedJobId = searchParams.get('job');
  useEffect(() => {
    if (!deepLinkedJobId || autoOpenedJobRef.current === deepLinkedJobId) return;
    const existing = jobs.find((j) => String(j.id) === String(deepLinkedJobId));
    if (existing) {
      autoOpenedJobRef.current = deepLinkedJobId;
      openLogViewer(existing);
      return;
    }
    if (!loading) {
      autoOpenedJobRef.current = deepLinkedJobId;
      fetch(`/api/jobs/${encodeURIComponent(deepLinkedJobId)}`, { headers: authHeader() })
        .then((res) => (res.ok ? res.json() : null))
        .then((data) => {
          if (data?.id) openLogViewer(data);
        })
        .catch(() => {});
    }
  }, [deepLinkedJobId, jobs, loading, authHeader, openLogViewer]);

  // Escape key closes the streaming log modal
  useEffect(() => {
    if (!activeJob) return undefined;
    const onKeyDown = (e) => {
      if (e.key === 'Escape') closeLogViewer();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [activeJob, closeLogViewer]);

  // Clean up SSE stream on unmount
  useEffect(() => {
    return () => {
      if (eventSourceRef.current) {
        eventSourceRef.current.close();
        eventSourceRef.current = null;
      }
    };
  }, []);

  const cancelJob = async (jobId) => {
    try {
      await fetch(`/api/jobs/${jobId}/cancel`, {
        method: 'POST',
        headers: authHeader(),
      });
      fetchJobs();
    } catch (e) {
      console.error(e);
    }
  };

  const resumeJob = async (job) => {
    if (!job?.id || resumingJobId) return;
    setResumingJobId(job.id);
    setResumeBanner(null);
    try {
      const res = await fetch(`/api/jobs/${encodeURIComponent(job.id)}/resume`, {
        method: 'POST',
        headers: authHeader(),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        setResumeBanner({ type: 'error', text: data.detail || `Unable to resume job #${String(job.id).slice(0, 8)}` });
        return;
      }
      const newId = data.job_id;
      const savedCount = Number(job.checkpoint_summary?.items_done || 0);
      setResumeBanner({
        type: 'success',
        text:
          savedCount > 0
            ? `Resumed #${String(job.id).slice(0, 8)} from ${savedCount.toLocaleString()} saved items → Job #${String(newId).slice(0, 8)}`
            : `Resumed #${String(job.id).slice(0, 8)} from checkpoint → Job #${String(newId).slice(0, 8)}`,
      });
      await fetchJobs();
      openLogViewer({
        ...job,
        id: newId,
        status: 'running',
        progress: 0,
        message: 'Resuming from checkpoint...',
      });
    } catch (e) {
      setResumeBanner({ type: 'error', text: `Resume failed: ${String(e)}` });
    } finally {
      setResumingJobId(null);
    }
  };

  return (
    <div className="space-y-6 w-full">
      {/* 1. Shared PageHeader */}
      <PageHeader
        hero
        accent="teal"
        icon={<Activity className="w-5 h-5" />}
        title={t('jobs.title', 'Job Monitor')}
        subtitle="Inspect active, completed, failed, and resumable background syncs, exports, and live logs."
        breadcrumbs={[{ label: t('nav.overview', 'Overview'), to: '/' }, { label: t('jobs.title', 'Job Monitor') }]}
        actions={
          <div className="flex items-center gap-2">
            <span className="text-xs text-slate-500 dark:text-slate-400 font-sans tabular-nums hidden sm:inline px-2 py-1 rounded-lg bg-slate-100/80 dark:bg-slate-800/70">
              {secondsAgo}s ago
            </span>
            <button
              type="button"
              onClick={toggleDensity}
              className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl border border-slate-200/90 dark:border-slate-700 bg-white dark:bg-slate-800/90 hover:bg-slate-50 dark:hover:bg-slate-800 text-slate-700 dark:text-slate-200 text-xs font-semibold shadow-xs transition-all cursor-pointer"
              title="Toggle table row density"
            >
              {dense ? <Rows3 className="w-3.5 h-3.5" /> : <AlignJustify className="w-3.5 h-3.5" />}
              <span className="hidden sm:inline">{dense ? t('common.compact', 'Compact') : t('common.comfortable', 'Comfortable')}</span>
            </button>
            <button
              type="button"
              onClick={fetchJobs}
              disabled={loading}
              className="inline-flex items-center gap-2 px-3.5 py-2 rounded-xl border border-slate-200/90 dark:border-slate-700 bg-white dark:bg-slate-800/90 hover:bg-slate-50 dark:hover:bg-slate-800 text-slate-700 dark:text-slate-200 text-xs sm:text-sm font-semibold shadow-xs transition-all cursor-pointer"
              title="Refresh job executions list"
            >
              <RotateCcw className={`w-4 h-4 ${loading ? 'animate-spin text-teal-600' : ''}`} />
              <span>{t('common.refresh', 'Refresh')}</span>
            </button>
          </div>
        }
      />

      {/* 2. Compact Filter Bar: Status Chips + Module Chips + Search in one tight container */}
      {resumeBanner && (
        <div
          className={`flex items-center justify-between px-4 py-3 rounded-2xl border text-xs font-medium shadow-2xs ${
            resumeBanner.type === 'error'
              ? 'bg-rose-50 dark:bg-rose-950/40 border-rose-200 dark:border-rose-800 text-rose-800 dark:text-rose-200'
              : 'bg-teal-50 dark:bg-teal-950/40 border-teal-200 dark:border-teal-800 text-teal-800 dark:text-teal-200'
          }`}
        >
          <span>{resumeBanner.text}</span>
          <button
            type="button"
            onClick={() => setResumeBanner(null)}
            className="p-1 rounded-lg hover:bg-black/5 dark:hover:bg-white/10"
          >
            <X className="w-3.5 h-3.5" />
          </button>
        </div>
      )}
      <div className="bg-white dark:bg-[#0e1525] p-3.5 rounded-2xl border border-slate-200/90 dark:border-slate-800 shadow-card space-y-3">
        <div className="flex flex-col md:flex-row md:items-center justify-between gap-2.5">
          {/* Status Filter Chips */}
          <div className="flex items-center gap-1.5 flex-wrap">
            {[
              { id: 'all', label: 'All', count: counts.all },
              { id: 'running', label: 'Running', count: counts.running },
              { id: 'completed', label: 'Completed', count: counts.completed },
              { id: 'failed', label: 'Failed', count: counts.failed },
              { id: 'cancelled', label: 'Cancelled', count: counts.cancelled },
            ].map((tab) => {
              const active = filterStatus === tab.id;
              return (
                <button
                  key={tab.id}
                  type="button"
                  onClick={() => setFilterStatus(tab.id)}
                  className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs font-semibold transition-all focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-teal-500 cursor-pointer ${
                    active
                      ? 'bg-gradient-to-b from-teal-500 to-teal-600 text-white shadow-xs'
                      : 'bg-slate-100/90 dark:bg-slate-800/80 text-slate-600 dark:text-slate-300 hover:bg-slate-200/80 dark:hover:bg-slate-700/80'
                  }`}
                >
                  <span>{tab.label}</span>
                  <span
                    className={`font-sans tabular-nums text-[11px] font-bold px-1.5 py-0.5 rounded-full ${
                      active
                        ? 'bg-white/20 text-white'
                        : 'bg-slate-200/80 dark:bg-slate-700/80 text-slate-700 dark:text-slate-300'
                    }`}
                  >
                    {tab.count}
                  </span>
                </button>
              );
            })}
          </div>

          {/* Search Box */}
          <div className="relative w-full md:w-72">
            <Search className="w-3.5 h-3.5 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
            <input
              type="text"
              placeholder="Search ID, action, module..."
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              className="w-full pl-8 pr-3 py-2 text-xs rounded-xl border border-slate-200/90 dark:border-slate-700/90 bg-slate-50/80 dark:bg-slate-900/70 text-slate-800 dark:text-slate-100 placeholder-slate-400 focus:outline-none focus:ring-2 focus:ring-teal-500/20 focus:border-teal-500 transition-all"
            />
          </div>
        </div>

        {/* Module Filter Chips without 'Filter Module:' label per Section B9 */}
        <div className="flex items-center gap-1.5 flex-wrap pt-2 border-t border-slate-100 dark:border-slate-800/80 text-xs">
          {['', 'system', 'smartcare', 'data-management', 'interop', 'concepts', 'hmis'].map((mod) => (
            <button
              key={mod}
              type="button"
              onClick={() => setFilterModule(mod)}
              className={`px-2.5 py-1 rounded-lg text-xs font-semibold transition-all cursor-pointer ${
                filterModule === mod
                  ? 'bg-teal-50 dark:bg-teal-500/15 text-teal-700 dark:text-teal-300 border border-teal-200/90 dark:border-teal-500/30 shadow-2xs'
                  : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-slate-200 hover:bg-slate-100 dark:hover:bg-slate-800/80 border border-transparent'
              }`}
            >
              {mod === '' ? 'All Modules' : mod}
            </button>
          ))}
        </div>
      </div>

      {/* 3. Jobs Table with Sticky Header */}
      <div className="bg-white dark:bg-[#0e1525] rounded-2xl border border-slate-200/90 dark:border-slate-800 shadow-card overflow-hidden">
        <div className="overflow-x-auto max-h-[620px]">
          <table className="w-full text-left border-collapse text-xs">
            <thead className="sticky top-0 z-10 bg-slate-50/95 dark:bg-slate-900/95 backdrop-blur-sm border-b border-slate-200/90 dark:border-slate-800 text-slate-500 dark:text-slate-400 font-bold uppercase tracking-wider text-[11px]">
              <tr>
                <th className="py-3 px-4">Job ID</th>
                <th className="py-3 px-4">
                  <button type="button" onClick={() => toggleSort('action')} className="inline-flex items-center gap-1 hover:text-slate-900 dark:hover:text-white cursor-pointer">
                    <span>Action / Pipeline</span><ArrowUpDown className="w-3 h-3" />
                  </button>
                </th>
                <th className="py-3 px-4">
                  <button type="button" onClick={() => toggleSort('module')} className="inline-flex items-center gap-1 hover:text-slate-900 dark:hover:text-white cursor-pointer">
                    <span>Module</span><ArrowUpDown className="w-3 h-3" />
                  </button>
                </th>
                <th className="py-3 px-4 text-center">
                  <button type="button" onClick={() => toggleSort('status')} className="inline-flex items-center gap-1 hover:text-slate-900 dark:hover:text-white cursor-pointer">
                    <span>Status</span><ArrowUpDown className="w-3 h-3" />
                  </button>
                </th>
                <th className="py-3 px-4">
                  <button type="button" onClick={() => toggleSort('progress')} className="inline-flex items-center gap-1 hover:text-slate-900 dark:hover:text-white cursor-pointer">
                    <span>Progress</span><ArrowUpDown className="w-3 h-3" />
                  </button>
                </th>
                <th className="py-3 px-4">
                  <button type="button" onClick={() => toggleSort('created_at')} className="inline-flex items-center gap-1 hover:text-slate-900 dark:hover:text-white cursor-pointer">
                    <span>Started</span><ArrowUpDown className="w-3 h-3" />
                  </button>
                </th>
                <th className="py-3 px-4">
                  <button type="button" onClick={() => toggleSort('duration')} className="inline-flex items-center gap-1 hover:text-slate-900 dark:hover:text-white cursor-pointer">
                    <span>Duration</span><ArrowUpDown className="w-3 h-3" />
                  </button>
                </th>
                <th className="py-3 px-4 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 dark:divide-slate-800/80">
              {loading && jobs.length === 0 ? (
                Array.from({ length: 6 }).map((_, idx) => (
                  <tr key={idx}>
                    <td colSpan="8" className="px-4 py-3">
                      <Skeleton variant="text" height={20} />
                    </td>
                  </tr>
                ))
              ) : visibleJobs.length === 0 ? (
                <tr>
                  <td colSpan="8" className="py-12 text-center text-slate-400">
                    No job executions match the current filters.
                  </td>
                </tr>
              ) : (
                visibleJobs.map((j) => {
                  const rowPad = dense ? 'py-2' : 'py-3';
                  const concreteAction =
                    j.action && j.action !== 'general' ? j.action : j.pipeline || `${j.module}_pipeline`;
                  const isFailed = (j.status || '').toLowerCase() === 'failed';
                  const isRunning = (j.status || '').toLowerCase() === 'running';
                  const isCompleted = (j.status || '').toLowerCase() === 'completed';
                  const isCancelled =
                    (j.status || '').toLowerCase() === 'cancelled' ||
                    (j.status || '').toLowerCase() === 'canceled';

                  const progressPct =
                    typeof j.progress === 'number'
                      ? j.progress
                      : isCompleted
                      ? 100
                      : isCancelled
                      ? 100
                      : 0;

                  const fullTime = formatDateTime(j.created_at || j.started_at);
                  const relTime = formatRelativeTime(j.created_at || j.started_at);
                  const duration = formatDuration(j.created_at || j.started_at, j.completed_at);
                  const errorText = j.error_message || j.error || j.status_message;
                  const isErrorExpanded = expandedErrorRow === j.id;

                  return (
                    <React.Fragment key={j.id}>
                      <tr className="hover:bg-slate-50/70 dark:hover:bg-slate-800/40 transition-colors">
                        {/* Job ID: Monospace strictly */}
                        <td className={`${rowPad} px-4 font-mono font-semibold text-slate-700 dark:text-slate-300 select-all`}>
                          {String(j.id).slice(0, 8)}
                        </td>

                        {/* Action / Pipeline Name */}
                        <td className={`${rowPad} px-4 font-semibold text-slate-900 dark:text-slate-100`}>
                          <div>{concreteAction}</div>
                          {(isFailed || isCancelled) && Number(j.checkpoint_summary?.items_done || 0) > 0 && (
                            <div className="mt-0.5 text-[11px] font-medium text-teal-700 dark:text-teal-400">
                              Checkpoint saved: {Number(j.checkpoint_summary.items_done).toLocaleString()} items
                            </div>
                          )}
                          {isFailed && errorText && (
                            <button
                              type="button"
                              onClick={() => setExpandedErrorRow(isErrorExpanded ? null : j.id)}
                              className="mt-0.5 inline-flex items-center gap-1 text-[11px] text-rose-600 dark:text-rose-400 hover:underline font-medium"
                            >
                              <span>View error summary</span>
                              {isErrorExpanded ? <ChevronUp className="w-3 h-3" /> : <ChevronDown className="w-3 h-3" />}
                            </button>
                          )}
                        </td>

                        {/* Module Chip (Normal font) */}
                        <td className={`${rowPad} px-4`}>
                          <span className="px-2.5 py-0.5 rounded-full bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 font-semibold border border-slate-200 dark:border-slate-700 capitalize text-xs">
                            {j.module || 'System'}
                          </span>
                        </td>

                        {/* Status Badge */}
                        <td className={`${rowPad} px-4 text-center`}>
                          <StatusBadge status={j.status} />
                        </td>

                        {/* Progress Bar (Normal font with tabular-nums) */}
                        <td className={`${rowPad} px-4`}>
                          <div className="w-28">
                            {isRunning && (
                              <div className="text-right text-[11px] font-sans tabular-nums font-semibold text-teal-600 dark:text-teal-400 mb-0.5">
                                {progressPct}%
                              </div>
                            )}
                            <div className="h-2 w-full bg-slate-100 dark:bg-slate-800 rounded-full overflow-hidden">
                              <div
                                className={`h-full rounded-full transition-all duration-300 ${
                                  isCompleted
                                    ? 'bg-gradient-to-r from-emerald-500 to-teal-400'
                                    : isRunning
                                    ? 'bg-gradient-to-r from-teal-500 to-cyan-400 imnid-shimmer'
                                    : isFailed
                                    ? 'bg-gradient-to-r from-rose-500 to-rose-400'
                                    : isCancelled
                                    ? 'bg-slate-400 dark:bg-slate-600'
                                    : 'bg-slate-400'
                                }`}
                                style={{ width: `${progressPct}%` }}
                              />
                            </div>
                          </div>
                        </td>

                        {/* Started Time (Normal font with full timestamp tooltip) */}
                        <td className={`${rowPad} px-4 text-slate-600 dark:text-slate-300 font-sans tabular-nums`}>
                          <Tooltip content={`Started at ${fullTime}`}>
                            <span className="cursor-help flex items-center gap-1">
                              <Clock className="w-3.5 h-3.5 text-slate-400" />
                              <span>{relTime}</span>
                            </span>
                          </Tooltip>
                        </td>

                        {/* Duration */}
                        <td className={`${rowPad} px-4 text-slate-600 dark:text-slate-400 font-sans tabular-nums`}>
                          {duration}
                        </td>

                        {/* Row Actions */}
                        <td className={`${rowPad} px-4 text-right space-x-1.5 whitespace-nowrap`}>
                          {(isFailed || isCancelled) && j.can_resume && !isViewer && (
                            <Tooltip
                              content={
                                Number(j.checkpoint_summary?.items_done || 0) > 0
                                  ? `Resume from checkpoint (${Number(j.checkpoint_summary.items_done).toLocaleString()} items saved)`
                                  : 'Resume from where it stopped'
                              }
                            >
                              <button
                                type="button"
                                disabled={resumingJobId === j.id}
                                onClick={() => resumeJob(j)}
                                className="inline-flex items-center gap-1 px-2.5 py-1 text-xs font-semibold text-teal-700 dark:text-teal-300 bg-teal-50 dark:bg-teal-950/40 hover:bg-teal-100 dark:hover:bg-teal-900/60 border border-teal-200 dark:border-teal-800 rounded transition cursor-pointer disabled:opacity-60"
                              >
                                <RotateCw className={`w-3.5 h-3.5 ${resumingJobId === j.id ? 'animate-spin' : ''}`} />
                                <span>{resumingJobId === j.id ? 'Resuming...' : 'Resume'}</span>
                              </button>
                            </Tooltip>
                          )}

                          <button
                            type="button"
                            onClick={() => openLogViewer(j)}
                            className="px-2.5 py-1 text-xs font-semibold text-slate-700 dark:text-slate-200 bg-slate-100 dark:bg-slate-800 hover:bg-slate-200 dark:hover:bg-slate-700 border border-slate-200 dark:border-slate-700 rounded transition cursor-pointer"
                          >
                            Logs
                          </button>

                          {isRunning && !isViewer && (
                            <button
                              type="button"
                              onClick={() => cancelJob(j.id)}
                              className="px-2.5 py-1 text-xs font-semibold text-rose-700 dark:text-rose-300 bg-rose-50 dark:bg-rose-950/40 hover:bg-rose-100 dark:hover:bg-rose-900/60 border border-rose-200 dark:border-rose-800 rounded transition cursor-pointer"
                            >
                              Cancel
                            </button>
                          )}
                        </td>
                      </tr>

                      {/* Expandable Error Summary Drawer */}
                      {isFailed && isErrorExpanded && (
                        <tr className="bg-rose-50/50 dark:bg-rose-950/20">
                          <td colSpan="8" className="p-4 border-t border-rose-100 dark:border-rose-900/60">
                            <div className="flex items-start gap-2.5 text-xs text-rose-700 dark:text-rose-300">
                              <AlertCircle className="w-4 h-4 text-rose-500 flex-shrink-0 mt-0.5" />
                              <div className="space-y-1 min-w-0">
                                <span className="font-bold">Failure Details:</span>
                                <p className="font-mono text-xs bg-white/70 dark:bg-slate-900/80 p-2.5 rounded border border-rose-200 dark:border-rose-900/80 break-all select-all">
                                  {errorText || 'No diagnostic message returned by worker process'}
                                </p>
                              </div>
                            </div>
                          </td>
                        </tr>
                      )}
                    </React.Fragment>
                  );
                })
              )}
            </tbody>
          </table>
        </div>

        {/* Table Footer with Load More / Pagination */}
        <div className="px-5 py-3 border-t border-slate-100 dark:border-slate-800 bg-slate-50/50 dark:bg-slate-900/40 flex flex-col sm:flex-row items-center justify-between gap-3 text-xs">
          <span className="text-slate-500 dark:text-slate-400 font-sans tabular-nums font-medium">
            Showing {visibleJobs.length} of {filteredJobs.length} matching jobs ({jobs.length} total)
          </span>

          {visibleJobs.length < filteredJobs.length && (
            <button
              type="button"
              onClick={() => setPageSize((prev) => prev + 15)}
              className="px-3.5 py-1.5 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-750 font-semibold transition cursor-pointer"
            >
              Load More Executions ({filteredJobs.length - visibleJobs.length} remaining)
            </button>
          )}
        </div>
      </div>

      {/* 4. Streaming Log Modal */}
      {activeJob && (
        <div className="fixed inset-0 bg-slate-950/65 backdrop-blur-sm z-50 flex items-center justify-center p-4">
          <div className="bg-[#0b1220] border border-slate-700/80 rounded-2xl w-full max-w-4xl max-h-[85vh] flex flex-col shadow-dropdown overflow-hidden text-slate-200 animate-in fade-in zoom-in-95 duration-150">
            <div className="h-[2px] w-full bg-gradient-to-r from-teal-500 via-cyan-400 to-emerald-400 shrink-0" />
            {/* Modal Header */}
            <div className="px-6 py-4 bg-slate-950/90 border-b border-slate-800/90 flex items-center justify-between">
              <div className="flex items-center gap-3">
                <div className="w-9 h-9 rounded-xl bg-teal-500/15 border border-teal-500/30 flex items-center justify-center shrink-0">
                  <Terminal className="w-4 h-4 text-teal-400" />
                </div>
                <div>
                  <h3 className="font-bold text-sm text-white">
                    {liveState?.action || activeJob.action}
                  </h3>
                  <p className="text-xs text-slate-400 font-mono">Job ID: {activeJob.id} · Module: {activeJob.module}</p>
                </div>
              </div>

              <div className="flex items-center gap-2">
                {(liveState?.status === 'failed' || liveState?.status === 'canceled' || liveState?.status === 'cancelled') &&
                  (liveState?.can_resume ?? activeJob?.can_resume) &&
                  !isViewer && (
                    <button
                      type="button"
                      disabled={resumingJobId === activeJob.id}
                      onClick={() => resumeJob({ ...activeJob, ...(liveState || {}) })}
                      className="flex items-center gap-1 px-3 py-1 bg-teal-500/20 hover:bg-teal-500/30 text-teal-300 border border-teal-500/40 rounded-lg text-xs font-semibold transition cursor-pointer disabled:opacity-60"
                    >
                      <RotateCw className={`w-3.5 h-3.5 ${resumingJobId === activeJob.id ? 'animate-spin' : ''}`} />
                      <span>{resumingJobId === activeJob.id ? 'Resuming...' : 'Resume from Checkpoint'}</span>
                    </button>
                  )}

                {liveState?.status === 'running' && !isViewer && (
                  <button
                    onClick={() => cancelJob(activeJob.id)}
                    className="flex items-center gap-1 px-3 py-1 bg-rose-500/20 hover:bg-rose-500/30 text-rose-300 border border-rose-500/40 rounded-lg text-xs font-semibold transition"
                  >
                    <StopCircle className="w-3.5 h-3.5" />
                    <span>Cancel</span>
                  </button>
                )}

                <a
                  href={`/api/jobs/${activeJob.id}/logs`}
                  download
                  className="flex items-center gap-1 px-3 py-1 bg-slate-800 hover:bg-slate-700 text-slate-300 border border-slate-700 rounded-lg text-xs font-medium transition"
                >
                  <Download className="w-3.5 h-3.5" />
                  <span>Download</span>
                </a>

                <button
                  onClick={closeLogViewer}
                  className="p-1 text-slate-400 hover:text-white rounded transition"
                >
                  <X className="w-5 h-5" />
                </button>
              </div>
            </div>

            {/* Progress Bar Header */}
            <div className="px-6 py-3 bg-slate-950/50 border-b border-slate-800/80 flex items-center justify-between text-xs">
              <div className="flex items-center gap-2">
                <span className="font-semibold text-slate-400">Status:</span>
                <span className="font-bold uppercase text-teal-400">{liveState?.status || activeJob.status}</span>
                <span className="text-slate-500">·</span>
                <span className="text-slate-300">{liveState?.message || 'Processing...'}</span>
              </div>
              <div className="flex items-center gap-3">
                <div className="w-36 h-2 bg-slate-800 rounded-full overflow-hidden">
                  <div
                    className={`h-full rounded-full transition-all duration-300 ${
                      isStreaming ? 'bg-gradient-to-r from-teal-500 to-cyan-400 imnid-shimmer' : 'bg-gradient-to-r from-emerald-500 to-teal-400'
                    }`}
                    style={{ width: `${liveState?.progress || 0}%` }}
                  ></div>
                </div>
                <span className="font-sans tabular-nums text-teal-400 font-bold">{liveState?.progress || 0}%</span>
              </div>
            </div>

            {/* Enterprise LogViewer (Search, Level Filters, Windowed Rendering, Copy, Download) */}
            <div className="flex-1 min-h-0 flex flex-col">
              <LogViewer
                logs={liveLogs}
                title={`Live Stream — #${String(activeJob.id).slice(0, 8)}`}
                maxHeight="54vh"
                logFileName={`imnid_job_${String(activeJob.id).slice(0, 8)}.log`}
                className="border-0 rounded-none flex-1"
              />
            </div>

            {/* Footer */}
            <div className="px-6 py-2.5 bg-slate-950 border-t border-slate-800/80 text-xs text-slate-500 flex items-center justify-between font-sans">
              <span>Streaming via Server-Sent Events (SSE)</span>
              {isStreaming ? (
                <span className="flex items-center gap-1.5 text-teal-400 font-medium">
                  <span className="w-2 h-2 rounded-full bg-teal-400 animate-pulse"></span>
                  Active Stream
                </span>
              ) : (
                <span className="text-slate-400">Stream Closed</span>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
};

export default JobHistory;
