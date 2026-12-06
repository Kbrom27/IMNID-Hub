import React, { useState, useEffect, useCallback } from 'react';
import {
  Users,
  UserPlus,
  Shield,
  Trash2,
  Edit2,
  RefreshCw,
  KeyRound,
  Building2,
} from 'lucide-react';
import { Button, Badge, Modal, TextInput, Select, Checkbox } from '../ui';
import { useAuth } from '../context/AuthContext';
import { useToast } from '../ui/ToastProvider';

const ROLE_OPTIONS = [
  { value: 'admin', label: 'Administrator (Full System & RBAC)' },
  { value: 'operator', label: 'Operator (Run Syncs, Imports & Config)' },
  { value: 'viewer', label: 'Viewer (Read-Only Monitoring)' },
];

const roleVariant = (role) => {
  if (role === 'admin') return 'danger';
  if (role === 'operator') return 'info';
  return 'neutral';
};

const parseFacList = (raw) =>
  String(raw || '')
    .split(',')
    .map((s) => s.trim())
    .filter(Boolean);

/**
 * UserManagementPanel
 * Enterprise RBAC self-service screen for creating, editing, password-resetting,
 * facility-scoping, and deleting IMNID Hub accounts.
 */
const UserManagementPanel = () => {
  const { authHeader, user: currentUser } = useAuth();
  const { showToast } = useToast();

  const [users, setUsers] = useState([]);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);

  // Create modal
  const [showCreate, setShowCreate] = useState(false);
  const [createForm, setCreateForm] = useState({
    username: '',
    password: '',
    role: 'operator',
    allowed_facilities: '*',
    must_change_password: true,
  });

  // Edit modal
  const [editingUser, setEditingUser] = useState(null);
  const [editForm, setEditForm] = useState({
    role: 'operator',
    allowed_facilities: '*',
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
  }, [loadUsers]);

  const handleCreate = async (e) => {
    e.preventDefault();
    setSaving(true);
    try {
      const res = await fetch('/api/auth/users', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...authHeader() },
        body: JSON.stringify({
          username: createForm.username.trim(),
          password: createForm.password,
          role: createForm.role,
          allowed_facilities: parseFacList(createForm.allowed_facilities) || ['*'],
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
        allowed_facilities: '*',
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
      allowed_facilities: (u.allowed_facilities || ['*']).join(', '),
      new_password: '',
      must_change_password: Boolean(u.must_change_password),
    });
  };

  const handleUpdate = async (e) => {
    e.preventDefault();
    if (!editingUser) return;
    setSaving(true);
    try {
      const payload = {
        role: editForm.role,
        allowed_facilities: parseFacList(editForm.allowed_facilities),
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

  return (
    <div className="bg-white dark:bg-slate-900 rounded-xl border border-slate-200 dark:border-slate-800 shadow-card overflow-hidden">
      <div className="p-5 sm:p-6 border-b border-slate-100 dark:border-slate-800 flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <div className="w-10 h-10 rounded-xl bg-teal-50 dark:bg-teal-950/60 border border-teal-200 dark:border-teal-800 flex items-center justify-center text-teal-700 dark:text-teal-300">
            <Users className="w-5 h-5" />
          </div>
          <div>
            <h2 className="text-base font-bold text-slate-900 dark:text-slate-100">
              User Accounts, Roles &amp; Facility-Scoped RBAC
            </h2>
            <p className="text-xs text-slate-500 dark:text-slate-400">
              Manage administrators, operators, and read-only viewers with facility-code access boundaries (`*` = all facilities).
            </p>
          </div>
        </div>
        <div className="flex items-center gap-2">
          <Button
            variant="secondary"
            size="sm"
            icon={<RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />}
            onClick={loadUsers}
            disabled={loading}
          >
            Refresh
          </Button>
          <Button
            variant="primary"
            size="sm"
            icon={<UserPlus className="w-3.5 h-3.5" />}
            onClick={() => setShowCreate(true)}
          >
            New User
          </Button>
        </div>
      </div>

      <div className="overflow-x-auto">
        <table className="w-full text-left text-xs">
          <thead className="bg-slate-50 dark:bg-slate-850 border-b border-slate-200 dark:border-slate-800 text-slate-600 dark:text-slate-400 uppercase text-[11px]">
            <tr>
              <th className="px-5 py-3">Username</th>
              <th className="px-4 py-3">Role</th>
              <th className="px-4 py-3">Allowed Facilities</th>
              <th className="px-4 py-3">Security Status</th>
              <th className="px-4 py-3">Created</th>
              <th className="px-5 py-3 text-right">Actions</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
            {loading ? (
              <tr>
                <td colSpan={6} className="px-5 py-8 text-center text-slate-400">
                  Loading user directory...
                </td>
              </tr>
            ) : users.length === 0 ? (
              <tr>
                <td colSpan={6} className="px-5 py-8 text-center text-slate-400">
                  No user accounts found.
                </td>
              </tr>
            ) : (
              users.map((u) => {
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
        title="Create New User Account"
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
          />
          <TextInput
            label="Initial Password (min 8 characters)"
            type="password"
            required
            value={createForm.password}
            onChange={(e) => setCreateForm({ ...createForm, password: e.target.value })}
            placeholder="Strong temporary password"
          />
          <Select
            label="Assigned Role"
            value={createForm.role}
            onChange={(e) => setCreateForm({ ...createForm, role: e.target.value })}
            options={ROLE_OPTIONS}
          />
          <TextInput
            label="Allowed Facility Codes (comma-separated, or * for all)"
            value={createForm.allowed_facilities}
            onChange={(e) => setCreateForm({ ...createForm, allowed_facilities: e.target.value })}
            placeholder="* or ADMT, MKP"
          />
          <Checkbox
            label="Require password change on first sign-in"
            checked={createForm.must_change_password}
            onChange={(e) => setCreateForm({ ...createForm, must_change_password: e.target.checked })}
          />
          <div className="flex justify-end gap-2 pt-3 border-t border-slate-100 dark:border-slate-800">
            <Button type="button" variant="secondary" onClick={() => setShowCreate(false)} disabled={saving}>
              Cancel
            </Button>
            <Button type="submit" variant="primary" loading={saving} icon={<UserPlus className="w-4 h-4" />}>
              Create Account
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
          <TextInput
            label="Allowed Facility Codes (comma-separated, or * for all)"
            value={editForm.allowed_facilities}
            onChange={(e) => setEditForm({ ...editForm, allowed_facilities: e.target.value })}
            placeholder="* or ADMT, MKP"
          />
          <TextInput
            label="Reset Password (optional — leave blank to keep current)"
            type="password"
            value={editForm.new_password}
            onChange={(e) => setEditForm({ ...editForm, new_password: e.target.value })}
            placeholder="New password (min 8 chars)"
          />
          <Checkbox
            label="Force password change on next login"
            checked={editForm.must_change_password}
            onChange={(e) => setEditForm({ ...editForm, must_change_password: e.target.checked })}
          />
          <div className="flex justify-end gap-2 pt-3 border-t border-slate-100 dark:border-slate-800">
            <Button type="button" variant="secondary" onClick={() => setEditingUser(null)} disabled={saving}>
              Cancel
            </Button>
            <Button type="submit" variant="primary" loading={saving} icon={<Shield className="w-4 h-4" />}>
              Save Changes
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
              Cancel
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
