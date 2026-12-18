import {
  GETTING_STARTED_MODULE,
  OVERVIEW_MODULE,
  SMARTCARE_MODULE,
  SERVER_MANAGEMENT_MODULE,
  SETTINGS_MODULE,
} from './generalModules';
import { DATA_MANAGEMENT_MODULE } from './dataManagementModules';
import { INTEROP_MODULE, CONCEPTS_MODULE } from './interopAndConceptsModules';
import { HMIS_MODULE } from './hmisModules';

/**
 * Canonical ordered modules list for the integrated IMNID Hub User Guide.
 * Users can browse:
 *   1. Whole Document (all modules sequentially)
 *   2. Selected Module (any one of the 9 modules)
 *   3. Selected Page (any page/feature across the platform, including contextual "How to Use")
 */
export const GUIDE_MODULES = [
  GETTING_STARTED_MODULE,
  OVERVIEW_MODULE,
  SMARTCARE_MODULE,
  DATA_MANAGEMENT_MODULE,
  INTEROP_MODULE,
  CONCEPTS_MODULE,
  HMIS_MODULE,
  SERVER_MANAGEMENT_MODULE,
  SETTINGS_MODULE,
];

export function getAllGuidePages() {
  const result = [];
  for (const mod of GUIDE_MODULES) {
    for (const page of mod.pages || []) {
      result.push({ ...page, module: mod });
    }
  }
  return result;
}

export function findGuideModule(moduleId) {
  if (!moduleId) return null;
  return GUIDE_MODULES.find((m) => m.id === moduleId) || null;
}

export function findGuidePage(pageId) {
  if (!pageId) return null;
  for (const mod of GUIDE_MODULES) {
    const found = (mod.pages || []).find((p) => p.id === pageId);
    if (found) return { module: mod, page: found };
  }
  return null;
}

/**
 * Match the user's current React Router location (pathname + search)
 * to the most specific guide page so clicking "How to Use" on any screen
 * opens that exact page's manual automatically.
 */
export function findGuideByRoute(pathname = '/', search = '') {
  const normPath = String(pathname || '/').replace(/\/+$/, '') || '/';
  const normSearch = String(search || '');
  const fullRoute = normSearch ? `${normPath}${normSearch}` : normPath;
  const all = getAllGuidePages();

  // 1. Exact route+query match first (e.g. /settings?tab=users, /settings?tab=audit)
  for (const entry of all) {
    const candidates = [entry.route, ...(entry.matchRoutes || [])].filter(Boolean);
    if (normSearch && candidates.some((c) => c === fullRoute)) {
      return { module: entry.module, page: entry };
    }
  }

  // 2. Exact pathname match
  for (const entry of all) {
    const candidates = [entry.route, ...(entry.matchRoutes || [])].filter(Boolean);
    if (candidates.some((c) => c === normPath)) {
      return { module: entry.module, page: entry };
    }
  }

  // 3. Longest prefix fallback (excluding '/')
  let best = null;
  let bestLen = -1;
  for (const entry of all) {
    const candidates = [entry.route, ...(entry.matchRoutes || [])].filter((c) => c && c !== '/');
    for (const cand of candidates) {
      const base = cand.split('?')[0];
      if (normPath.startsWith(base) && base.length > bestLen) {
        best = { module: entry.module, page: entry };
        bestLen = base.length;
      }
    }
  }

  return best || { module: GETTING_STARTED_MODULE, page: GETTING_STARTED_MODULE.pages[0] };
}

/**
 * Full-text client-side search across modules, pages, steps, fields, and sub-sections.
 */
export function searchGuideContent(query = '') {
  const q = String(query || '').trim().toLowerCase();
  if (!q) return GUIDE_MODULES;

  return GUIDE_MODULES.map((mod) => {
    const modMatches =
      mod.title.toLowerCase().includes(q) || mod.summary.toLowerCase().includes(q);
    const matchingPages = (mod.pages || []).filter((page) => {
      if (modMatches) return true;
      const haystacks = [
        page.title,
        page.purpose,
        page.badge,
        page.route,
        ...(page.prerequisites || []),
        ...(page.steps || []),
        ...(page.outputs || []),
        ...(page.tips || []),
        ...(page.fields || []).flatMap((f) => [f.name, f.section, f.whatToFill, f.example]),
        ...(page.subSections || []).flatMap((s) => [s.title, ...(s.items || [])]),
      ];
      return haystacks.some((h) => String(h || '').toLowerCase().includes(q));
    });
    return { ...mod, pages: matchingPages };
  }).filter((mod) => mod.pages.length > 0);
}
