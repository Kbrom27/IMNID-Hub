import React, { useState, useEffect, useCallback, useMemo } from 'react';
import {
  Users,
  UserPlus,
  Shield,
  Trash2,
  Edit2,
  RefreshCw,
  Building2,
  Search,
  X,
  Plus,
  ArrowUpDown,
} from 'lucide-react';
import { Button, Badge, Modal, TextInput, Select, Checkbox, Skeleton } from '../ui';
import { useAuth } from '../context/AuthContext';
import { useToast } from '../ui/ToastProvider';
import { useI18n } from '../context/I18nContext';

const ROLE_OPTIONS = [
  { value: 'admin', label: 'Administrator (Full System & RBAC)' },
  { value: 'operator', label: 'Operator (Run Syncs, Imports & Config)' },
  { value: 'viewer', label: 'Viewer (Read-Only Monitoring)' },
];

const USERNAME_RE = /^[A-Za-z0-9._-]+$/;

const roleVariant = (role) => {
  if (role === 'admin') return 'danger';
  if (role === 'operator') return 'info';
  return 'neutral';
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
        <span className="text-xs font-semibold text-slate-700 dark:text-slate-300">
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
      <div className="flex flex-wrap gap-1.5 p-2 rounded-lg bg-slate-50 dark:bg-slate-800/60 border border-slate-200 dark:border-slate-700 min-h-[38px]">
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
        <div className="rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 overflow-hidden">
          <div className="p-2 border-b border-slate-100 dark:border-slate-800 flex items-center gap-2">
            <div className="relative flex-1">
              <Search className="w-3.5 h-3.5 text-slate-400 absolute left-2.5 top-1/2 -translate-y-1/2 pointer-events-none" />
              <input
                type="text"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="Search hospitals by name or code..."
                aria-label="Search facilities"
                className="w-full pl-8 pr-2.5 py-1.5 text-xs rounded-md border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-slate-800 dark:text-slate-100 focus:outline-none focus:ring-1 focus:ring-teal-500"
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
              className="flex-1 px-2.5 py-1 text-xs font-mono rounded border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-800 dark:text-slate-100 focus:outline-none focus:ring-1 focus:ring-teal-500"
            />
            <button
              type="button"
              onClick={addCustom}
              className="inline-flex items-center gap-1 px-2.5 py-1 rounded bg-slate-800 dark:bg-slate-700 text-white text-[11px] font-semibold hover:bg-slate-700 dark:hover:bg-slate-600 cursor-pointer"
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
 * facility-scoping, and deleting IMNID Hub accounts.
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
    must_change_password: true,
  });

  // Edit modal
  const [editingUser, setEditingUser] = useState(null);
  const [editForm, setEditForm] = useState({
    role: 'operator',
    allowed_facilities: ['*'],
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

  const isCreateValid =
    trimmedUsername.length >= 3 &&
    !usernameError &&
    createForm.password.length >= 8 &&
    !createPwError;

  const editPwStrength = getPasswordStrength(editForm.new_password);
  const editPwError =
    editForm.new_password && editForm.new_password.length < 8
      ? 'Reset password must be at least 8 characters.'
      : '';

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
      new_password: '',
      must_change_password: Boolean(u.must_change_password),
    });
  };

  const handleUpdate = async (e) => {
    e.preventDefault();
    if (!editingUser || editPwError) return;
    setSaving(true);
    try {
      const payload = {
        role: editForm.role,
        allowed_facilities: editForm.allowed_facilities.length ? editForm.allowed_facilities : ['*'],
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

  return (
    <div className="bg-white dark:bg-slate-900 rounded-xl border border-slate-200 dark:border-slate-800 shadow-card overflow-hidden">
      <div className="p-5 sm:p-6 border-b border-slate-100 dark:border-slate-800 flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <div className="w-10 h-10 rounded-xl bg-teal-50 dark:bg-teal-950/60 border border-teal-200 dark:border-teal-800 flex items-center justify-center text-teal-700 dark:text-teal-300">
            <Users className="w-5 h-5" />
          </div>
          <div>
            <h2 className="text-base font-bold text-slate-900 dark:text-slate-100">
              {t('users.title', 'User Accounts, Roles & Facility-Scoped RBAC')}
            </h2>
            <p className="text-xs text-slate-500 dark:text-slate-400">
              {t(
                'users.subtitle',
                'Manage administrators, operators, and read-only viewers with facility-code access boundaries (* = all facilities).'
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
              className="pl-8 pr-3 py-1.5 text-xs rounded-lg border border-slate-300 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-slate-800 dark:text-slate-100 focus:outline-none focus:ring-1 focus:ring-teal-500"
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
          <thead className="bg-slate-50 dark:bg-slate-850 border-b border-slate-200 dark:border-slate-800 text-slate-600 dark:text-slate-400 uppercase text-[11px]">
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
              <th className="px-4 py-3">Allowed Facilities</th>
              <th className="px-4 py-3">Security Status</th>
              <th className="px-4 py-3">
                <button
                  type="button"
                  onClick={() => toggleSort('created_at')}
                  className="inline-flex items-center gap-1 hover:text-slate-900 dark:hover:text-white cursor-pointer"
                >
                  <span>Created</span>
                  <ArrowUpDown className="w-3 h-3" />
                </button>
              </th>
              <th className="px-5 py-3 text-right">Actions</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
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
                    className="hover:bg-slate-50/70 dark:hover:bg-slate-850/60 transition-colors"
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
                    </td>
                    <td className="px-4 py-3.5">
                      <Badge variant={roleVariant(u.role)}>{u.role}</Badge>
                    </td>
                    <td className="px-4 py-3.5">
                      <div className="flex flex-wrap gap-1">
                        {facs.map((f) => (
                          <span
                            key={f}
                            className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300 font-mono text-[11px]"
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
                    <td className="px-4 py-3.5 font-mono text-slate-500 tabular-nums">
                      {u.created_at ? String(u.created_at).slice(0, 10) : '—'}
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
        description="Assign an enterprise RBAC role and optional facility-code scope."
        size="md"
      >
        <form onSubmit={handleCreate} className="space-y-4">
          <TextInput
            label="Username"
            required
            value={createForm.username}
            onChange={(e) => setCreateForm({ ...createForm, username: e.target.value })}
            placeholder="e.g. adama_data_clerk"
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
          <Select
            label="Assigned Role"
            value={createForm.role}
            onChange={(e) => setCreateForm({ ...createForm, role: e.target.value })}
            options={ROLE_OPTIONS}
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
        description="Update role, facility scope, or issue an administrative password reset."
        size="md"
      >
        <form onSubmit={handleUpdate} className="space-y-4">
          <Select
            label="Assigned Role"
            value={editForm.role}
            onChange={(e) => setEditForm({ ...editForm, role: e.target.value })}
            options={ROLE_OPTIONS}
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
              disabled={Boolean(editPwError) || saving}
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
