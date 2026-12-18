import React, { useEffect, useMemo, useState } from 'react';
import { createPortal } from 'react-dom';
import { useLocation, useNavigate } from 'react-router-dom';
import { BookOpen, Layers, Library, X } from 'lucide-react';
import { Badge, Button, Select } from '../ui';
import {
  GUIDE_MODULES,
  findGuideByRoute,
  findGuideModule,
  findGuidePage,
} from '../guide/userGuideData';
import GuidePageArticle from './GuidePageArticle';
import { useNavigationGuard } from '../context/NavigationGuardContext';

/**
 * Contextual Slide-Over User Guide Drawer
 * Triggered from any page's "How to Use" header button, Topbar, or Command Palette
 * via custom event `imnid:open-guide`. Displays instructions & fields for the current page
 * side-by-side without discarding unsaved form edits, with 1-click links to Selected Page,
 * Whole Module, or Whole Document view inside `/guide`.
 */
const GuideDrawer = () => {
  const location = useLocation();
  const navigate = useNavigate();
  const { confirmNavigation } = useNavigationGuard();

  const [isOpen, setIsOpen] = useState(false);
  const [selectedPageId, setSelectedPageId] = useState('');

  useEffect(() => {
    const onOpenGuide = (e) => {
      const detail = e?.detail || {};
      if (detail.pageId) {
        setSelectedPageId(detail.pageId);
      } else {
        const matched = findGuideByRoute(
          detail.pathname ?? location.pathname,
          detail.search ?? location.search
        );
        setSelectedPageId(matched?.page?.id || '');
      }
      setIsOpen(true);
    };

    window.addEventListener('imnid:open-guide', onOpenGuide);
    return () => window.removeEventListener('imnid:open-guide', onOpenGuide);
  }, [location.pathname, location.search]);

  useEffect(() => {
    if (!isOpen) return undefined;
    const onKeyDown = (e) => {
      if (e.key === 'Escape') {
        setIsOpen(false);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [isOpen]);

  const resolved = useMemo(() => {
    if (selectedPageId) {
      const byId = findGuidePage(selectedPageId);
      if (byId) return byId;
    }
    return findGuideByRoute(location.pathname, location.search);
  }, [selectedPageId, location.pathname, location.search]);

  const activeModule = resolved?.module || GUIDE_MODULES[0];
  const activePage = resolved?.page || activeModule?.pages?.[0];

  const openFullGuide = (url) => {
    confirmNavigation(() => {
      setIsOpen(false);
      navigate(url);
    });
  };

  if (!isOpen || !activePage || typeof document === 'undefined') return null;

  const sameModulePages = activeModule?.pages || [];

  return createPortal(
    <div
      role="dialog"
      aria-modal="true"
      aria-label={`How to Use: ${activePage.title}`}
      className="fixed inset-0 z-50 flex justify-end"
    >
      {/* Backdrop */}
      <div
        onClick={() => setIsOpen(false)}
        className="fixed inset-0 bg-slate-950/60 backdrop-blur-xs transition-opacity animate-in fade-in duration-150"
        aria-hidden="true"
      />

      {/* Slide-over Panel */}
      <div className="relative z-10 w-full max-w-2xl h-full bg-slate-50 dark:bg-[#090f1d] border-l border-slate-200 dark:border-slate-800 shadow-2xl flex flex-col animate-in slide-in-from-right duration-200">
        <div
          aria-hidden="true"
          className="h-[3px] w-full bg-gradient-to-r from-teal-400 via-cyan-400 to-emerald-400 shrink-0"
        />

        {/* Header */}
        <div className="px-5 py-4 bg-white dark:bg-[#0e1525] border-b border-slate-200/85 dark:border-slate-800 space-y-3 shrink-0">
          <div className="flex items-start justify-between gap-3">
            <div className="min-w-0 space-y-1">
              <div className="flex flex-wrap items-center gap-2">
                <span className="inline-flex items-center gap-1.5 text-[11px] font-bold uppercase tracking-wider text-teal-700 dark:text-teal-300">
                  <BookOpen className="w-3.5 h-3.5" />
                  Integrated User Guide
                </span>
                <Badge variant="info" size="sm">
                  Module {activeModule.number}: {activeModule.title}
                </Badge>
              </div>
              <h2 className="text-base sm:text-lg font-extrabold text-slate-900 dark:text-white tracking-tight truncate">
                {activePage.title}
              </h2>
            </div>

            <button
              type="button"
              onClick={() => setIsOpen(false)}
              aria-label="Close page guide"
              className="p-1.5 rounded-xl text-slate-400 hover:text-slate-700 dark:hover:text-slate-200 hover:bg-slate-100 dark:hover:bg-slate-800 transition-colors cursor-pointer shrink-0"
            >
              <X className="w-5 h-5" />
            </button>
          </div>

          {/* Switch Scope / Open Full Manual Toolbar */}
          <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
            <div className="flex flex-wrap items-center gap-1.5">
              <Button
                type="button"
                size="sm"
                variant="secondary"
                icon={<Library className="w-3.5 h-3.5 text-teal-600 dark:text-teal-400" />}
                onClick={() => openFullGuide('/guide?mode=all')}
              >
                Whole Document
              </Button>
              <Button
                type="button"
                size="sm"
                variant="secondary"
                icon={<Layers className="w-3.5 h-3.5 text-teal-600 dark:text-teal-400" />}
                onClick={() =>
                  openFullGuide(`/guide?mode=module&module=${encodeURIComponent(activeModule.id)}`)
                }
              >
                Whole Module
              </Button>
              <Button
                type="button"
                size="sm"
                variant="ghost"
                onClick={() =>
                  openFullGuide(
                    `/guide?mode=page&module=${encodeURIComponent(activeModule.id)}&page=${encodeURIComponent(activePage.id)}`
                  )
                }
              >
                Expand Full View
              </Button>
            </div>

            {sameModulePages.length > 1 && (
              <div className="w-full sm:w-56">
                <Select
                  id="guide-drawer-page-switch"
                  aria-label="Switch page within module"
                  value={activePage.id}
                  onChange={(e) => setSelectedPageId(e.target.value)}
                  options={sameModulePages.map((p) => ({
                    value: p.id,
                    label: p.title,
                  }))}
                />
              </div>
            )}
          </div>
        </div>

        {/* Body */}
        <div className="flex-1 overflow-y-auto p-4 sm:p-5">
          <GuidePageArticle
            page={activePage}
            module={findGuideModule(activeModule.id) || activeModule}
            compact
            showLivePageButton={
              activePage.route &&
              `${location.pathname}${location.search || ''}` !== activePage.route
            }
            onNavigateAway={() => setIsOpen(false)}
          />
        </div>
      </div>
    </div>,
    document.body
  );
};

export default GuideDrawer;
