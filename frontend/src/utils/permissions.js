/**
 * Canonical IMNID Hub Module Permission Catalog & RBAC Helpers.
 * Mirrors backend/core/permissions.py so UI navigation, route guards,
 * read-only mode, and backend API enforcement stay 100% synchronized.
 */

export const MODULE_DEFINITIONS = [
  {
    key: 'dashboard',
    label: 'Dashboard & Telemetry',
    shortLabel: 'Dashboard',
    path: '/',
    accent: 'teal',
    viewSummary: 'View KPIs, daily sync trends, and server status',
    editSummary: 'Run live server endpoint tests and export telemetry',
  },
  {
    key: 'jobs',
    label: 'Job Monitor & History',
    shortLabel: 'Jobs',
    path: '/jobs',
    accent: 'teal',
    viewSummary: 'Inspect running and past job logs & checkpoints',
    editSummary: 'Cancel, resume, or manage background jobs',
  },
  {
    key: 'data_management',
    label: 'Data Management & Syncing',
    shortLabel: 'Data Mgmt',
    path: '/data-management',
    accent: 'blue',
    viewSummary: 'Inspect exports, data dictionaries, and DHIS2 schedules',
    editSummary: 'Run DHIS2 syncs, NCF→NID, REDCap sync, imports & schedules',
  },
  {
    key: 'interop',
    label: 'EMR–DHIS2 Pipelines',
    shortLabel: 'Interop',
    path: '/interop',
    accent: 'teal',
    viewSummary: 'Inspect OpenMRS 3 / Bahmni pipelines, schedules & mediator',
    editSummary: 'Export, transform, sync EMR records & configure schedules',
  },
  {
    key: 'hmis',
    label: 'HMIS Reporting & Registers',
    shortLabel: 'HMIS',
    path: '/hmis',
    accent: 'emerald',
    viewSummary: 'Preview and download existing RMH/NCH reports & registers',
    editSummary: 'Generate new 01.2 RMH, 04.2 NCH, NICU & Delivery workbooks',
  },
  {
    key: 'concepts',
    label: 'Concepts & Forms Tools',
    shortLabel: 'Concepts',
    path: '/concepts',
    accent: 'violet',
    viewSummary: 'Inspect OpenMRS 3.x and Legacy 2.1 form & concept tools',
    editSummary: 'Import/export concepts, build forms & deploy via SSH',
  },
  {
    key: 'smartcare',
    label: 'SmartCare to OpenMRS 3',
    shortLabel: 'SmartCare',
    path: '/smartcare',
    accent: 'amber',
    viewSummary: 'View migration workspace and past migration status',
    editSummary: 'Upload SmartCare extracts and execute migration runs',
  },
  {
    key: 'server_management',
    label: 'Server Management & Backups',
    shortLabel: 'Server Mgmt',
    path: '/server-management',
    accent: 'sky',
    viewSummary: 'Inspect OpenMRS 3 container health, backup files & schedules',
    editSummary: 'Run & schedule automated OpenMRS 3 database backups (local or SSH)',
  },
  {
    key: 'settings',
    label: 'Settings & Server Vault',
    shortLabel: 'Settings',
    path: '/settings',
    accent: 'slate',
    viewSummary: 'View configured server endpoints (non-secret)',
    editSummary: 'Modify server connections & credentials (Users remain Admin-only)',
  },
];

export const MODULE_KEYS = MODULE_DEFINITIONS.map((m) => m.key);

export const ACCESS_LEVELS = ['none', 'view', 'edit'];

const LEVEL_RANK = { none: 0, view: 1, edit: 2 };

