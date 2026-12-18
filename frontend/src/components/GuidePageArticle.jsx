import React from 'react';
import { useNavigate } from 'react-router-dom';
import {
  BookOpen,
  CheckCircle2,
  ClipboardList,
  ExternalLink,
  Info,
  Layers,
  Lightbulb,
  ListChecks,
  ShieldAlert,
  Sparkles,
} from 'lucide-react';
import { Badge, Button } from '../ui';
import { useAuth } from '../context/AuthContext';
import { canViewModule } from '../utils/permissions';

const REQ_BADGE = {
  Required: 'danger',
  Conditional: 'warning',
  Recommended: 'success',
  Optional: 'neutral',
  Shortcut: 'info',
  Monitor: 'info',
  Preference: 'neutral',
  Help: 'info',
  'Required (Dir)': 'danger',
  'Required (Threshold)': 'danger',
  'Required (Period)': 'danger',
  'Required (Bahmni)': 'danger',
};

/**
 * Reusable rendered manual article for a single IMNID Hub page.
 * Shared across the full /guide manual viewer and the contextual GuideDrawer.
 */
const GuidePageArticle = ({
  page,
  module,
  compact = false,
  onNavigateAway,
  showLivePageButton = true,
  anchorId,
}) => {
  const navigate = useNavigate();
  const auth = useAuth() || {};
  const user = auth.user;

  if (!page) return null;

  const canOpenTarget = (() => {
    if (!page.route || page.route === '/guide' || page.route === '/login') return false;
    if (!module?.moduleKey || !user) return true;
    return typeof auth.canView === 'function'
      ? auth.canView(module.moduleKey)
      : canViewModule(user, module.moduleKey);
  })();

  const handleOpenLivePage = () => {
    if (!page.route) return;
    if (onNavigateAway) onNavigateAway();
    navigate(page.route);
  };

  return (
    <article
      id={anchorId || `guide-page-${page.id}`}
      className={`rounded-2xl border border-slate-200/85 dark:border-slate-800/90 bg-white dark:bg-[#0e1525] shadow-card overflow-hidden ${
        compact ? 'text-xs' : ''
      }`}
    >
      {/* Article Header */}
      <div className="px-5 py-4 sm:px-6 border-b border-slate-100 dark:border-slate-800/80 bg-gradient-to-r from-teal-500/[0.06] via-cyan-500/[0.03] to-transparent flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div className="min-w-0 space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            {module?.title && (
              <span className="text-[11px] font-bold uppercase tracking-wider text-teal-700 dark:text-teal-300">
                Module {module.number}: {module.title}
              </span>
            )}
            {page.badge && (
              <Badge variant="info" size="sm">
                {page.badge}
              </Badge>
            )}
            {page.route && (
              <code className="px-2 py-0.5 rounded-md bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 font-mono text-[11px] border border-slate-200/70 dark:border-slate-700/70">
                {page.route}
              </code>
            )}
          </div>
          <h3 className="text-base sm:text-lg font-extrabold text-slate-900 dark:text-white tracking-tight">
            {page.title}
          </h3>
        </div>

        {showLivePageButton && page.route && page.route !== '/guide' && page.route !== '/login' && (
          <Button
            type="button"
            variant="secondary"
            size="sm"
            disabled={!canOpenTarget}
            onClick={handleOpenLivePage}
            icon={<ExternalLink className="w-3.5 h-3.5" />}
            title={
              canOpenTarget
                ? `Navigate directly to ${page.title}`
                : 'Your role does not currently have View access to this module'
            }
            className="shrink-0 print:hidden"
          >
            {canOpenTarget ? 'Open Live Page' : 'Access Restricted'}
          </Button>
        )}
      </div>

      <div className="p-5 sm:p-6 space-y-5">
        {/* Permission note if present */}
        {page.permissionNote && (
          <div className="flex items-start gap-2.5 px-3.5 py-2.5 rounded-xl bg-amber-50/75 dark:bg-amber-950/30 border border-amber-200/80 dark:border-amber-800/60 text-xs text-amber-900 dark:text-amber-200">
            <ShieldAlert className="w-4 h-4 text-amber-600 dark:text-amber-400 shrink-0 mt-0.5" />
            <span>
              <strong className="font-semibold">Access Rule:</strong> {page.permissionNote}
            </span>
          </div>
        )}

        {/* Purpose */}
        <div className="rounded-xl bg-slate-50/80 dark:bg-slate-900/50 border border-slate-200/70 dark:border-slate-800 px-4 py-3 space-y-1">
          <div className="flex items-center gap-1.5 text-[11px] font-bold uppercase tracking-wider text-slate-500 dark:text-slate-400">
            <BookOpen className="w-3.5 h-3.5 text-teal-600 dark:text-teal-400" />
            <span>What This Page Does</span>
          </div>
          <p className="text-xs sm:text-sm text-slate-700 dark:text-slate-200 leading-relaxed">
            {page.purpose}
          </p>
        </div>

        {/* Prerequisites */}
        {Array.isArray(page.prerequisites) && page.prerequisites.length > 0 && (
          <div className="space-y-2">
            <h4 className="flex items-center gap-1.5 text-xs font-bold uppercase tracking-wider text-slate-600 dark:text-slate-300">
              <CheckCircle2 className="w-3.5 h-3.5 text-emerald-600 dark:text-emerald-400" />
              <span>Before You Start (Prerequisites)</span>
            </h4>
            <ul className="space-y-1.5 pl-1">
              {page.prerequisites.map((req, idx) => (
                <li
                  key={idx}
                  className="flex items-start gap-2 text-xs sm:text-[13px] text-slate-600 dark:text-slate-300 leading-relaxed"
                >
                  <span className="w-1.5 h-1.5 rounded-full bg-emerald-500 mt-1.5 shrink-0" />
                  <span>{req}</span>
                </li>
              ))}
            </ul>
          </div>
        )}

        {/* Step-by-Step Instructions */}
        {Array.isArray(page.steps) && page.steps.length > 0 && (
          <div className="space-y-2.5">
            <h4 className="flex items-center gap-1.5 text-xs font-bold uppercase tracking-wider text-slate-600 dark:text-slate-300">
              <ListChecks className="w-3.5 h-3.5 text-teal-600 dark:text-teal-400" />
              <span>How to Use (Step-by-Step)</span>
            </h4>
            <ol className="space-y-2">
              {page.steps.map((stepText, idx) => (
                <li
                  key={idx}
                  className="flex items-start gap-3 p-3 rounded-xl border border-slate-200/75 dark:border-slate-800 bg-slate-50/40 dark:bg-slate-900/35"
                >
                  <span className="inline-flex items-center justify-center w-5 h-5 rounded-md bg-teal-600 text-white text-[11px] font-bold shrink-0 mt-0.5">
                    {idx + 1}
                  </span>
                  <span className="text-xs sm:text-[13px] text-slate-700 dark:text-slate-200 leading-relaxed">
                    {stepText}
                  </span>
                </li>
              ))}
            </ol>
          </div>
        )}

        {/* Sub-Sections (Tabs, Pipeline Parts, CM-01..CM-18 Suites, etc.) */}
        {Array.isArray(page.subSections) && page.subSections.length > 0 && (
          <div className="space-y-3">
            <h4 className="flex items-center gap-1.5 text-xs font-bold uppercase tracking-wider text-slate-600 dark:text-slate-300">
              <Layers className="w-3.5 h-3.5 text-violet-600 dark:text-violet-400" />
              <span>Tabs, Workflows &amp; Tool Reference</span>
            </h4>
            <div className={`grid grid-cols-1 ${!compact && page.subSections.length > 1 ? 'lg:grid-cols-2' : ''} gap-3`}>
              {page.subSections.map((sub) => (
                <div
                  key={sub.id}
                  className="p-3.5 rounded-xl border border-slate-200/80 dark:border-slate-800 bg-slate-50/55 dark:bg-slate-900/40 space-y-2"
                >
                  <div className="text-xs font-bold text-slate-900 dark:text-slate-100">
                    {sub.title}
                  </div>
                  <ul className="space-y-1.5">
                    {(sub.items || []).map((item, idx) => (
                      <li
                        key={idx}
                        className="flex items-start gap-2 text-xs text-slate-600 dark:text-slate-300 leading-relaxed"
                      >
                        <span className="w-1.5 h-1.5 rounded-full bg-teal-500 mt-1.5 shrink-0" />
                        <span>{item}</span>
                      </li>
                    ))}
                  </ul>
                </div>
              ))}
            </div>
          </div>
        )}

        {/* Field-by-Field Table */}
        {Array.isArray(page.fields) && page.fields.length > 0 && (
          <div className="space-y-2.5">
            <h4 className="flex items-center gap-1.5 text-xs font-bold uppercase tracking-wider text-slate-600 dark:text-slate-300">
              <ClipboardList className="w-3.5 h-3.5 text-blue-600 dark:text-blue-400" />
              <span>Field-by-Field Reference (What to Fill)</span>
            </h4>
            <div className="rounded-xl border border-slate-200/90 dark:border-slate-800 overflow-x-auto">
              <table className="w-full text-left border-collapse text-xs">
                <thead>
                  <tr className="bg-slate-100/80 dark:bg-slate-800/80 border-b border-slate-200 dark:border-slate-700 text-[10px] uppercase tracking-wider text-slate-500 dark:text-slate-400">
                    {!compact && <th className="py-2.5 px-3 font-bold">Section</th>}
                    <th className="py-2.5 px-3 font-bold">Field Name</th>
                    <th className="py-2.5 px-3 font-bold">Status</th>
                    <th className="py-2.5 px-3 font-bold">What to Fill &amp; Meaning</th>
                    {!compact && <th className="py-2.5 px-3 font-bold">Example</th>}
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-slate-800/80">
                  {page.fields.map((field, idx) => (
                    <tr
                      key={`${field.name}-${idx}`}
                      className="hover:bg-slate-50/70 dark:hover:bg-slate-900/40 align-top"
                    >
                      {!compact && (
                        <td className="py-2.5 px-3 text-[11px] font-medium text-slate-500 dark:text-slate-400 whitespace-nowrap">
                          {field.section || 'General'}
                        </td>
                      )}
                      <td className="py-2.5 px-3 font-semibold text-slate-900 dark:text-slate-100 min-w-[140px]">
                        <div>{field.name}</div>
                        {compact && field.section && (
                          <div className="text-[10px] font-normal text-slate-400 mt-0.5">
                            {field.section}
                          </div>
                        )}
                      </td>
                      <td className="py-2.5 px-3 whitespace-nowrap">
                        <Badge variant={REQ_BADGE[field.requirement] || 'neutral'} size="sm">
                          {field.requirement || 'Optional'}
                        </Badge>
                      </td>
                      <td className="py-2.5 px-3 text-slate-600 dark:text-slate-300 leading-relaxed min-w-[200px]">
                        <div>{field.whatToFill}</div>
                        {compact && field.example && (
                          <div className="mt-1 text-[11px] text-slate-500 dark:text-slate-400">
                            Example:{' '}
                            <code className="font-mono text-teal-700 dark:text-teal-300 bg-teal-50/60 dark:bg-teal-950/40 px-1.5 py-0.5 rounded">
                              {field.example}
                            </code>
                          </div>
                        )}
                      </td>
                      {!compact && (
                        <td className="py-2.5 px-3 font-mono text-[11px] text-teal-700 dark:text-teal-300 min-w-[140px]">
                          {field.example || '—'}
                        </td>
                      )}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}

        {/* Expected Outputs + Tips */}
        {((Array.isArray(page.outputs) && page.outputs.length > 0) ||
          (Array.isArray(page.tips) && page.tips.length > 0)) && (
          <div className={`grid grid-cols-1 ${compact ? '' : 'md:grid-cols-2'} gap-3`}>
            {Array.isArray(page.outputs) && page.outputs.length > 0 && (
              <div className="p-3.5 rounded-xl bg-emerald-50/50 dark:bg-emerald-950/20 border border-emerald-200/75 dark:border-emerald-800/50 space-y-1.5">
                <div className="flex items-center gap-1.5 text-[11px] font-bold uppercase tracking-wider text-emerald-800 dark:text-emerald-300">
                  <Sparkles className="w-3.5 h-3.5" />
                  <span>Expected Output &amp; Result</span>
                </div>
                <ul className="space-y-1">
                  {page.outputs.map((out, idx) => (
                    <li
                      key={idx}
                      className="text-xs text-emerald-950 dark:text-emerald-100 leading-relaxed flex items-start gap-2"
                    >
                      <Info className="w-3.5 h-3.5 text-emerald-600 dark:text-emerald-400 shrink-0 mt-0.5" />
                      <span>{out}</span>
                    </li>
                  ))}
                </ul>
              </div>
            )}

            {Array.isArray(page.tips) && page.tips.length > 0 && (
              <div className="p-3.5 rounded-xl bg-sky-50/55 dark:bg-sky-950/20 border border-sky-200/75 dark:border-sky-800/50 space-y-1.5">
                <div className="flex items-center gap-1.5 text-[11px] font-bold uppercase tracking-wider text-sky-800 dark:text-sky-300">
                  <Lightbulb className="w-3.5 h-3.5" />
                  <span>Operational Tips &amp; Rules</span>
                </div>
                <ul className="space-y-1">
                  {page.tips.map((tip, idx) => (
                    <li
                      key={idx}
                      className="text-xs text-sky-950 dark:text-sky-100 leading-relaxed flex items-start gap-2"
                    >
                      <span className="w-1.5 h-1.5 rounded-full bg-sky-500 mt-1.5 shrink-0" />
                      <span>{tip}</span>
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        )}
      </div>
    </article>
  );
};

export default GuidePageArticle;
