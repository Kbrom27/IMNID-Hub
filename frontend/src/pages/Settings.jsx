import React, { useState, useEffect } from 'react';
import { useSearchParams } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import { useI18n } from '../context/I18nContext';
import {
  Server,
  Key,
  Save,
  RefreshCw,
  CheckCircle2,
  XCircle,
  Eye,
  EyeOff,
  AlertCircle,
  ShieldAlert,
  ShieldCheck,
  Edit2,
  X,
  Terminal,
  Users
} from 'lucide-react';
import { AdvancedOptionsPanel, Checkbox, FieldLabel, PageHeader, Skeleton } from '../ui';
import UserManagementPanel from './UserManagementPanel';
import AuditLogPanel from './AuditLogPanel';
import useUnsavedChangesGuard from '../hooks/useUnsavedChangesGuard';

const getSystemBadgeStyle = (system) => {
  const s = String(system || '').toLowerCase();
  if (s === 'bahmni') {
    return 'bg-cyan-50 dark:bg-cyan-500/15 border-cyan-200/80 dark:border-cyan-500/30 text-cyan-700 dark:text-cyan-300';
  }
  if (s === 'bahmni_ssh') {
    return 'bg-amber-50 dark:bg-amber-500/15 border-amber-200/80 dark:border-amber-500/30 text-amber-700 dark:text-amber-300';
  }
  if (s.startsWith('dhis2')) {
    return 'bg-blue-50 dark:bg-blue-500/15 border-blue-200/80 dark:border-blue-500/30 text-blue-700 dark:text-blue-300';
  }
  if (s === 'redcap') {
    return 'bg-rose-50 dark:bg-rose-500/15 border-rose-200/80 dark:border-rose-500/30 text-rose-700 dark:text-rose-300';
  }
  if (s === 'fhir_shr' || s === 'openhim' || s === 'mediator') {
    return 'bg-violet-50 dark:bg-violet-500/15 border-violet-200/80 dark:border-violet-500/30 text-violet-700 dark:text-violet-300';
  }
  return 'bg-teal-50 dark:bg-teal-500/15 border-teal-200/80 dark:border-teal-500/30 text-teal-700 dark:text-teal-300';
};

