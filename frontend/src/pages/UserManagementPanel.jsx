import React, { useState, useEffect, useCallback, useMemo } from 'react';
import {
  Users,
  UserPlus,
  Shield,
  ShieldCheck,
  Trash2,
  Edit2,
  RefreshCw,
  Building2,
  Search,
  X,
  Plus,
  ArrowUpDown,
  Eye,
  Pencil,
  Ban,
  Sparkles,
  LayoutDashboard,
  History,
  Database,
  ArrowLeftRight,
  FileSpreadsheet,
  Boxes,
  Zap,
  Settings,
} from 'lucide-react';
import { Button, Badge, Modal, TextInput, Select, Checkbox, Skeleton } from '../ui';
import { useAuth } from '../context/AuthContext';
import { useToast } from '../ui/ToastProvider';
import { useI18n } from '../context/I18nContext';
import {
  MODULE_DEFINITIONS,
  ROLE_PRESETS,
  defaultModulePermissions,
  resolveUserPermissions,
} from '../utils/permissions';

const ROLE_OPTIONS = [
  { value: 'admin', label: 'Administrator (Full System & User RBAC)' },
  { value: 'operator', label: 'Full Operator (Edit All Operational Modules)' },
  { value: 'custom', label: 'Custom Module Access (Choose Per-Module View / Edit)' },
  { value: 'viewer', label: 'Viewer (Read-Only Monitoring)' },
];

const MODULE_ICONS = {
  dashboard: LayoutDashboard,
  jobs: History,
  data_management: Database,
  interop: ArrowLeftRight,
  hmis: FileSpreadsheet,
  concepts: Boxes,
  smartcare: Zap,
  settings: Settings,
};

const MODULE_ICON_COLORS = {
  teal: 'bg-teal-50 dark:bg-teal-950/60 text-teal-600 dark:text-teal-400 border-teal-200/80 dark:border-teal-800/70',
  blue: 'bg-blue-50 dark:bg-blue-950/60 text-blue-600 dark:text-blue-400 border-blue-200/80 dark:border-blue-800/70',
  emerald: 'bg-emerald-50 dark:bg-emerald-950/60 text-emerald-600 dark:text-emerald-400 border-emerald-200/80 dark:border-emerald-800/70',
  violet: 'bg-violet-50 dark:bg-violet-950/60 text-violet-600 dark:text-violet-400 border-violet-200/80 dark:border-violet-800/70',
  amber: 'bg-amber-50 dark:bg-amber-950/60 text-amber-600 dark:text-amber-400 border-amber-200/80 dark:border-amber-800/70',
  slate: 'bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 border-slate-200 dark:border-slate-700',
};

const USERNAME_RE = /^[A-Za-z0-9._-]+$/;

const roleVariant = (role) => {
  if (role === 'admin') return 'danger';
  if (role === 'operator') return 'info';
  if (role === 'custom') return 'success';
  return 'neutral';
};

const roleLabel = (role) => {
  if (role === 'custom') return 'Custom';
  return role || 'viewer';
};

const getPasswordStrength = (pw) => {
  if (!pw) return 0;
  return (
    (pw.length >= 8 ? 1 : 0) +
    (/[A-Z]/.test(pw) && /[a-z]/.test(pw) ? 1 : 0) +
    (/\d/.test(pw) ? 1 : 0) +
    (/[^A-Za-z0-9]/.test(pw) ? 1 : 0)
  );
};

/**
 * Interactive Per-Module Permission Matrix (None | View | Edit / Sync)
 * Includes one-click role presets (e.g. Data Sync Officer, HMIS Officer)
 * and granular 3-level access toggles for every IMNID Hub module.
 */
