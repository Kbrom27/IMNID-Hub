import React, { useMemo, useState, useEffect } from 'react';
import { useParams, useSearchParams } from 'react-router-dom';
import {
  BookOpen,
  ChevronLeft,
  ChevronRight,
  FileText,
  Layers,
  Library,
  Printer,
  Search,
  X,
} from 'lucide-react';
import { Badge, Button, Card, CardContent, PageHeader, Select } from '../ui';
import {
  GUIDE_MODULES,
  findGuideModule,
  findGuidePage,
  getAllGuidePages,
  searchGuideContent,
} from '../guide/userGuideData';
import GuidePageArticle from '../components/GuidePageArticle';
import { useI18n } from '../context/I18nContext';

const VIEW_MODES = [
  { id: 'all', label: 'Whole Document', icon: Library },
  { id: 'module', label: 'Selected Module', icon: Layers },
  { id: 'page', label: 'Selected Page', icon: FileText },
];

/**
 * Integrated User Guide Page (/guide)
 * Lets users inspect:
 *   - Whole Document (complete manual across all 9 modules + printable TOC)
 *   - Selected Module (full guide for any chosen module)
 *   - Selected Page (focused guide with step-by-step instructions & field table for any page)
 */
const UserGuidePage = () => {
  const { t } = useI18n();
  const params = useParams();
  const [searchParams, setSearchParams] = useSearchParams();

  const paramModule = params.moduleId || searchParams.get('module') || '';
  const paramPage = params.pageId || searchParams.get('page') || '';
  const paramMode = searchParams.get('mode') || '';

  const initialMode = (() => {
    if (paramMode === 'all' || paramMode === 'module' || paramMode === 'page') return paramMode;
    if (paramPage) return 'page';
    if (paramModule) return 'module';
    return 'all';
  })();

  const [viewMode, setViewMode] = useState(initialMode);
  const [selectedModuleId, setSelectedModuleId] = useState(() => {
    if (paramPage) {
      return findGuidePage(paramPage)?.module?.id || GUIDE_MODULES[0].id;
    }
    return findGuideModule(paramModule)?.id || GUIDE_MODULES[0].id;
  });
  const [selectedPageId, setSelectedPageId] = useState(() => {
    const found = findGuidePage(paramPage);
    if (found) return found.page.id;
    const mod = findGuideModule(paramModule) || GUIDE_MODULES[0];
    return mod.pages?.[0]?.id || '';
  });
  const [searchQuery, setSearchQuery] = useState('');

  // Keep state synced when route/query parameters change via navigation links
  useEffect(() => {
    if (paramPage) {
      const found = findGuidePage(paramPage);
      if (found) {
        setSelectedModuleId(found.module.id);
        setSelectedPageId(found.page.id);
        if (!paramMode || paramMode === 'page') setViewMode('page');
      }
    } else if (paramModule) {
      const mod = findGuideModule(paramModule);
      if (mod) {
        setSelectedModuleId(mod.id);
        setSelectedPageId(mod.pages?.[0]?.id || '');
        if (!paramMode || paramMode === 'module') setViewMode('module');
      }
    } else if (paramMode === 'all' || paramMode === 'module' || paramMode === 'page') {
      setViewMode(paramMode);
    }
  }, [paramModule, paramPage, paramMode]);

  const updateUrl = (nextMode, nextModuleId, nextPageId) => {
    const next = new URLSearchParams();
    next.set('mode', nextMode);
    if (nextMode === 'module' && nextModuleId) next.set('module', nextModuleId);
    if (nextMode === 'page') {
      if (nextModuleId) next.set('module', nextModuleId);
      if (nextPageId) next.set('page', nextPageId);
    }
    setSearchParams(next, { replace: true });
  };

  const handleModeChange = (nextMode) => {
    setViewMode(nextMode);
    updateUrl(nextMode, selectedModuleId, selectedPageId);
  };

  const handleModuleChange = (nextModId) => {
    const mod = findGuideModule(nextModId) || GUIDE_MODULES[0];
    const firstPageId = mod.pages?.[0]?.id || '';
    setSelectedModuleId(mod.id);
    setSelectedPageId(firstPageId);
    updateUrl(viewMode === 'all' ? 'module' : viewMode, mod.id, firstPageId);
    if (viewMode === 'all') setViewMode('module');
  };

  const handlePageChange = (nextPageId) => {
    const found = findGuidePage(nextPageId);
    if (!found) return;
    setSelectedModuleId(found.module.id);
    setSelectedPageId(found.page.id);
    setViewMode('page');
    updateUrl('page', found.module.id, found.page.id);
  };

  const filteredModules = useMemo(() => searchGuideContent(searchQuery), [searchQuery]);
  const allPages = useMemo(() => getAllGuidePages(), []);

  const activeModule = useMemo(
    () => findGuideModule(selectedModuleId) || GUIDE_MODULES[0],
    [selectedModuleId]
  );

  const activePageObj = useMemo(
    () => findGuidePage(selectedPageId) || { module: activeModule, page: activeModule.pages?.[0] },
    [selectedPageId, activeModule]
  );

  const currentPageIndex = useMemo(
    () => allPages.findIndex((p) => p.id === activePageObj?.page?.id),
    [allPages, activePageObj]
  );
  const prevPage = currentPageIndex > 0 ? allPages[currentPageIndex - 1] : null;
  const nextPage =
    currentPageIndex >= 0 && currentPageIndex < allPages.length - 1
      ? allPages[currentPageIndex + 1]
      : null;

  const totalPageCount = allPages.length;
  const filteredPageCount = useMemo(
    () => filteredModules.reduce((acc, m) => acc + (m.pages?.length || 0), 0),
    [filteredModules]
  );

  const jumpToAnchor = (pageId) => {
    if (typeof document === 'undefined') return;
    const el = document.getElementById(`guide-page-${pageId}`);
    if (el && typeof el.scrollIntoView === 'function') {
      el.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }
  };

  return (
    <div className="space-y-6 w-full">
      <PageHeader
        hero
        accent="teal"
        showGuide={false}
        icon={<BookOpen className="w-5 h-5" />}
        title={t('guide.title', 'IMNID Hub User Guide & Field Reference')}
        subtitle="Complete interactive manual explaining workflows, step-by-step usage, and every field across the entire platform."
        breadcrumbs={[
          { label: t('nav.overview', 'Overview'), to: '/' },
          { label: t('nav.userGuide', 'User Guide') },
        ]}
        actions={
          <Button
            type="button"
            variant="secondary"
            size="sm"
            onClick={() => typeof window !== 'undefined' && window.print?.()}
            icon={<Printer className="w-3.5 h-3.5" />}
            className="print:hidden"
          >
            Print / Save PDF
          </Button>
        }
      />

      {/* Mode Switcher + Module/Page Selectors + Search */}
      <Card className="print:hidden">
        <CardContent className="p-4 sm:p-5 space-y-4">
          <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-3">
            {/* 3 View Modes */}
            <div
              role="tablist"
              aria-label="Guide view scope"
              className="inline-flex flex-wrap gap-1.5 p-1 rounded-xl bg-slate-100 dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 w-fit"
            >
              {VIEW_MODES.map(({ id, label, icon: Icon }) => {
                const active = viewMode === id;
                return (
                  <button
                    key={id}
                    type="button"
                    role="tab"
                    aria-selected={active}
                    onClick={() => handleModeChange(id)}
                    className={`inline-flex items-center gap-2 px-3.5 py-2 rounded-lg text-xs font-bold transition-all cursor-pointer ${
                      active
                        ? 'bg-white dark:bg-[#0e1525] text-teal-700 dark:text-teal-300 shadow-xs border border-teal-200/80 dark:border-teal-700/60'
                        : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-slate-200'
                    }`}
                  >
                    <Icon className="w-3.5 h-3.5" />
                    <span>{label}</span>
                  </button>
                );
              })}
            </div>

            {/* Guide Coverage Count & Search Input */}
            <div className="flex flex-col sm:flex-row sm:items-center gap-2.5 flex-1 lg:max-w-md">
              <div className="relative flex-1">
                <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
                <input
                  type="text"
                  aria-label="Search User Guide"
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                  placeholder="Search guide by page, field, or CM code..."
                  className="w-full h-[40px] pl-9 pr-8 rounded-xl border border-slate-200/90 dark:border-slate-700/90 bg-white dark:bg-slate-900 text-xs sm:text-sm text-slate-900 dark:text-slate-100 placeholder:text-slate-400 focus:outline-none focus:ring-4 focus:border-teal-500 focus:ring-teal-500/15 transition-all"
                />
                {searchQuery && (
                  <button
                    type="button"
                    aria-label="Clear guide search"
                    onClick={() => setSearchQuery('')}
                    className="absolute right-2.5 top-1/2 -translate-y-1/2 text-slate-400 hover:text-slate-600 dark:hover:text-slate-200 cursor-pointer"
                  >
                    <X className="w-3.5 h-3.5" />
                  </button>
                )}
              </div>
              <Badge variant="neutral" size="sm" className="shrink-0 self-start sm:self-center">
                {searchQuery
                  ? `${filteredPageCount} of ${totalPageCount} pages`
                  : `${GUIDE_MODULES.length} Modules · ${totalPageCount} Pages`}
              </Badge>
            </div>
          </div>

          {/* Scope Picker Controls for Selected Module / Selected Page */}
          {(viewMode === 'module' || viewMode === 'page') && !searchQuery.trim() && (
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4 pt-3 border-t border-slate-100 dark:border-slate-800 items-start">
              <Select
                id="guide-module-select"
                label="Select Module"
                tooltip="Choose any IMNID Hub functional module to inspect its manual."
                value={activeModule.id}
                onChange={(e) => handleModuleChange(e.target.value)}
                options={GUIDE_MODULES.map((m) => ({
                  value: m.id,
                  label: `${m.number}. ${m.title} (${m.pages.length} pages)`,
                }))}
              />

              {viewMode === 'page' && (
                <Select
                  id="guide-page-select"
                  label="Select Page / Tool Guide"
                  tooltip="Choose the specific page inside the selected module."
                  value={activePageObj?.page?.id || ''}
                  onChange={(e) => handlePageChange(e.target.value)}
                  options={(activeModule.pages || []).map((p) => ({
                    value: p.id,
                    label: p.route ? `${p.title} (${p.route})` : p.title,
                  }))}
                />
              )}
            </div>
          )}
        </CardContent>
      </Card>

      {/* Search Results Override (works seamlessly from any mode when user searches) */}
      {searchQuery.trim() ? (
        <div className="space-y-6">
          {filteredModules.length === 0 ? (
            <Card>
              <CardContent className="p-8 text-center space-y-2">
                <p className="text-sm font-bold text-slate-800 dark:text-slate-100">
                  No matching guide sections found for &quot;{searchQuery}&quot;
                </p>
                <p className="text-xs text-slate-500 dark:text-slate-400">
                  Try searching for a page name (Backup, Delivery Register, Bahmni), field label (Visit Type, Backup Folder), or tool code (CM-18).
                </p>
              </CardContent>
            </Card>
          ) : (
            filteredModules.map((mod) => (
              <section key={mod.id} className="space-y-4">
                <div className="flex flex-wrap items-center justify-between gap-2 px-1">
                  <div>
                    <h2 className="text-base sm:text-lg font-extrabold text-slate-900 dark:text-white">
                      {mod.number}. {mod.title}
                    </h2>
                    <p className="text-xs text-slate-500 dark:text-slate-400">{mod.summary}</p>
                  </div>
                  <Badge variant="info" size="sm">
                    {mod.pages.length} match{mod.pages.length === 1 ? '' : 'es'}
                  </Badge>
                </div>
                <div className="space-y-4">
                  {mod.pages.map((p) => (
                    <GuidePageArticle key={p.id} page={p} module={mod} />
                  ))}
                </div>
              </section>
            ))
          )}
        </div>
      ) : viewMode === 'all' ? (
        /* Mode 1: WHOLE DOCUMENT with Sticky Interactive Table of Contents */
        <div className="grid grid-cols-1 xl:grid-cols-12 gap-6 items-start">
          <aside className="xl:col-span-3 xl:sticky xl:top-20 rounded-2xl border border-slate-200/85 dark:border-slate-800 bg-white dark:bg-[#0e1525] p-4 shadow-card space-y-3 print:hidden max-h-[80vh] overflow-y-auto">
            <div className="flex items-center justify-between border-b border-slate-100 dark:border-slate-800 pb-2.5">
              <span className="text-xs font-extrabold uppercase tracking-wider text-slate-700 dark:text-slate-200">
                Table of Contents
              </span>
              <Badge variant="neutral" size="sm">
                {totalPageCount}
              </Badge>
            </div>
            <nav aria-label="User Guide Table of Contents" className="space-y-3">
              {GUIDE_MODULES.map((mod) => (
                <div key={mod.id} className="space-y-1">
                  <button
                    type="button"
                    onClick={() => jumpToAnchor(mod.pages?.[0]?.id)}
                    className="w-full text-left text-xs font-bold text-slate-800 dark:text-slate-100 hover:text-teal-600 dark:hover:text-teal-300 transition-colors cursor-pointer"
                  >
                    {mod.number}. {mod.title}
                  </button>
                  <ul className="space-y-0.5 pl-2.5 border-l border-slate-200 dark:border-slate-800">
                    {(mod.pages || []).map((p) => (
                      <li key={p.id}>
                        <button
                          type="button"
                          onClick={() => jumpToAnchor(p.id)}
                          className="w-full text-left text-[11px] py-1 px-1.5 rounded-md text-slate-600 dark:text-slate-400 hover:text-teal-700 dark:hover:text-teal-300 hover:bg-teal-50/60 dark:hover:bg-teal-950/30 transition-colors truncate cursor-pointer"
                          title={p.title}
                        >
                          {p.title}
                        </button>
                      </li>
                    ))}
                  </ul>
                </div>
              ))}
            </nav>
          </aside>

          <div className="xl:col-span-9 space-y-8 min-w-0">
            {GUIDE_MODULES.map((mod) => (
              <section key={mod.id} className="space-y-4">
                <div className="rounded-2xl border border-teal-200/70 dark:border-teal-800/60 bg-gradient-to-r from-teal-50/80 via-cyan-50/40 to-transparent dark:from-teal-950/35 dark:via-slate-900/60 px-5 py-4 flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                  <div>
                    <span className="text-[11px] font-bold uppercase tracking-wider text-teal-700 dark:text-teal-300">
                      Module {mod.number} of {GUIDE_MODULES.length}
                    </span>
                    <h2 className="text-lg font-extrabold text-slate-900 dark:text-white tracking-tight">
                      {mod.title}
                    </h2>
                    <p className="text-xs sm:text-sm text-slate-600 dark:text-slate-300 mt-0.5 leading-relaxed">
                      {mod.summary}
                    </p>
                  </div>
                  <Button
                    type="button"
                    variant="secondary"
                    size="sm"
                    onClick={() => handleModuleChange(mod.id)}
                    className="shrink-0 print:hidden"
                  >
                    Focus Module Only
                  </Button>
                </div>

                <div className="space-y-5">
                  {(mod.pages || []).map((p) => (
                    <GuidePageArticle key={p.id} page={p} module={mod} />
                  ))}
                </div>
              </section>
            ))}
          </div>
        </div>
      ) : viewMode === 'module' ? (
        /* Mode 2: SELECTED MODULE */
        <div className="space-y-5">
          <div className="rounded-2xl border border-teal-200/80 dark:border-teal-800/60 bg-gradient-to-r from-teal-50/85 via-cyan-50/35 to-transparent dark:from-teal-950/40 dark:via-slate-900/60 px-5 py-4 space-y-2">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="text-[11px] font-bold uppercase tracking-wider text-teal-700 dark:text-teal-300">
                Module {activeModule.number}: {activeModule.title}
              </span>
              <Badge variant="info" size="sm">
                {activeModule.pages?.length || 0} Page Guides
              </Badge>
            </div>
            <p className="text-xs sm:text-sm text-slate-700 dark:text-slate-200 leading-relaxed">
              {activeModule.summary}
            </p>
            <div className="flex flex-wrap gap-1.5 pt-1 print:hidden">
              {(activeModule.pages || []).map((p) => (
                <button
                  key={p.id}
                  type="button"
                  onClick={() => handlePageChange(p.id)}
                  className="px-2.5 py-1 rounded-lg text-[11px] font-semibold bg-white dark:bg-slate-900 border border-slate-200/90 dark:border-slate-700 text-slate-700 dark:text-slate-200 hover:border-teal-400 hover:text-teal-700 dark:hover:text-teal-300 transition-colors cursor-pointer"
                >
                  {p.title}
                </button>
              ))}
            </div>
          </div>

          <div className="space-y-5">
            {(activeModule.pages || []).map((p) => (
              <GuidePageArticle key={p.id} page={p} module={activeModule} />
            ))}
          </div>
        </div>
      ) : (
        /* Mode 3: SELECTED PAGE */
        <div className="space-y-4">
          <GuidePageArticle page={activePageObj?.page} module={activePageObj?.module} />

          {/* Sequential Page Navigation Footer */}
          <div className="flex flex-wrap items-center justify-between gap-3 pt-1 print:hidden">
            {prevPage ? (
              <Button
                type="button"
                variant="secondary"
                size="sm"
                onClick={() => handlePageChange(prevPage.id)}
                icon={<ChevronLeft className="w-3.5 h-3.5" />}
              >
                Previous: {prevPage.title}
              </Button>
            ) : (
              <span />
            )}
            {nextPage && (
              <Button
                type="button"
                variant="secondary"
                size="sm"
                onClick={() => handlePageChange(nextPage.id)}
                className="ml-auto"
              >
                <span>Next: {nextPage.title}</span>
                <ChevronRight className="w-3.5 h-3.5 ml-1" />
              </Button>
            )}
          </div>
        </div>
      )}
    </div>
  );
};

export default UserGuidePage;