export const ROLE_PRESETS = [
  {
    id: 'data_sync_officer',
    label: 'Data Sync Officer',
    description: 'View Dashboard & Jobs · Edit/Sync Data Management & EMR–DHIS2 Pipelines',
    role: 'custom',
    permissions: {
      dashboard: 'view',
      jobs: 'view',
      smartcare: 'none',
      data_management: 'edit',
      interop: 'edit',
      concepts: 'none',
      hmis: 'view',
      server_management: 'none',
      settings: 'none',
    },
  },
  {
    id: 'hmis_officer',
    label: 'HMIS / M&E Officer',
    description: 'View Dashboard · Generate & Export HMIS Reports & Inpatient Registers',
    role: 'custom',
    permissions: {
      dashboard: 'view',
      jobs: 'view',
      smartcare: 'none',
      data_management: 'view',
      interop: 'none',
      concepts: 'none',
      hmis: 'edit',
      server_management: 'none',
      settings: 'none',
    },
  },
  {
    id: 'concepts_engineer',
    label: 'Forms & Concepts Engineer',
    description: 'View Dashboard & Interop · Full access to OpenMRS 3.x & Legacy 2.1 Tools',
    role: 'custom',
    permissions: {
      dashboard: 'view',
      jobs: 'edit',
      smartcare: 'none',
      data_management: 'none',
      interop: 'view',
      concepts: 'edit',
      hmis: 'none',
      server_management: 'none',
      settings: 'none',
    },
  },
  {
    id: 'full_operator',
    label: 'Full Operator',
    description: 'Run syncs, reports, imports, concepts & backups across all operational modules',
    role: 'operator',
    permissions: {
      dashboard: 'edit',
      jobs: 'edit',
      smartcare: 'edit',
      data_management: 'edit',
      interop: 'edit',
      concepts: 'edit',
      hmis: 'edit',
      server_management: 'edit',
      settings: 'view',
    },
  },
  {
    id: 'readonly_viewer',
    label: 'Read-Only Viewer',
    description: 'View-only monitoring across Dashboard, Jobs, Data, Interop, HMIS & Server Management',
    role: 'viewer',
    permissions: {
      dashboard: 'view',
      jobs: 'view',
      smartcare: 'view',
      data_management: 'view',
      interop: 'view',
      concepts: 'view',
      hmis: 'view',
      server_management: 'view',
      settings: 'none',
    },
  },
];

export function defaultModulePermissions(role = 'viewer') {
  const clean = String(role || 'viewer').trim().toLowerCase();
  if (clean === 'admin') {
    return Object.fromEntries(MODULE_KEYS.map((k) => [k, 'edit']));
  }
  if (clean === 'operator') {
    return Object.fromEntries(MODULE_KEYS.map((k) => [k, k === 'settings' ? 'view' : 'edit']));
  }
  if (clean === 'custom') {
    return {
      dashboard: 'view',
      jobs: 'view',
      smartcare: 'none',
      data_management: 'none',
      interop: 'none',
      concepts: 'none',
      hmis: 'none',
      server_management: 'none',
      settings: 'none',
    };
  }
  return Object.fromEntries(MODULE_KEYS.map((k) => [k, k === 'settings' ? 'none' : 'view']));
}

export function resolveUserPermissions(user) {
  if (!user) {
    return Object.fromEntries(MODULE_KEYS.map((k) => [k, 'none']));
  }
  const role = String(user.role || 'viewer').trim().toLowerCase();
  if (role === 'admin') {
    return Object.fromEntries(MODULE_KEYS.map((k) => [k, 'edit']));
  }
  const raw = user.module_permissions;
  if (raw && typeof raw === 'object' && Object.keys(raw).length > 0) {
    const out = {};
    for (const k of MODULE_KEYS) {
      const val = String(raw[k] || 'none').trim().toLowerCase();
      out[k] = ACCESS_LEVELS.includes(val) ? val : 'none';
    }
    return out;
  }
  return defaultModulePermissions(role);
}

export function getModuleAccess(user, moduleKey) {
  if (!moduleKey) return 'none';
  const perms = resolveUserPermissions(user);
  return perms[moduleKey] || 'none';
}

export function canViewModule(user, moduleKey) {
  return (LEVEL_RANK[getModuleAccess(user, moduleKey)] || 0) >= 1;
}

export function canEditModule(user, moduleKey) {
  return (LEVEL_RANK[getModuleAccess(user, moduleKey)] || 0) >= 2;
}

export function getModuleForPath(pathname = '/') {
  const p = String(pathname || '/').split('?')[0];
  if (p === '/' || p === '') return 'dashboard';
  if (p.startsWith('/jobs')) return 'jobs';
  if (p.startsWith('/smartcare')) return 'smartcare';
  if (p.startsWith('/data-management')) return 'data_management';
  if (p.startsWith('/interop')) return 'interop';
  if (p.startsWith('/concepts')) return 'concepts';
  if (p.startsWith('/hmis')) return 'hmis';
  if (p.startsWith('/server-management')) return 'server_management';
  if (p.startsWith('/settings')) return 'settings';
  return null;
}

export function getFirstAccessiblePath(user) {
  for (const mod of MODULE_DEFINITIONS) {
    if (canViewModule(user, mod.key)) {
      return mod.path;
    }
  }
  return null;
}

export function getModuleLabel(moduleKey) {
  return MODULE_DEFINITIONS.find((m) => m.key === moduleKey)?.label || moduleKey;
}