const ModulePermissionMatrix = ({ role, permissions, onChangeRoleAndPermissions }) => {
  const isAdminRole = role === 'admin';
  const resolved = isAdminRole
    ? defaultModulePermissions('admin')
    : { ...defaultModulePermissions(role), ...(permissions || {}) };

  const setModuleLevel = (moduleKey, level) => {
    const nextPerms = { ...resolved, [moduleKey]: level };
    onChangeRoleAndPermissions(role === 'admin' ? 'custom' : 'custom', nextPerms);
  };

  const applyAll = (level) => {
    const nextPerms = Object.fromEntries(MODULE_DEFINITIONS.map((m) => [m.key, level]));
    onChangeRoleAndPermissions('custom', nextPerms);
  };

  const applyPreset = (preset) => {
    onChangeRoleAndPermissions(preset.role, { ...preset.permissions });
  };

  const editCount = Object.values(resolved).filter((v) => v === 'edit').length;
  const viewCount = Object.values(resolved).filter((v) => v === 'view').length;

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <span className="text-xs font-bold text-slate-800 dark:text-slate-200 flex items-center gap-1.5">
            <ShieldCheck className="w-3.5 h-3.5 text-teal-600 dark:text-teal-400" />
            Module Access &amp; Privileges
          </span>
          <p className="text-[11px] text-slate-500 dark:text-slate-400 mt-0.5">
            Grant View-only or Edit/Sync rights per module, or start from a role template below.
          </p>
        </div>
        {!isAdminRole && (
          <div className="flex items-center gap-1 text-[11px]">
            <button
              type="button"
              onClick={() => applyAll('view')}
              className="px-2 py-1 rounded-md border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 hover:bg-sky-50 dark:hover:bg-sky-950/40 text-slate-600 dark:text-slate-300 font-semibold cursor-pointer transition-colors"
            >
              All View
            </button>
            <button
              type="button"
              onClick={() => applyAll('edit')}
              className="px-2 py-1 rounded-md border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 hover:bg-emerald-50 dark:hover:bg-emerald-950/40 text-slate-600 dark:text-slate-300 font-semibold cursor-pointer transition-colors"
            >
              All Edit
            </button>
            <button
              type="button"
              onClick={() => applyAll('none')}
              className="px-2 py-1 rounded-md border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 hover:bg-rose-50 dark:hover:bg-rose-950/40 text-slate-600 dark:text-slate-300 font-semibold cursor-pointer transition-colors"
            >
              Clear
            </button>
          </div>
        )}
      </div>

      {/* One-Click Role Templates */}
      {!isAdminRole && (
        <div className="space-y-1.5">
          <div className="flex items-center gap-1.5 text-[10.5px] font-bold uppercase tracking-wider text-slate-400 dark:text-slate-500">
            <Sparkles className="w-3 h-3 text-teal-500" />
            <span>Quick Role Templates</span>
          </div>
          <div className="flex flex-wrap gap-1.5">
            {ROLE_PRESETS.map((preset) => (
              <button
                key={preset.id}
                type="button"
                onClick={() => applyPreset(preset)}
                title={preset.description}
                className="px-2.5 py-1 rounded-lg border border-slate-200/90 dark:border-slate-700/80 bg-white dark:bg-slate-900 hover:border-teal-400 dark:hover:border-teal-600 hover:bg-teal-50/60 dark:hover:bg-teal-950/40 text-[11px] font-semibold text-slate-700 dark:text-slate-200 transition-all cursor-pointer shadow-2xs"
              >
                {preset.label}
              </button>
            ))}
          </div>
        </div>
      )}

      {isAdminRole ? (
        <div className="p-3.5 rounded-xl bg-emerald-50/70 dark:bg-emerald-950/30 border border-emerald-200/80 dark:border-emerald-800/60 text-xs text-emerald-900 dark:text-emerald-200 flex items-start gap-2.5">
          <ShieldCheck className="w-4 h-4 text-emerald-600 dark:text-emerald-400 shrink-0 mt-0.5" />
          <div>
            <div className="font-bold">Full Administrator Privileges</div>
            <p className="text-[11px] text-emerald-800/85 dark:text-emerald-300/85 mt-0.5">
              Administrators automatically receive Edit/Sync access across all {MODULE_DEFINITIONS.length} modules, plus User Management &amp; Security Audit Logs. Switch the role to Custom Module Access to restrict individual modules.
            </p>
          </div>
        </div>
      ) : (
        <div className="rounded-xl border border-slate-200/90 dark:border-slate-800 bg-white dark:bg-slate-950/60 overflow-hidden divide-y divide-slate-100 dark:divide-slate-800/80">
          {MODULE_DEFINITIONS.map((mod) => {
            const Icon = MODULE_ICONS[mod.key] || Shield;
            const currentLevel = resolved[mod.key] || 'none';
            const iconStyle = MODULE_ICON_COLORS[mod.accent] || MODULE_ICON_COLORS.teal;
            return (
              <div
                key={mod.key}
                className="px-3 py-2.5 flex flex-col sm:flex-row sm:items-center justify-between gap-2.5 hover:bg-slate-50/70 dark:hover:bg-slate-900/50 transition-colors"
              >
                <div className="flex items-start gap-2.5 min-w-0 flex-1">
                  <div className={`w-7 h-7 rounded-lg border flex items-center justify-center shrink-0 mt-0.5 ${iconStyle}`}>
                    <Icon className="w-3.5 h-3.5" />
                  </div>
                  <div className="min-w-0">
                    <div className="text-xs font-bold text-slate-900 dark:text-slate-100 leading-snug">
                      {mod.label}
                    </div>
                    <div className="text-[11px] text-slate-500 dark:text-slate-400 leading-snug mt-0.5">
                      {currentLevel === 'edit'
                        ? mod.editSummary
                        : currentLevel === 'view'
                        ? mod.viewSummary
                        : 'Hidden from navigation & blocked on API'}
                    </div>
                  </div>
                </div>

                {/* 3-State Access Segmented Toggle */}
                <div
                  role="group"
                  aria-label={`${mod.label} access`}
                  className="inline-flex rounded-lg p-0.5 bg-slate-100 dark:bg-slate-800/90 border border-slate-200/80 dark:border-slate-700/80 shrink-0 self-start sm:self-center"
                >
                  {[
                    { id: 'none', label: 'No Access', icon: Ban, activeClass: 'bg-white dark:bg-slate-900 text-slate-700 dark:text-slate-200 shadow-xs' },
                    { id: 'view', label: 'View', icon: Eye, activeClass: 'bg-sky-600 text-white shadow-xs' },
                    { id: 'edit', label: 'Edit / Sync', icon: Pencil, activeClass: 'bg-emerald-600 text-white shadow-xs' },
                  ].map((opt) => {
                    const OptIcon = opt.icon;
                    const active = currentLevel === opt.id;
                    return (
                      <button
                        key={opt.id}
                        type="button"
                        aria-pressed={active}
                        onClick={() => setModuleLevel(mod.key, opt.id)}
                        className={`inline-flex items-center gap-1 px-2 py-1 rounded-md text-[11px] font-semibold transition-all cursor-pointer whitespace-nowrap ${
                          active
                            ? opt.activeClass
                            : 'text-slate-500 dark:text-slate-400 hover:text-slate-800 dark:hover:text-slate-200'
                        }`}
                      >
                        <OptIcon className="w-3 h-3" />
                        <span>{opt.label}</span>
                      </button>
                    );
                  })}
                </div>
              </div>
            );
          })}
          <div className="px-3 py-2 bg-slate-50/80 dark:bg-slate-900/60 flex items-center justify-between text-[11px] text-slate-500 dark:text-slate-400">
            <span>
              Granted: <strong className="text-emerald-700 dark:text-emerald-400">{editCount} Edit/Sync</strong> ·{' '}
              <strong className="text-sky-700 dark:text-sky-400">{viewCount} View-only</strong>
            </span>
            {editCount === 0 && viewCount === 0 && (
              <span className="text-amber-600 dark:text-amber-400 font-semibold">
                Select at least one module
              </span>
            )}
          </div>
        </div>
      )}
    </div>
  );
};

