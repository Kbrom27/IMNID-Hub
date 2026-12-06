import React, { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  Activity,
  ChevronDown,
  ChevronUp,
  ExternalLink,
  RotateCw,
  StopCircle,
  X,
  CheckCircle2,
  AlertCircle,
} from 'lucide-react';
import { useActiveJobs } from '../context/ActiveJobsContext';
import { useAuth } from '../context/AuthContext';
import { useI18n } from '../context/I18nContext';

/**
 * ActiveJobsTray
 * Persistent bottom-right floating background-jobs dock so operators can navigate
 * freely while monitoring running jobs, cancelling, inspecting logs, or resuming
 * interrupted jobs from their saved checkpoint.
 */
const ActiveJobsTray = () => {
  const { runningJobs, recentResumableJobs, isTrayOpen, setIsTrayOpen, cancelJob, resumeJob } = useActiveJobs();
  const { isViewer } = useAuth();
  const { t } = useI18n();
  const navigate = useNavigate();
  const [resumingId, setResumingId] = useState(null);

  const totalAttention = runningJobs.length + recentResumableJobs.length;
  if (!isTrayOpen && runningJobs.length === 0) {
    return null;
  }

  const handleResume = async (job) => {
    setResumingId(job.id);
    try {
      const newId = await resumeJob(job);
      if (newId) {
        navigate(`/jobs?job=${encodeURIComponent(newId)}`);
      }
    } finally {
      setResumingId(null);
    }
  };

  if (!isTrayOpen) {
    return (
      <div className="fixed bottom-4 right-4 z-40">
        <button
          type="button"
          onClick={() => setIsTrayOpen(true)}
          className="flex items-center gap-2.5 px-3.5 py-2.5 rounded-xl bg-slate-900 text-white border border-teal-500/40 shadow-xl hover:bg-slate-800 transition-all cursor-pointer"
          aria-label={t('tray.openActiveJobs', 'Open active background jobs')}
        >
          <span className="relative flex h-2.5 w-2.5">
            <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-teal-400 opacity-75" />
            <span className="relative inline-flex rounded-full h-2.5 w-2.5 bg-teal-400" />
          </span>
          <span className="text-xs font-bold tabular-nums">
            {runningJobs.length} {t('tray.activeJobs', 'Active Job(s)')}
          </span>
          <ChevronUp className="w-4 h-4 text-slate-400" />
        </button>
      </div>
    );
  }

  return (
    <div
      role="region"
      aria-label={t('tray.title', 'Background Operations Tray')}
      className="fixed bottom-4 right-4 z-40 w-[360px] max-w-[calc(100vw-2rem)] bg-white dark:bg-slate-900 rounded-xl border border-slate-200 dark:border-slate-700 shadow-2xl overflow-hidden flex flex-col max-h-[65vh]"
    >
      {/* Header */}
      <div className="px-4 py-2.5 bg-slate-950 text-white flex items-center justify-between border-b border-slate-800">
        <div className="flex items-center gap-2">
          <Activity className={`w-4 h-4 text-teal-400 ${runningJobs.length > 0 ? 'animate-pulse' : ''}`} />
          <span className="text-xs font-bold">{t('tray.title', 'Background Operations')}</span>
          {runningJobs.length > 0 && (
            <span className="text-[10px] font-bold px-1.5 py-0.5 rounded-full bg-teal-500/20 text-teal-300 border border-teal-500/40 tabular-nums">
              {runningJobs.length} {t('tray.running', 'running')}
            </span>
          )}
        </div>
        <div className="flex items-center gap-1">
          <button
            type="button"
            onClick={() => {
              setIsTrayOpen(false);
              navigate('/jobs');
            }}
            className="p-1 text-slate-400 hover:text-teal-300 rounded transition cursor-pointer"
            title={t('tray.openJobMonitor', 'Open full Job Monitor')}
          >
            <ExternalLink className="w-3.5 h-3.5" />
          </button>
          <button
            type="button"
            onClick={() => setIsTrayOpen(false)}
            className="p-1 text-slate-400 hover:text-white rounded transition cursor-pointer"
            aria-label="Minimize background jobs tray"
          >
            {runningJobs.length > 0 ? <ChevronDown className="w-4 h-4" /> : <X className="w-4 h-4" />}
          </button>
        </div>
      </div>

      {/* Body */}
      <div className="overflow-y-auto divide-y divide-slate-100 dark:divide-slate-800 text-xs">
        {totalAttention === 0 ? (
          <div className="py-8 px-4 text-center text-slate-500 dark:text-slate-400 space-y-1.5">
            <CheckCircle2 className="w-6 h-6 text-emerald-500 mx-auto" />
            <p className="font-semibold text-slate-700 dark:text-slate-200">
              {t('tray.allClear', 'All background workers are idle')}
            </p>
            <p className="text-[11px]">
              {t('tray.allClearSub', 'Active syncs, exports, and resumable checkpoints appear here.')}
            </p>
          </div>
        ) : (
          <>
            {runningJobs.map((j) => {
              const pct = Math.max(0, Math.min(100, Number(j.progress || 0)));
              const title = j.action && j.action !== 'general' ? j.action : j.module || 'Background Job';
              return (
                <div key={j.id} className="p-3.5 space-y-2">
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <p className="font-semibold text-slate-900 dark:text-slate-100 truncate">{title}</p>
                      <p className="text-[11px] text-slate-500 dark:text-slate-400 truncate">
                        #{String(j.id).slice(0, 8)} · {j.message || 'Running...'}
                      </p>
                    </div>
                    <span className="font-mono font-bold text-teal-600 dark:text-teal-400 tabular-nums shrink-0">
                      {pct}%
                    </span>
                  </div>
                  <div className="h-1.5 w-full bg-slate-100 dark:bg-slate-800 rounded-full overflow-hidden">
                    <div
                      className="h-full bg-teal-500 transition-all duration-300"
                      style={{ width: `${pct}%` }}
                    />
                  </div>
                  <div className="flex items-center justify-end gap-2">
                    <button
                      type="button"
                      onClick={() => navigate(`/jobs?job=${encodeURIComponent(j.id)}`)}
                      className="text-[11px] font-semibold text-teal-700 dark:text-teal-400 hover:underline cursor-pointer"
                    >
                      {t('tray.inspectLogs', 'Inspect Logs')}
                    </button>
                    {!isViewer && (
                      <button
                        type="button"
                        onClick={() => cancelJob(j.id)}
                        className="inline-flex items-center gap-1 text-[11px] font-semibold text-rose-600 dark:text-rose-400 hover:underline cursor-pointer"
                      >
                        <StopCircle className="w-3 h-3" />
                        <span>{t('common.cancel', 'Cancel')}</span>
                      </button>
                    )}
                  </div>
                </div>
              );
            })}

            {recentResumableJobs.length > 0 && (
              <div className="p-3 bg-slate-50/70 dark:bg-slate-800/30 space-y-2">
                <div className="flex items-center gap-1.5 text-[10px] font-bold uppercase tracking-wider text-slate-500 dark:text-slate-400">
                  <AlertCircle className="w-3.5 h-3.5 text-amber-500" />
                  <span>{t('tray.resumableCheckpoints', 'Resumable Checkpoints')}</span>
                </div>
                {recentResumableJobs.map((j) => {
                  const saved = Number(j.checkpoint_summary?.items_done || 0);
                  const title = j.action && j.action !== 'general' ? j.action : j.module || 'Interrupted Job';
                  return (
                    <div
                      key={j.id}
                      className="flex items-center justify-between gap-2 p-2 rounded-lg bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700"
                    >
                      <div className="min-w-0">
                        <p className="font-semibold text-slate-800 dark:text-slate-200 truncate">{title}</p>
                        <p className="text-[10px] text-slate-500 dark:text-slate-400 truncate">
                          #{String(j.id).slice(0, 8)}
                          {saved > 0 ? ` · ${saved.toLocaleString()} items saved` : ` · ${j.status}`}
                        </p>
                      </div>
                      {!isViewer && (
                        <button
                          type="button"
                          disabled={resumingId === j.id}
                          onClick={() => handleResume(j)}
                          className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md bg-teal-600 hover:bg-teal-700 text-white text-[11px] font-semibold shrink-0 transition cursor-pointer disabled:opacity-60"
                        >
                          <RotateCw className={`w-3 h-3 ${resumingId === j.id ? 'animate-spin' : ''}`} />
                          <span>{t('common.resume', 'Resume')}</span>
                        </button>
                      )}
                    </div>
                  );
                })}
              </div>
            )}
          </>
        )}
      </div>
    </div>
  );
};

export default ActiveJobsTray;