const Settings = () => {
  const { authHeader, isOperator, user } = useAuth();
  const { t } = useI18n();
  const [searchParams, setSearchParams] = useSearchParams();
  const isAdmin = user?.role === 'admin';
  const rawTab = searchParams.get('tab');
  const initialTab = isAdmin && (rawTab === 'users' || rawTab === 'audit') ? rawTab : 'connections';
  const [activeTab, setActiveTabState] = useState(initialTab);

  useEffect(() => {
    const nextTab = isAdmin && (rawTab === 'users' || rawTab === 'audit') ? rawTab : 'connections';
    setActiveTabState(nextTab);
  }, [rawTab, isAdmin]);
  const [connections, setConnections] = useState([]);
  const [dirtySystems, setDirtySystems] = useState(() => new Set());
  const [loading, setLoading] = useState(true);
  const [testResults, setTestResults] = useState({});
  const [testing, setTesting] = useState({});
  const [saving, setSaving] = useState({});
  const [showPassword, setShowPassword] = useState({});
  const [changingSecret, setChangingSecret] = useState({});
  const [showTlsAdvanced, setShowTlsAdvanced] = useState({});
  const [feedback, setFeedback] = useState({});

  useUnsavedChangesGuard(dirtySystems.size > 0);

  const setActiveTab = (tab) => {
    setActiveTabState(tab);
    const next = new URLSearchParams(searchParams);
    if (tab === 'connections') next.delete('tab');
    else next.set('tab', tab);
    setSearchParams(next, { replace: true });
  };

  const loadConnections = async () => {
    try {
      const res = await fetch('/api/settings/connections', { headers: authHeader() });
      if (res.ok) {
        const data = await res.json();
        setConnections(data);
      }
    } catch (e) {
      console.error(e);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadConnections();
  }, []);

  const handleChange = (system, field, value) => {
    setConnections(prev =>
      prev.map(c => (c.system === system ? { ...c, [field]: value, ...(field === 'base_url' ? { configured_url: value } : {}) } : c))
    );
    setDirtySystems(prev => {
      const next = new Set(prev);
      next.add(system);
      return next;
    });
  };

  const getSshPlatformMode = (urlStr) => {
    const s = String(urlStr || '').trim().toLowerCase();
    if (s.includes('mode=windows_docker') || s.includes('mode=windows') || s.includes('mode=win_docker')) {
      return 'windows_docker';
    }
    return s.includes('mode=docker') || s.startsWith('docker:') ? 'docker' : 'centos';
  };

  const isLocalWindowsDockerConn = (conn) => {
    if (!conn || conn.system !== 'bahmni_ssh') return false;
    if (conn.host_os !== 'windows') return false;
    if (getSshPlatformMode(conn.base_url) !== 'windows_docker') return false;
    const raw = String(conn.base_url || '').trim().split('?')[0];
    if (!raw) return false;
    try {
      const normalized = raw.startsWith('ssh://') ? raw : `ssh://${raw.replace(/^https?:\/\//i, '')}`;
      const host = (new URL(normalized).hostname || '').toLowerCase().replace(/^\[|\]$/g, '');
      return host === 'localhost' || host === '127.0.0.1' || host === '::1';
    } catch {
      return false;
    }
  };

  const handleSshPlatformSwitch = (conn, nextMode) => {
    setTestResults(prev => ({ ...prev, [conn.system]: null }));
    setFeedback(prev => ({ ...prev, [conn.system]: null }));
    const raw = String(conn.base_url || '').trim();
    const withoutQuery = raw.split('?')[0].trim();
    let hostPort = '172.16.75.128:22';
    let pathPart = '';

    if (withoutQuery) {
      const normalized = withoutQuery.startsWith('ssh://') ? withoutQuery : `ssh://${withoutQuery.replace(/^https?:\/\//i, '')}`;
      try {
        const u = new URL(normalized);
        hostPort = `${u.hostname || '172.16.75.128'}:${u.port || '22'}`;
        pathPart = (u.pathname || '').replace(/\/+$/, '');
      } catch {
        hostPort = withoutQuery.replace(/^ssh:\/\//i, '').split('/')[0] || '172.16.75.128:22';
      }
    }

    if (nextMode === 'windows_docker' || nextMode === 'docker') {
      const dockerPath =
        !pathPart || pathPart === '/' || pathPart === '/var/www/bahmni_config/openmrs/apps/clinical'
          ? '/auto'
          : pathPart;
      handleChange(conn.system, 'base_url', `ssh://${hostPort}${dockerPath}?mode=${nextMode}`);
    } else {
      const centosPath =
        !pathPart || pathPart === '/' || pathPart === '/auto' || pathPart.startsWith('/docker:')
          ? '/var/www/bahmni_config/openmrs/apps/clinical'
          : pathPart;
      handleChange(conn.system, 'base_url', `ssh://${hostPort}${centosPath}`);
    }
  };

  const testConnection = async (conn) => {
    setTesting(prev => ({ ...prev, [conn.system]: true }));
    setTestResults(prev => ({ ...prev, [conn.system]: null }));
    try {
      const res = await fetch('/api/connections/test', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          ...authHeader()
        },
        body: JSON.stringify({
          system: conn.system,
          base_url: conn.base_url || conn.configured_url || '',
          username: conn.username || '',
          secret: conn.new_secret || '',
          tls_verify: conn.tls_verify !== undefined ? Boolean(conn.tls_verify) : undefined,
          ca_cert_pem: conn.ca_cert_pem && conn.ca_cert_pem.trim() ? conn.ca_cert_pem : undefined,
        })
      });
      const data = await res.json();
      setTestResults(prev => ({ ...prev, [conn.system]: data }));
      if (data && data.status === 'tls_error') {
        setShowTlsAdvanced(prev => ({ ...prev, [conn.system]: true }));
      }
      if (data && data.ok && isOperator && dirtySystems.has(conn.system)) {
        await saveConnection(conn, {
          preserveTestResult: true,
          successMessage: 'Connection verified & saved to vault',
        });
      }
    } catch (e) {
      setTestResults(prev => ({
        ...prev,
        [conn.system]: { ok: false, error: e.message || 'Connection test failed' }
      }));
    } finally {
      setTesting(prev => ({ ...prev, [conn.system]: false }));
    }
  };

  const saveConnection = async (conn, opts = {}) => {
    const { preserveTestResult = false, successMessage = 'Saved & Encrypted' } = opts;
    setSaving(prev => ({ ...prev, [conn.system]: true }));
    setFeedback(prev => ({ ...prev, [conn.system]: null }));
    try {
      const payload = {
        name: conn.name,
        base_url: conn.base_url,
        username: conn.username || '',
        secret: conn.new_secret !== undefined ? conn.new_secret : undefined,
        tls_verify: conn.tls_verify !== undefined ? Boolean(conn.tls_verify) : undefined,
        ca_cert_pem: conn.ca_cert_pem && conn.ca_cert_pem.trim() ? conn.ca_cert_pem : undefined,
      };
      const res = await fetch(`/api/settings/connections/${conn.system}`, {
        method: 'PUT',
        headers: {
          'Content-Type': 'application/json',
          ...authHeader()
        },
        body: JSON.stringify(payload)
      });
      if (res.ok) {
        setFeedback(prev => ({ ...prev, [conn.system]: { success: true, message: successMessage } }));
        if (!preserveTestResult) {
          setTestResults(prev => ({ ...prev, [conn.system]: null }));
        }
        setChangingSecret(prev => ({ ...prev, [conn.system]: false }));
        setDirtySystems(prev => {
          const next = new Set(prev);
          next.delete(conn.system);
          return next;
        });
        await loadConnections();
      } else {
        const err = await res.json().catch(() => ({}));
        setFeedback(prev => ({ ...prev, [conn.system]: { success: false, message: err.detail || 'Save failed' } }));
      }
    } catch (e) {
      setFeedback(prev => ({ ...prev, [conn.system]: { success: false, message: e.message } }));
    } finally {
      setSaving(prev => ({ ...prev, [conn.system]: false }));
    }
  };

  return (
    <div className="space-y-6 w-full">
      <PageHeader
        hero
        accent="teal"
        icon={<Server className="w-5 h-5" />}
        title={t('settings.title', 'Settings, Connections & Access Control')}
        subtitle="Manage encrypted server credentials, TLS certificates, granular user permissions, and security audit trails."
        breadcrumbs={[
          { label: t('nav.overview', 'Overview'), to: '/' },
          { label: 'Administration', to: '/settings' },
        ]}
      />

      {isAdmin && (
        <div
          role="tablist"
          aria-label="Administration sections"
          className="inline-flex flex-wrap gap-1.5 p-1.5 bg-slate-200/55 dark:bg-slate-900/75 rounded-2xl border border-slate-200/80 dark:border-slate-800 shadow-2xs"
        >
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === 'connections'}
            onClick={() => setActiveTab('connections')}
            className={`inline-flex items-center gap-2 px-4 py-2 rounded-xl text-xs font-bold transition-all cursor-pointer ${
              activeTab === 'connections'
                ? 'bg-white dark:bg-[#0e1525] text-teal-700 dark:text-teal-300 shadow-card border border-slate-200/80 dark:border-slate-700/80'
                : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-slate-100'
            }`}
          >
            <Server className="w-4 h-4" />
            <span>{t('settings.tabConnections', 'Server Connections & Credentials Vault')}</span>
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === 'users'}
            onClick={() => setActiveTab('users')}
            className={`inline-flex items-center gap-2 px-4 py-2 rounded-xl text-xs font-bold transition-all cursor-pointer ${
              activeTab === 'users'
                ? 'bg-white dark:bg-[#0e1525] text-teal-700 dark:text-teal-300 shadow-card border border-slate-200/80 dark:border-slate-700/80'
                : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-slate-100'
            }`}
          >
            <Users className="w-4 h-4" />
            <span>{t('settings.tabUsers', 'Users, Roles & Facility Access')}</span>
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === 'audit'}
            onClick={() => setActiveTab('audit')}
            className={`inline-flex items-center gap-2 px-4 py-2 rounded-xl text-xs font-bold transition-all cursor-pointer ${
              activeTab === 'audit'
                ? 'bg-white dark:bg-[#0e1525] text-teal-700 dark:text-teal-300 shadow-card border border-slate-200/80 dark:border-slate-700/80'
                : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-slate-100'
            }`}
          >
            <ShieldCheck className="w-4 h-4" />
            <span>{t('settings.tabAudit', 'Security Audit Trail')}</span>
          </button>
        </div>
      )}

      {isAdmin && activeTab === 'users' ? (
        <UserManagementPanel />
      ) : isAdmin && activeTab === 'audit' ? (
        <AuditLogPanel />
      ) : (
        <>
      {dirtySystems.size > 0 && isOperator && (
        <div className="sticky bottom-3 z-30 p-3.5 rounded-2xl bg-slate-950/95 dark:bg-[#0e1525]/95 text-white border border-amber-400/50 shadow-dropdown backdrop-blur-md flex flex-wrap items-center justify-between gap-3 animate-in fade-in slide-in-from-bottom-3 duration-150">
          <div className="flex items-center gap-2.5 text-xs font-medium">
            <AlertCircle className="w-4 h-4 text-amber-400 shrink-0" />
            <span>
              {t('settings.unsavedWarning', 'You have unsaved credential changes on')}{' '}
              <strong className="text-amber-300">{dirtySystems.size}</strong>{' '}
              {dirtySystems.size === 1 ? 'server card.' : 'server cards.'}
            </span>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={async () => {
                setDirtySystems(new Set());
                setFeedback({});
                await loadConnections();
              }}
              className="px-3 py-1.5 text-xs font-semibold rounded-lg border border-slate-600 text-slate-200 hover:bg-slate-700 transition cursor-pointer"
            >
              Discard Changes
            </button>
            <button
              type="button"
              onClick={async () => {
                const targets = connections.filter((c) => dirtySystems.has(c.system));
                for (const conn of targets) {
                  // Save each dirty connection sequentially to preserve per-card feedback
                  await saveConnection(conn);
                }
              }}
              className="inline-flex items-center gap-1.5 px-3.5 py-1.5 text-xs font-semibold rounded-lg bg-teal-500 hover:bg-teal-400 text-slate-950 transition shadow-xs cursor-pointer"
            >
              <Save className="w-3.5 h-3.5" />
              <span>Save All ({dirtySystems.size})</span>
            </button>
          </div>
        </div>
      )}

      {!isOperator && (
        <div className="p-4 rounded-xl bg-amber-50 dark:bg-amber-950/40 border border-amber-200 dark:border-amber-800 text-amber-800 dark:text-amber-300 text-sm flex items-center gap-2.5">
          <ShieldAlert className="w-5 h-5 flex-shrink-0 text-amber-600 dark:text-amber-400" />
          <span>You are logged in as Viewer. You can test existing connections, but only Admins and Operators can modify credentials.</span>
        </div>
      )}

      {/* Two-column responsive card grid */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-5 lg:gap-6 items-start">
        {loading && connections.length === 0 ? (
          Array.from({ length: 4 }).map((_, idx) => (
            <div
              key={idx}
              className="bg-white dark:bg-slate-900 rounded-xl border border-slate-200 dark:border-slate-800 p-6 space-y-4"
            >
              <div className="flex items-center gap-3">
                <Skeleton variant="circle" width={36} height={36} />
                <div className="flex-1 space-y-2">
                  <Skeleton variant="text" width="45%" height={16} />
                  <Skeleton variant="text" width="30%" height={12} />
                </div>
              </div>
              <Skeleton variant="rect" height={42} />
              <Skeleton variant="rect" height={42} />
              <Skeleton variant="rect" height={42} />
            </div>
          ))
        ) : (
        connections.map((c) => {
          const isTesting = testing[c.system];
          const isSaving = saving[c.system];
          const isDirty = dirtySystems.has(c.system);
          const result = testResults[c.system];
          const feed = feedback[c.system];
          const isPasswordVisible = showPassword[c.system];
          const isEditingSecret = changingSecret[c.system] || !c.has_secret;
          const secretValue = c.new_secret !== undefined ? c.new_secret : '';

          return (
            <div
              key={c.system}
              className={`bg-white dark:bg-[#0e1525] rounded-2xl border shadow-card hover:shadow-card-hover p-5 sm:p-6 flex flex-col justify-between space-y-4 transition-all duration-200 ${
                isDirty
                  ? 'border-amber-400 dark:border-amber-600/80 ring-1 ring-amber-400/20'
                  : 'border-slate-200/90 dark:border-slate-800'
              }`}
            >
              <div className="space-y-4">
                {/* Card Header */}
                <div className="flex items-start justify-between gap-2 border-b border-slate-100 dark:border-slate-800/80 pb-3.5">
                  <div className="flex items-center gap-3">
                    <div className={`w-10 h-10 rounded-xl border flex items-center justify-center flex-shrink-0 ${getSystemBadgeStyle(c.system)}`}>
                      {c.system === 'bahmni_ssh' ? <Terminal className="w-4 h-4" /> : <Server className="w-4 h-4" />}
                    </div>
                    <div>
                      <div className="flex items-center gap-2">
                        <h2 className="text-base font-bold text-slate-900 dark:text-slate-100">{c.name}</h2>
                        {isDirty && (
                          <span className="text-[10px] font-bold px-2 py-0.5 rounded-full bg-amber-100 dark:bg-amber-900/50 text-amber-800 dark:text-amber-200 border border-amber-300 dark:border-amber-700">
                            Unsaved
                          </span>
                        )}
                      </div>
                      <div className="flex items-center gap-2 mt-0.5">
                        <span className="text-[11px] text-slate-400 font-mono">system: {c.system}</span>
                        <span className="text-[10px] font-semibold px-2 py-0.5 rounded-full bg-slate-100 dark:bg-slate-800/90 text-slate-600 dark:text-slate-300 border border-slate-200/70 dark:border-slate-700/70">
                          {c.source === 'vault' ? 'Saved in vault' : 'From environment'}
                        </span>
                      </div>
                    </div>
                  </div>

                  <span className="text-[11px] font-mono text-slate-400">
                    {c.updated_at ? `Updated: ${c.updated_at.slice(0, 10)}` : ''}
                  </span>
                </div>

                {/* Input Fields (13px labels, 14px inputs) */}
                <div className="space-y-3.5">
                  {c.system === 'bahmni_ssh' && (
                    <div>
                      <span className="block text-[13px] font-medium text-slate-700 dark:text-slate-300 mb-1.5">
                        Bahmni Server Platform
                      </span>
                      <div className="grid grid-cols-3 gap-2">
                        <button
                          type="button"
                          disabled={!isOperator}
                          onClick={() => handleSshPlatformSwitch(c, 'centos')}
                          className={`py-2 px-2.5 rounded-lg text-xs font-semibold border transition-all cursor-pointer ${
                            getSshPlatformMode(c.base_url) === 'centos'
                              ? 'bg-teal-600 text-white border-teal-600 shadow-xs'
                              : 'bg-slate-50 dark:bg-slate-800/60 text-slate-700 dark:text-slate-300 border-slate-300 dark:border-slate-700 hover:bg-slate-100 dark:hover:bg-slate-800'
                          }`}
                        >
                          CentOS (Bare-Metal)
                        </button>
                        <button
                          type="button"
                          disabled={!isOperator}
                          onClick={() => handleSshPlatformSwitch(c, 'docker')}
                          className={`py-2 px-2.5 rounded-lg text-xs font-semibold border transition-all cursor-pointer ${
                            getSshPlatformMode(c.base_url) === 'docker'
                              ? 'bg-teal-600 text-white border-teal-600 shadow-xs'
                              : 'bg-slate-50 dark:bg-slate-800/60 text-slate-700 dark:text-slate-300 border-slate-300 dark:border-slate-700 hover:bg-slate-100 dark:hover:bg-slate-800'
                          }`}
                        >
                          Ubuntu (Docker)
                        </button>
                        <button
                          type="button"
                          disabled={!isOperator}
                          onClick={() => handleSshPlatformSwitch(c, 'windows_docker')}
                          className={`py-2 px-2.5 rounded-lg text-xs font-semibold border transition-all cursor-pointer ${
                            getSshPlatformMode(c.base_url) === 'windows_docker'
                              ? 'bg-teal-600 text-white border-teal-600 shadow-xs'
                              : 'bg-slate-50 dark:bg-slate-800/60 text-slate-700 dark:text-slate-300 border-slate-300 dark:border-slate-700 hover:bg-slate-100 dark:hover:bg-slate-800'
                          }`}
                        >
                          Windows (Docker)
                        </button>
                      </div>
                    </div>
                  )}

                  <div className="space-y-1.5">
                    <FieldLabel
                      htmlFor={`settings-${c.system}-url`}
                      label={c.system === 'bahmni_ssh' ? 'SSH Connection' : 'Server URL'}
                      tooltip={
                        c.system === 'bahmni_ssh'
                          ? getSshPlatformMode(c.base_url) === 'windows_docker'
                            ? 'Keep /auto?mode=windows_docker to auto-discover Windows Docker Desktop mounts/containers. On localhost/127.0.0.1 it connects directly via PowerShell & Docker Desktop without SSH password.'
                            : getSshPlatformMode(c.base_url) === 'docker'
                            ? 'Keep /auto?mode=docker to auto-discover Bahmni Docker mounts/volumes/containers over SSH, or specify a host path or docker:<container>:<path>.'
                            : 'Accepts ssh://<host>:<port>/var/www/bahmni_config/openmrs/apps/clinical or a plain IP/hostname (e.g. 172.16.75.128). Used by CM-13, CM-16, and Bahmni DB backups.'
                          : c.system === 'fhir_shr'
                          ? 'External HL7 FHIR R4 Server / Shared Health Record (e.g. HAPI FHIR, National SHR, OpenHIM FHIR channel). Connection test checks /metadata. Leave credentials blank for open sandboxes.'
                          : 'Web address (URL) of this external server or API endpoint.'
                      }
                    />
                    <input
                      id={`settings-${c.system}-url`}
                      type="text"
                      disabled={!isOperator}
                      value={c.base_url || ''}
                      onChange={(e) => handleChange(c.system, 'base_url', e.target.value)}
                      className="w-full h-[42px] px-3.5 bg-slate-50 dark:bg-slate-800/60 border border-slate-200/90 dark:border-slate-700/90 rounded-xl text-slate-800 dark:text-slate-100 font-mono text-xs sm:text-sm focus:bg-white dark:focus:bg-slate-800 focus:outline-none focus:ring-4 focus:border-teal-500 focus:ring-teal-500/15 transition-all"
                      placeholder={
                        c.system === 'dhis2_offline' ? 'http://localhost:8080/dhis' :
                        c.system === 'dhis2_online' ? 'https://imnid.aau.edu.et/dhis' :
                        c.system === 'dhis2_moh' ? 'https://dhis.moh.gov.et' :
                        c.system === 'fhir_shr' ? 'https://hapi.fhir.org/baseR4' :
                        c.system === 'openmrs' ? 'http://localhost/openmrs' :
                        c.system === 'bahmni' ? 'http://localhost:8080/openmrs' :
                        c.system === 'bahmni_ssh'
                          ? (getSshPlatformMode(c.base_url) === 'windows_docker'
                              ? 'ssh://10.0.0.10:22/auto?mode=windows_docker'
                              : getSshPlatformMode(c.base_url) === 'docker'
                              ? 'ssh://10.0.0.10:22/auto?mode=docker'
                              : 'ssh://172.16.75.128:22/var/www/bahmni_config/openmrs/apps/clinical')
                          : 'https://server.example.org'
                      }
                    />
                    {/* Notice if env_url differs from vault */}
                    {c.env_url && (
                      <p className="mt-1 text-[11px] text-slate-500 italic">
                        Differs from .env value ({c.env_url}) (vault is used)
                      </p>
                    )}
                  </div>

                  {c.system !== 'mediator' && (
                    <div className={`grid grid-cols-1 ${c.system !== 'redcap' ? 'sm:grid-cols-2' : ''} gap-3.5 items-start`}>
                      {c.system !== 'redcap' && (
                        <div className="space-y-1.5">
                          <FieldLabel
                            htmlFor={`settings-${c.system}-user`}
                            label="Username / Account"
                          />
                          <input
                            id={`settings-${c.system}-user`}
                            type="text"
                            disabled={!isOperator}
                            value={c.username || ''}
                            onChange={(e) => handleChange(c.system, 'username', e.target.value)}
                            className="w-full h-[42px] px-3.5 bg-slate-50 dark:bg-slate-800/60 border border-slate-300 dark:border-slate-700 rounded-xl text-slate-800 dark:text-slate-100 text-[14px] focus:bg-white dark:focus:bg-slate-800 focus:outline-none focus:ring-1 focus:ring-teal-500"
                            placeholder={
                              c.system === 'bahmni_ssh'
                                ? getSshPlatformMode(c.base_url) === 'windows_docker'
                                  ? 'Administrator'
                                  : getSshPlatformMode(c.base_url) === 'docker'
                                  ? 'ubuntu'
                                  : 'root'
                                : 'admin'
                            }
                          />
                        </div>
                      )}

                      <div className="space-y-1.5">
                        <FieldLabel
                          htmlFor={`settings-${c.system}-secret`}
                          label={
                            c.system === 'redcap'
                              ? 'API Token'
                              : c.system === 'bahmni_ssh'
                              ? 'SSH Password'
                              : 'Password'
                          }
                          tooltip={
                            c.system === 'redcap'
                              ? 'Secret REDCap API token (stored encrypted on the server).'
                              : c.system === 'bahmni_ssh'
                              ? isLocalWindowsDockerConn(c)
                                ? 'SSH password (optional when using Local Windows Docker; stored encrypted).'
                                : 'SSH password for server deployment (stored encrypted).'
                              : 'Account password for this connection (stored encrypted on the server).'
                          }
                        />

                        {c.has_secret && !changingSecret[c.system] ? (
                          <div className="h-[42px] flex items-center justify-between px-3.5 bg-slate-50 dark:bg-slate-800/60 border border-slate-300 dark:border-slate-700 rounded-xl text-[14px]">
                            <span className="font-mono text-slate-600 dark:text-slate-400 select-none">
                              ••••••••••••
                            </span>
                            {isOperator && (
                              <button
                                type="button"
                                onClick={() => setChangingSecret(prev => ({ ...prev, [c.system]: true }))}
                                className="text-xs font-semibold text-teal-600 dark:text-teal-400 hover:text-teal-700 flex items-center gap-1 cursor-pointer"
                              >
                                <Edit2 className="w-3 h-3" />
                                <span>{c.system === 'redcap' ? 'Change token' : 'Change password'}</span>
                              </button>
                            )}
                          </div>
                        ) : (
                          <div className="relative">
                            <input
                              id={`settings-${c.system}-secret`}
                              aria-label={c.system === 'redcap' ? 'API Token' : 'Password'}
                              type={isPasswordVisible ? 'text' : 'password'}
                              disabled={!isOperator}
                              value={secretValue}
                              onChange={(e) => handleChange(c.system, 'new_secret', e.target.value)}
                              placeholder={
                                c.has_secret
                                  ? 'Enter new password to overwrite...'
                                  : isLocalWindowsDockerConn(c)
                                  ? 'Optional — leave blank for local Windows Docker'
                                  : 'Enter password...'
                              }
                              className="w-full h-[42px] pl-3.5 pr-16 bg-slate-50 dark:bg-slate-800/60 border border-slate-300 dark:border-slate-700 rounded-xl text-slate-800 dark:text-slate-100 font-mono text-[14px] focus:bg-white dark:focus:bg-slate-800 focus:outline-none focus:ring-1 focus:ring-teal-500"
                            />
                            <div className="absolute inset-y-0 right-0 pr-2 flex items-center gap-1">
                              {secretValue.length > 0 && (
                                <button
                                  type="button"
                                  onClick={() =>
                                    setShowPassword(prev => ({ ...prev, [c.system]: !prev[c.system] }))
                                  }
                                  className="p-1 text-slate-400 hover:text-slate-600 dark:hover:text-slate-200"
                                  title={isPasswordVisible ? 'Hide' : 'Show'}
                                >
                                  {isPasswordVisible ? <EyeOff className="w-3.5 h-3.5" /> : <Eye className="w-3.5 h-3.5" />}
                                </button>
                              )}
                              {c.has_secret && (
                                <button
                                  type="button"
                                  onClick={() => {
                                    handleChange(c.system, 'new_secret', undefined);
                                    setChangingSecret(prev => ({ ...prev, [c.system]: false }));
                                  }}
                                  className="p-1 text-slate-400 hover:text-slate-600 dark:hover:text-slate-200"
                                  title="Cancel change"
                                >
                                  <X className="w-3.5 h-3.5" />
                                </button>
                              )}
                            </div>
                          </div>
                        )}
                      </div>
                    </div>
                  )}

                  {c.system !== 'bahmni_ssh' && c.system !== 'mediator' && (
                    <AdvancedOptionsPanel
                      title="TLS & CA Certificate Options"
                      hint="Optional HTTPS certificate verification and institutional CA certificate pinning for this connection."
                      isOpen={Boolean(showTlsAdvanced[c.system] || c.tls_verify === false || c.has_ca_cert)}
                      onToggle={(next) =>
                        setShowTlsAdvanced(prev => ({ ...prev, [c.system]: next }))
                      }
                      isModified={Boolean(c.tls_verify === false || c.has_ca_cert || (c.ca_cert_pem || '').trim())}
                      summaryChips={[
                        {
                          label: 'TLS Verify',
                          value: c.tls_verify === false ? 'Disabled' : 'Enabled',
                          modified: c.tls_verify === false,
                        },
                        {
                          label: 'Custom CA',
                          value: c.has_ca_cert || (c.ca_cert_pem || '').trim() ? 'Pinned' : 'System Default',
                          modified: Boolean(c.has_ca_cert || (c.ca_cert_pem || '').trim()),
                        },
                      ]}
                    >
                      <div className="space-y-3">
                        <Checkbox
                          id={`settings-${c.system}-tls-verify`}
                          label="Verify HTTPS/TLS certificates"
                          tooltip="Recommended for public servers. Private hospital LAN servers with self-signed certificates connect automatically unless a custom CA certificate is pinned below."
                          disabled={!isOperator}
                          checked={c.tls_verify !== false}
                          onChange={(e) => handleChange(c.system, 'tls_verify', e.target.checked)}
                        />
                        <div className="space-y-1.5">
                          <FieldLabel
                            label="Custom CA Certificate"
                            tooltip="Optional PEM-format SSL certificate for self-signed or institution-signed HTTPS servers."
                            className="block text-[11px] font-medium text-slate-600 dark:text-slate-300 select-none"
                          />
                          <textarea
                            rows={3}
                            disabled={!isOperator}
                            value={c.ca_cert_pem || ''}
                            onChange={(e) => handleChange(c.system, 'ca_cert_pem', e.target.value)}
                            placeholder={
                              c.has_ca_cert
                                ? 'Custom CA PEM saved in vault (paste new PEM to replace, or leave empty to keep)'
                                : '-----BEGIN CERTIFICATE-----\n...\n-----END CERTIFICATE-----'
                            }
                            className="w-full px-2.5 py-1.5 bg-white dark:bg-slate-900 border border-slate-300 dark:border-slate-700 rounded-md text-[11px] font-mono text-slate-800 dark:text-slate-200 focus:outline-none focus:ring-1 focus:ring-teal-500"
                          />
                        </div>
                      </div>
                    </AdvancedOptionsPanel>
                  )}
                </div>

                {/* Inline Test Result if available */}
                {result && (
                  <div
                    className={`p-3 rounded-lg text-xs flex items-start gap-2.5 ${
                      result.ok
                        ? 'bg-emerald-50 dark:bg-emerald-950/40 text-emerald-800 dark:text-emerald-300 border border-emerald-200 dark:border-emerald-800'
                        : 'bg-rose-50 dark:bg-rose-950/40 text-rose-800 dark:text-rose-300 border border-rose-200 dark:border-rose-800'
                    }`}
                  >
                    {result.ok ? (
                      <CheckCircle2 className="w-4 h-4 text-emerald-600 dark:text-emerald-400 flex-shrink-0 mt-0.5" />
                    ) : (
                      <XCircle className="w-4 h-4 text-rose-600 dark:text-rose-400 flex-shrink-0 mt-0.5" />
                    )}
                    <div className="flex-1">
                      <div className="font-semibold">
                        {result.ok ? `Connection Verified (${result.latency_ms} ms)` : 'Connection Test Failed'}
                      </div>
                      <div className="mt-0.5 text-[11px] opacity-90 break-words">
                        {result.ok
                          ? `Authenticated: ${JSON.stringify(result.details || {})}`
                          : result.error || 'Server unreachable'}
                      </div>
                    </div>
                  </div>
                )}

                {/* Save Feedback Toast */}
                {feed && (
                  <div
                    className={`p-2.5 rounded-lg text-xs font-medium ${
                      feed.success
                        ? 'bg-teal-50 dark:bg-teal-950/40 text-teal-800 dark:text-teal-300 border border-teal-200 dark:border-teal-800'
                        : 'bg-rose-50 dark:bg-rose-950/40 text-rose-800 dark:text-rose-300 border border-rose-200 dark:border-rose-800'
                    }`}
                  >
                    {feed.message}
                  </div>
                )}
              </div>

              {/* Card Footer: Test & Save Buttons */}
              <div className="pt-3.5 border-t border-slate-100 dark:border-slate-800/80 flex items-center justify-between gap-2">
                <button
                  type="button"
                  onClick={() => testConnection(c)}
                  disabled={isTesting}
                  className="flex items-center gap-1.5 px-3.5 py-2 text-xs font-semibold text-teal-700 dark:text-teal-300 bg-teal-50/90 dark:bg-teal-950/40 hover:bg-teal-100 dark:hover:bg-teal-900/60 border border-teal-200/90 dark:border-teal-800/80 rounded-xl transition disabled:opacity-50 cursor-pointer"
                >
                  <RefreshCw className={`w-3.5 h-3.5 ${isTesting ? 'animate-spin' : ''}`} />
                  <span>
                    {isTesting
                      ? (isOperator && isDirty ? 'Testing & Saving...' : 'Testing...')
                      : (isOperator && isDirty ? 'Test & Save' : 'Test Connection')}
                  </span>
                </button>

                {isOperator && (
                  <button
                    type="button"
                    onClick={() => saveConnection(c)}
                    disabled={isSaving}
                    className="flex items-center gap-1.5 px-4 py-2 text-xs font-semibold text-white bg-gradient-to-b from-teal-500 to-teal-600 hover:from-teal-600 hover:to-teal-700 rounded-xl shadow-xs transition disabled:opacity-50 cursor-pointer"
                  >
                    <Save className="w-3.5 h-3.5" />
                    <span>{isSaving ? 'Saving...' : 'Save Vault'}</span>
                  </button>
                )}
              </div>
            </div>
          );
        })
        )}
      </div>
        </>
      )}
    </div>
  );
};

export default Settings;