/**
 * Searchable Facility Scope Multi-Select
 * Lets admins grant wildcard access (`*`) or select specific hospitals from the
 * IMNID Facility Registry with removable chips and custom facility code fallback.
 */
const FacilityScopePicker = ({ value = ['*'], onChange, facilities = [] }) => {
  const { t } = useI18n();
  const [query, setQuery] = useState('');
  const [customCode, setCustomCode] = useState('');

  const selected = Array.isArray(value) && value.length > 0 ? value : ['*'];
  const isWildcard = selected.includes('*');

  const toggleWildcard = (checked) => {
    if (checked) {
      onChange(['*']);
    } else {
      onChange(facilities.length > 0 ? [facilities[0].code] : []);
    }
  };

  const toggleFacility = (code) => {
    const clean = String(code || '').trim();
    if (!clean) return;
    const withoutStar = selected.filter((c) => c !== '*');
    if (withoutStar.includes(clean)) {
      const next = withoutStar.filter((c) => c !== clean);
      onChange(next.length > 0 ? next : ['*']);
    } else {
      onChange([...withoutStar, clean]);
    }
  };

  const addCustom = () => {
    const clean = customCode.trim().toUpperCase();
    if (!clean) return;
    const withoutStar = selected.filter((c) => c !== '*');
    if (!withoutStar.includes(clean)) {
      onChange([...withoutStar, clean]);
    }
    setCustomCode('');
  };

  const filteredFacilities = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return facilities;
    return facilities.filter(
      (f) =>
        String(f.name || '').toLowerCase().includes(q) ||
        String(f.code || '').toLowerCase().includes(q) ||
        String(f.region || '').toLowerCase().includes(q)
    );
  }, [facilities, query]);

  const facNameByCode = useMemo(() => {
    const map = new Map();
    for (const f of facilities) {
      map.set(f.code, f.name);
    }
    return map;
  }, [facilities]);

  return (
    <div className="space-y-2.5">
      <div className="flex items-center justify-between gap-2">
        <span className="text-xs font-bold text-slate-700 dark:text-slate-300">
          {t('users.facilityScope', 'Allowed Facility Scope')}
        </span>
        <label className="inline-flex items-center gap-1.5 text-xs font-medium text-teal-700 dark:text-teal-300 cursor-pointer">
          <input
            type="checkbox"
            checked={isWildcard}
            onChange={(e) => toggleWildcard(e.target.checked)}
            className="rounded border-slate-300 text-teal-600 focus:ring-teal-500"
          />
          <span>{t('users.allFacilities', 'All Facilities (*)')}</span>
        </label>
      </div>

      {/* Selected chips */}
      <div className="flex flex-wrap gap-1.5 p-2 rounded-xl bg-slate-50 dark:bg-slate-800/60 border border-slate-200 dark:border-slate-700 min-h-[38px]">
        {isWildcard ? (
          <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full bg-teal-50 dark:bg-teal-950/60 text-teal-700 dark:text-teal-300 border border-teal-200 dark:border-teal-800 text-[11px] font-semibold">
            <Building2 className="w-3 h-3" />
            All Facilities (*)
          </span>
        ) : (
          selected.map((code) => (
            <span
              key={code}
              className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-white dark:bg-slate-900 text-slate-700 dark:text-slate-200 border border-slate-300 dark:border-slate-700 text-[11px] font-medium"
            >
              <span className="font-mono font-bold text-teal-700 dark:text-teal-400">{code}</span>
              {facNameByCode.get(code) && (
                <span className="text-slate-500 dark:text-slate-400 truncate max-w-[140px]">
                  · {facNameByCode.get(code)}
                </span>
              )}
              <button
                type="button"
                onClick={() => toggleFacility(code)}
                aria-label={`Remove facility ${code}`}
                className="text-slate-400 hover:text-rose-500 cursor-pointer"
              >
                <X className="w-3 h-3" />
              </button>
            </span>
          ))
        )}
      </div>

      {!isWildcard && (
        <div className="rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 overflow-hidden">
          <div className="p-2 border-b border-slate-100 dark:border-slate-800 flex items-center gap-2">
            <div className="relative flex-1">
              <Search className="w-3.5 h-3.5 text-slate-400 absolute left-2.5 top-1/2 -translate-y-1/2 pointer-events-none" />
              <input
                type="text"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="Search hospitals by name or code..."
                aria-label="Search facilities"
                className="w-full pl-8 pr-2.5 py-1.5 text-xs rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-slate-800 dark:text-slate-100 focus:outline-none focus:ring-1 focus:ring-teal-500"
              />
            </div>
          </div>

          <div className="max-h-36 overflow-y-auto divide-y divide-slate-100 dark:divide-slate-800">
            {filteredFacilities.length === 0 ? (
              <div className="p-3 text-center text-[11px] text-slate-400">
                No matching facilities in registry. Add a custom code below.
              </div>
            ) : (
              filteredFacilities.map((f) => {
                const checked = selected.includes(f.code);
                return (
                  <label
                    key={f.code}
                    className="flex items-center justify-between gap-2 px-3 py-2 text-xs hover:bg-slate-50 dark:hover:bg-slate-800/60 cursor-pointer"
                  >
                    <span className="flex items-center gap-2 min-w-0">
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={() => toggleFacility(f.code)}
                        className="rounded border-slate-300 text-teal-600 focus:ring-teal-500"
                      />
                      <span className="font-mono font-bold text-slate-800 dark:text-slate-200">{f.code}</span>
                      <span className="text-slate-600 dark:text-slate-400 truncate">{f.name}</span>
                    </span>
                    {f.region && (
                      <span className="text-[10px] text-slate-400 shrink-0">{f.region}</span>
                    )}
                  </label>
                );
              })
            )}
          </div>

          {/* Custom code fallback */}
          <div className="p-2 bg-slate-50 dark:bg-slate-800/50 border-t border-slate-100 dark:border-slate-800 flex items-center gap-1.5">
            <input
              type="text"
              value={customCode}
              onChange={(e) => setCustomCode(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter') {
                  e.preventDefault();
                  addCustom();
                }
              }}
              placeholder="Add custom code (e.g. ADMT)"
              aria-label="Custom facility code"
              className="flex-1 px-2.5 py-1 text-xs font-mono rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-800 dark:text-slate-100 focus:outline-none focus:ring-1 focus:ring-teal-500"
            />
            <button
              type="button"
              onClick={addCustom}
              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-slate-800 dark:bg-slate-700 text-white text-[11px] font-semibold hover:bg-slate-700 dark:hover:bg-slate-600 cursor-pointer"
            >
              <Plus className="w-3 h-3" />
              Add
            </button>
          </div>
        </div>
      )}
    </div>
  );
};

/**
 * UserManagementPanel
 * Enterprise RBAC self-service screen for creating, editing, password-resetting,
 * facility-scoping, and assigning granular per-module View/Edit permissions.
 */
const UserManagementPanel = () => {
  const { authHeader, user: currentUser } = useAuth();
  const { showToast } = useToast();
  const { t } = useI18n();

  const [users, setUsers] = useState([]);
  const [facilities, setFacilities] = useState([]);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [searchQuery, setSearchQuery] = useState('');
  const [sortBy, setSortBy] = useState('username');
  const [sortDir, setSortDir] = useState('asc');

  // Create modal
  const [showCreate, setShowCreate] = useState(false);
  const [createForm, setCreateForm] = useState({
    username: '',
    password: '',
    role: 'operator',
    allowed_facilities: ['*'],
    module_permissions: defaultModulePermissions('operator'),
    must_change_password: true,
  });

  // Edit modal
  const [editingUser, setEditingUser] = useState(null);
  const [editForm, setEditForm] = useState({
    role: 'operator',
    allowed_facilities: ['*'],
    module_permissions: defaultModulePermissions('operator'),
    new_password: '',
    must_change_password: false,
  });

  // Delete confirmation modal
  const [deletingUser, setDeletingUser] = useState(null);

  const loadUsers = useCallback(async () => {
    setLoading(true);
    try {
      const res = await fetch('/api/auth/users', { headers: authHeader() });
      if (!res.ok) throw new Error(`Failed to load users (${res.status})`);
      const data = await res.json();
      setUsers(data.users || []);
    } catch (err) {
      showToast(err.message || 'Could not load users', 'error');
    } finally {
      setLoading(false);
    }
  }, [authHeader, showToast]);

  useEffect(() => {
    loadUsers();
    fetch('/api/v1/interop/facilities', { headers: authHeader() })
      .then((res) => (res.ok ? res.json() : null))
      .then((data) => {
        if (data?.facilities) setFacilities(data.facilities);
      })
      .catch(() => {});
  }, [loadUsers, authHeader]);

  // Real-time inline validation for Create User
  const trimmedUsername = createForm.username.trim();
  const usernameError = useMemo(() => {
    if (!createForm.username) return '';
    if (trimmedUsername.length < 3) return 'Username must be at least 3 characters.';
    if (!USERNAME_RE.test(trimmedUsername)) {
      return 'Only letters, numbers, dots, hyphens, and underscores allowed.';
    }
    if (users.some((u) => String(u.username || '').toLowerCase() === trimmedUsername.toLowerCase())) {
      return `Username "${trimmedUsername}" already exists.`;
    }
    return '';
  }, [createForm.username, trimmedUsername, users]);

  const createPwStrength = getPasswordStrength(createForm.password);
  const createPwError =
    createForm.password && createForm.password.length < 8
      ? 'Password must be at least 8 characters.'
      : '';

  const createHasAnyModule =
    createForm.role === 'admin' ||
    Object.values(createForm.module_permissions || {}).some((lvl) => lvl === 'view' || lvl === 'edit');

  const isCreateValid =
    trimmedUsername.length >= 3 &&
    !usernameError &&
    createForm.password.length >= 8 &&
    !createPwError &&
    createHasAnyModule;

  const editPwStrength = getPasswordStrength(editForm.new_password);
  const editPwError =
    editForm.new_password && editForm.new_password.length < 8
      ? 'Reset password must be at least 8 characters.'
      : '';

  const editHasAnyModule =
    editForm.role === 'admin' ||
    Object.values(editForm.module_permissions || {}).some((lvl) => lvl === 'view' || lvl === 'edit');

  const handleCreateRoleSelect = (nextRole) => {
    setCreateForm((prev) => ({
      ...prev,
      role: nextRole,
      module_permissions:
        nextRole === 'custom'
          ? prev.module_permissions
          : defaultModulePermissions(nextRole),
    }));
  };

  const handleEditRoleSelect = (nextRole) => {
    setEditForm((prev) => ({
      ...prev,
      role: nextRole,
      module_permissions:
        nextRole === 'custom'
          ? prev.module_permissions
          : defaultModulePermissions(nextRole),
    }));
  };

  const handleCreate = async (e) => {
    e.preventDefault();
    if (!isCreateValid) return;
    setSaving(true);
    try {
      const res = await fetch('/api/auth/users', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...authHeader() },
        body: JSON.stringify({
          username: trimmedUsername,
          password: createForm.password,
          role: createForm.role,
          allowed_facilities: createForm.allowed_facilities.length ? createForm.allowed_facilities : ['*'],
          module_permissions:
            createForm.role === 'admin'
              ? defaultModulePermissions('admin')
              : createForm.module_permissions,
          must_change_password: Boolean(createForm.must_change_password),
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || 'User creation failed');
      showToast(`Created account "${data.user?.username}" (${data.user?.role}).`, 'success');
      setShowCreate(false);
      setCreateForm({
        username: '',
        password: '',
        role: 'operator',
        allowed_facilities: ['*'],
        module_permissions: defaultModulePermissions('operator'),
        must_change_password: true,
      });
      loadUsers();
    } catch (err) {
      showToast(err.message, 'error');
    } finally {
      setSaving(false);
    }
  };

  const openEdit = (u) => {
    setEditingUser(u);
    setEditForm({
      role: u.role || 'viewer',
      allowed_facilities: Array.isArray(u.allowed_facilities) && u.allowed_facilities.length ? u.allowed_facilities : ['*'],
      module_permissions: resolveUserPermissions(u),
      new_password: '',
      must_change_password: Boolean(u.must_change_password),
    });
  };

  const handleUpdate = async (e) => {
    e.preventDefault();
    if (!editingUser || editPwError || !editHasAnyModule) return;
    setSaving(true);
    try {
      const payload = {
        role: editForm.role,
        allowed_facilities: editForm.allowed_facilities.length ? editForm.allowed_facilities : ['*'],
        module_permissions:
          editForm.role === 'admin'
            ? defaultModulePermissions('admin')
            : editForm.module_permissions,
        must_change_password: Boolean(editForm.must_change_password),
      };
      if (editForm.new_password.trim()) {
        payload.new_password = editForm.new_password;
      }
      const res = await fetch(`/api/auth/users/${editingUser.id}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json', ...authHeader() },
        body: JSON.stringify(payload),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || 'Update failed');
      showToast(`Updated account "${editingUser.username}".`, 'success');
      setEditingUser(null);
      loadUsers();
    } catch (err) {
      showToast(err.message, 'error');
    } finally {
      setSaving(false);
    }
  };

  const handleDelete = async () => {
    if (!deletingUser) return;
    setSaving(true);
    try {
      const res = await fetch(`/api/auth/users/${deletingUser.id}`, {
        method: 'DELETE',
        headers: authHeader(),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || 'Delete failed');
      showToast(`Deleted user "${deletingUser.username}".`, 'success');
      setDeletingUser(null);
      loadUsers();
    } catch (err) {
      showToast(err.message, 'error');
    } finally {
      setSaving(false);
    }
  };

  const toggleSort = (col) => {
    if (sortBy === col) {
      setSortDir((prev) => (prev === 'asc' ? 'desc' : 'asc'));
    } else {
      setSortBy(col);
      setSortDir('asc');
    }
  };

  const visibleUsers = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    const list = q
      ? users.filter((u) =>
          `${u.username || ''} ${u.role || ''} ${(u.allowed_facilities || []).join(' ')}`
            .toLowerCase()
            .includes(q)
        )
      : [...users];

    list.sort((a, b) => {
      const av = String(a[sortBy] || '').toLowerCase();
      const bv = String(b[sortBy] || '').toLowerCase();
      if (av === bv) return 0;
      const cmp = av < bv ? -1 : 1;
      return sortDir === 'asc' ? cmp : -cmp;
    });
    return list;
  }, [users, searchQuery, sortBy, sortDir]);

  const renderStrengthBar = (score) => (
    <div className="flex items-center gap-1.5 mt-1.5">
      {[1, 2, 3, 4].map((step) => (
        <span
          key={step}
          className={`h-1 flex-1 rounded-full transition-colors ${
            score >= step
              ? score >= 3
                ? 'bg-emerald-500'
                : score === 2
                ? 'bg-amber-500'
                : 'bg-rose-500'
              : 'bg-slate-200 dark:bg-slate-700'
          }`}
        />
      ))}
      <span className="text-[10px] font-semibold text-slate-500 dark:text-slate-400 ml-1">
        {score >= 3 ? 'Strong' : score === 2 ? 'Fair' : 'Weak'}
      </span>
    </div>
  );

  const renderUserModuleSummary = (u) => {
    if (u.role === 'admin') {
      return (
        <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-emerald-50 dark:bg-emerald-950/50 text-emerald-700 dark:text-emerald-300 border border-emerald-200/80 dark:border-emerald-800/60 text-[11px] font-semibold">
          <ShieldCheck className="w-3 h-3" />
          All Modules (Full Admin)
        </span>
      );
    }
    const perms = resolveUserPermissions(u);
    const activeEntries = MODULE_DEFINITIONS.filter((m) => perms[m.key] && perms[m.key] !== 'none');
    if (activeEntries.length === 0) {
      return <span className="text-[11px] text-slate-400 italic">No modules granted</span>;
    }
    const shown = activeEntries.slice(0, 4);
    const remaining = activeEntries.length - shown.length;
    return (
      <div className="flex flex-wrap gap-1 max-w-xs">
        {shown.map((m) => {
          const lvl = perms[m.key];
          const isEdit = lvl === 'edit';
          return (
            <span
              key={m.key}
              className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-[10.5px] font-semibold border ${
                isEdit
                  ? 'bg-emerald-50 dark:bg-emerald-950/50 text-emerald-700 dark:text-emerald-300 border-emerald-200/80 dark:border-emerald-800/60'
                  : 'bg-sky-50 dark:bg-sky-950/50 text-sky-700 dark:text-sky-300 border-sky-200/80 dark:border-sky-800/60'
              }`}
              title={`${m.label}: ${isEdit ? 'Edit / Sync' : 'View Only'}`}
            >
              {isEdit ? <Pencil className="w-2.5 h-2.5" /> : <Eye className="w-2.5 h-2.5" />}
              <span>{m.shortLabel}</span>
            </span>
          );
        })}
        {remaining > 0 && (
          <span
            className="inline-flex items-center px-1.5 py-0.5 rounded-md bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 text-[10.5px] font-semibold"
            title={activeEntries
              .slice(4)
              .map((m) => `${m.label} (${perms[m.key]})`)
              .join(', ')}
          >
            +{remaining} more
          </span>
        )}
      </div>
    );
  };

  return (
    <div className="bg-white dark:bg-[#0e1525] rounded-2xl border border-slate-200/80 dark:border-slate-800/90 shadow-card overflow-hidden">
      <div className="p-5 sm:p-6 border-b border-slate-100 dark:border-slate-800 flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <div className="w-10 h-10 rounded-xl bg-gradient-to-br from-teal-500/15 to-cyan-500/10 border border-teal-200/80 dark:border-teal-800/70 flex items-center justify-center text-teal-700 dark:text-teal-300">
            <Users className="w-5 h-5" />
          </div>
          <div>
            <h2 className="text-base font-bold text-slate-900 dark:text-white">
              {t('users.title', 'User Accounts, Module Access & Facility RBAC')}
            </h2>
            <p className="text-xs text-slate-500 dark:text-slate-400">
              {t(
                'users.subtitle',
                'Assign per-module View or Edit/Sync privileges (Dashboard, Data Management, Interop, HMIS, Concepts) and facility-code boundaries.'
              )}
            </p>
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <div className="relative">
            <Search className="w-3.5 h-3.5 text-slate-400 absolute left-2.5 top-1/2 -translate-y-1/2 pointer-events-none" />
            <input
              type="text"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder={t('users.searchPlaceholder', 'Search users...')}
              aria-label="Search users"
              className="pl-8 pr-3 py-1.5 text-xs rounded-xl border border-slate-200/90 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-slate-800 dark:text-slate-100 focus:outline-none focus:ring-2 focus:ring-teal-500/30"
            />
          </div>
          <Button
            variant="secondary"
            size="sm"
            icon={<RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />}
            onClick={loadUsers}
            disabled={loading}
          >
            {t('common.refresh', 'Refresh')}
          </Button>
          <Button
            variant="primary"
            size="sm"
            icon={<UserPlus className="w-3.5 h-3.5" />}
            onClick={() => setShowCreate(true)}
          >
            {t('users.newUser', 'New User')}
          </Button>
        </div>
      </div>

      <div className="overflow-x-auto">
        <table className="w-full text-left text-xs">
          <thead className="bg-slate-50/90 dark:bg-slate-900/70 border-b border-slate-200/80 dark:border-slate-800 text-slate-600 dark:text-slate-400 uppercase text-[11px]">
            <tr>
              <th className="px-5 py-3">
                <button
                  type="button"
                  onClick={() => toggleSort('username')}
                  className="inline-flex items-center gap-1 hover:text-slate-900 dark:hover:text-white cursor-pointer"
                >
                  <span>Username</span>
                  <ArrowUpDown className="w-3 h-3" />
                </button>
              </th>
              <th className="px-4 py-3">
                <button
                  type="button"
                  onClick={() => toggleSort('role')}
                  className="inline-flex items-center gap-1 hover:text-slate-900 dark:hover:text-white cursor-pointer"
                >
                  <span>Role</span>
                  <ArrowUpDown className="w-3 h-3" />
                </button>
              </th>
              <th className="px-4 py-3">Module Access</th>
              <th className="px-4 py-3">Allowed Facilities</th>
              <th className="px-4 py-3">Security Status</th>
              <th className="px-5 py-3 text-right">Actions</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100 dark:divide-slate-800/80">
            {loading ? (
              Array.from({ length: 4 }).map((_, idx) => (
                <tr key={idx}>
                  <td colSpan={6} className="px-5 py-3.5">
                    <Skeleton variant="text" height={18} />
                  </td>
                </tr>
              ))
            ) : visibleUsers.length === 0 ? (
              <tr>
                <td colSpan={6} className="px-5 py-8 text-center text-slate-400">
                  No user accounts found.
                </td>
              </tr>
            ) : (
              visibleUsers.map((u) => {
                const isSelf = Number(currentUser?.id) === Number(u.id);
                const facs = u.allowed_facilities || ['*'];
                return (
                  <tr
                    key={u.id}
                    className="hover:bg-slate-50/70 dark:hover:bg-slate-800/40 transition-colors"
                  >
                    <td className="px-5 py-3.5 font-semibold text-slate-900 dark:text-slate-100">
                      <div className="flex items-center gap-2">
                        <span>{u.username}</span>
                        {isSelf && (
                          <span className="text-[10px] font-semibold px-1.5 py-0.2 rounded bg-teal-50 dark:bg-teal-950/60 text-teal-700 dark:text-teal-300 border border-teal-200 dark:border-teal-800">
                            You
                          </span>
                        )}
                      </div>
                      <div className="text-[10.5px] font-mono text-slate-400 font-normal mt-0.5 tabular-nums">
                        {u.created_at ? `Created ${String(u.created_at).slice(0, 10)}` : ''}
                      </div>
                    </td>
                    <td className="px-4 py-3.5">
                      <Badge variant={roleVariant(u.role)}>{roleLabel(u.role)}</Badge>
                    </td>
                    <td className="px-4 py-3.5">{renderUserModuleSummary(u)}</td>
                    <td className="px-4 py-3.5">
                      <div className="flex flex-wrap gap-1">
                        {facs.map((f) => (
                          <span
                            key={f}
                            className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300 font-mono text-[11px]"
                          >
                            <Building2 className="w-3 h-3 text-slate-400" />
                            {f === '*' ? 'All Facilities (*)' : f}
                          </span>
                        ))}
                      </div>
                    </td>
                    <td className="px-4 py-3.5">
                      {u.must_change_password ? (
                        <Badge variant="warning">Password Reset Required</Badge>
                      ) : (
                        <Badge variant="success">Active</Badge>
                      )}
                    </td>
                    <td className="px-5 py-3.5 text-right">
                      <div className="inline-flex items-center gap-1.5">
                        <Button
                          size="sm"
                          variant="secondary"
                          icon={<Edit2 className="w-3.5 h-3.5" />}
                          onClick={() => openEdit(u)}
                        >
                          Edit
                        </Button>
                        <Button
                          size="sm"
                          variant="danger"
                          icon={<Trash2 className="w-3.5 h-3.5" />}
                          disabled={isSelf}
                          title={isSelf ? 'Cannot delete your active account' : `Delete ${u.username}`}
                          onClick={() => setDeletingUser(u)}
                        />
                      </div>
                    </td>
                  </tr>
                );
              })
            )}
          </tbody>
        </table>
      </div>

      {/* Create User Modal */}
      <Modal
        isOpen={showCreate}
        onClose={() => !saving && setShowCreate(false)}
        title={t('users.createTitle', 'Create New User Account')}
        description="Configure credentials, per-module View/Edit privileges, and facility scope."
        size="lg"
      >
        <form onSubmit={handleCreate} className="space-y-4">
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <TextInput
              label="Username"
              required
              value={createForm.username}
              onChange={(e) => setCreateForm({ ...createForm, username: e.target.value })}
              placeholder="e.g. adama_sync_officer"
              error={usernameError || undefined}
            />
            <div>
              <TextInput
                label="Initial Password"
                tooltip="Minimum 8 characters required for new user accounts."
                type="password"
                required
                value={createForm.password}
                onChange={(e) => setCreateForm({ ...createForm, password: e.target.value })}
                placeholder="Strong temporary password"
                error={createPwError || undefined}
              />
              {createForm.password.length > 0 && renderStrengthBar(createPwStrength)}
            </div>
          </div>

          <Select
            label="Assigned Role"
            value={createForm.role}
            onChange={(e) => handleCreateRoleSelect(e.target.value)}
            options={ROLE_OPTIONS}
          />

          <ModulePermissionMatrix
            role={createForm.role}
            permissions={createForm.module_permissions}
            onChangeRoleAndPermissions={(nextRole, nextPerms) =>
              setCreateForm((prev) => ({
                ...prev,
                role: nextRole,
                module_permissions: nextPerms,
              }))
            }
          />

          <FacilityScopePicker
            value={createForm.allowed_facilities}
            onChange={(next) => setCreateForm({ ...createForm, allowed_facilities: next })}
            facilities={facilities}
          />

          <Checkbox
            label="Change on First Login"
            tooltip="Forces the user to choose a personal password the first time they sign in."
            checked={createForm.must_change_password}
            onChange={(e) => setCreateForm({ ...createForm, must_change_password: e.target.checked })}
          />

          <div className="flex justify-end gap-2 pt-3 border-t border-slate-100 dark:border-slate-800">
            <Button type="button" variant="secondary" onClick={() => setShowCreate(false)} disabled={saving}>
              {t('common.cancel', 'Cancel')}
            </Button>
            <Button
              type="submit"
              variant="primary"
              loading={saving}
              disabled={!isCreateValid || saving}
              icon={<UserPlus className="w-4 h-4" />}
            >
              {t('users.createAccount', 'Create Account')}
            </Button>
          </div>
        </form>
      </Modal>

      {/* Edit User Modal */}
      <Modal
        isOpen={Boolean(editingUser)}
        onClose={() => !saving && setEditingUser(null)}
        title={`Edit Account: ${editingUser?.username || ''}`}
        description="Update module View/Edit access, facility scope, or reset password."
        size="lg"
      >
        <form onSubmit={handleUpdate} className="space-y-4">
          <Select
            label="Assigned Role"
            value={editForm.role}
            onChange={(e) => handleEditRoleSelect(e.target.value)}
            options={ROLE_OPTIONS}
          />

          <ModulePermissionMatrix
            role={editForm.role}
            permissions={editForm.module_permissions}
            onChangeRoleAndPermissions={(nextRole, nextPerms) =>
              setEditForm((prev) => ({
                ...prev,
                role: nextRole,
                module_permissions: nextPerms,
              }))
            }
          />

          <FacilityScopePicker
            value={editForm.allowed_facilities}
            onChange={(next) => setEditForm({ ...editForm, allowed_facilities: next })}
            facilities={facilities}
          />

          <div>
            <TextInput
              label="New Password"
              tooltip="Optional. Leave blank to keep the user's current password unchanged."
              type="password"
              value={editForm.new_password}
              onChange={(e) => setEditForm({ ...editForm, new_password: e.target.value })}
              placeholder="New password (min 8 chars)"
              error={editPwError || undefined}
            />
            {editForm.new_password.length > 0 && renderStrengthBar(editPwStrength)}
          </div>

          <Checkbox
            label="Force Password Change"
            tooltip="Prompts the user to set a new password on their next login."
            checked={editForm.must_change_password}
            onChange={(e) => setEditForm({ ...editForm, must_change_password: e.target.checked })}
          />

          <div className="flex justify-end gap-2 pt-3 border-t border-slate-100 dark:border-slate-800">
            <Button type="button" variant="secondary" onClick={() => setEditingUser(null)} disabled={saving}>
              {t('common.cancel', 'Cancel')}
            </Button>
            <Button
              type="submit"
              variant="primary"
              loading={saving}
              disabled={Boolean(editPwError) || !editHasAnyModule || saving}
              icon={<Shield className="w-4 h-4" />}
            >
              {t('common.saveChanges', 'Save Changes')}
            </Button>
          </div>
        </form>
      </Modal>

      {/* Delete Confirmation Modal */}
      <Modal
        isOpen={Boolean(deletingUser)}
        onClose={() => !saving && setDeletingUser(null)}
        title="Delete User Account"
        description={`This permanently removes "${deletingUser?.username || ''}" from IMNID Hub.`}
        size="sm"
        footer={
          <>
            <Button variant="secondary" onClick={() => setDeletingUser(null)} disabled={saving}>
              {t('common.cancel', 'Cancel')}
            </Button>
            <Button variant="danger" loading={saving} icon={<Trash2 className="w-4 h-4" />} onClick={handleDelete}>
              Delete Account
            </Button>
          </>
        }
      >
        <p className="text-xs text-slate-600 dark:text-slate-300">
          Are you sure you want to delete <strong>{deletingUser?.username}</strong> ({deletingUser?.role})? Existing audit logs and job history will remain preserved.
        </p>
      </Modal>
    </div>
  );
};

export default UserManagementPanel;
