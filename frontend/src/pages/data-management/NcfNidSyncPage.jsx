import React, { useState, useEffect, useMemo, useCallback } from 'react';
import { Link } from 'react-router-dom';
import {
  Database,
  Play,
  Eye,
  Search,
  CheckCircle2,
  AlertTriangle,
  XCircle,
  PlusCircle,
  RefreshCw,
  Sliders,
  Calendar,
  Layers,
  ArrowRight,
  HardDrive,
  Globe,
  X,
  Clock,
} from 'lucide-react';
import {
  PageHeader,
  Card,
  CardContent,
  Button,
  TextInput,
  Select,
  Switch,
  AdvancedOptionsPanel,
  JobPanel,
  ConfirmDialog,
  Badge,
  FieldLabel,
  FormSection,
} from '../../ui';
import { useToast } from '../../ui/ToastProvider';
import { useAuth } from '../../context/AuthContext';
import { useDataManagementJob } from './useDataManagementJob';
import { extractErrorMessage } from '../../utils/errors';

const isUnreachableMessage = (msg) => {
  const low = String(msg || '').toLowerCase();
  return (
    low.includes('not reachable') ||
    low.includes('connection refused') ||
    low.includes('max retries exceeded') ||
    low.includes('failed to establish a new connection') ||
    low.includes('newconnectionerror')
  );
};

/**
 * Program Identifiers
 */
const NCF_PROGRAM_ID = 'QYJKpoUeg9F';
const NCF_PROGRAM_NAME = 'Neonatal Care Form (NCF)';
const NID_PROGRAM_ID = 'pLk3Ht2XMKl';
const NID_PROGRAM_NAME = 'Newborn Inpatient Data (NID)';

/**
 * NCF to NID DHIS2 Tracker Sync Page
 * Synchronizes records from Neonatal Care Form (NCF) to Newborn Inpatient Data (NID).
 * Instance selection: Online or Offline (credentials pre-configured in Vault).
 */
const NcfNidSyncPage = () => {
  const { user } = useAuth();
  const isViewer = user?.role === 'viewer';
  const toast = useToast();
  const showToast = useCallback((msg, variant = 'info', title = null) => {
    if (typeof toast?.showToast === 'function') {
      toast.showToast(msg, variant, title);
    } else if (variant === 'error' && typeof toast?.error === 'function') {
      toast.error(msg, title);
    } else if (variant === 'success' && typeof toast?.success === 'function') {
      toast.success(msg, title);
    } else if (variant === 'warning' && typeof toast?.warning === 'function') {
      toast.warning(msg, title);
    } else if (typeof toast?.info === 'function') {
      toast.info(msg, title);
    } else if (typeof toast?.show === 'function') {
      toast.show({ message: msg, variant, title });
    }
  }, [toast]);
  const {
    authHeader,
    vaultConns,
    subscribeToJob,
    activeJobId,
    jobState,
    liveLogs,
    isStreaming,
    cancelActiveJob,
    resetJob,
  } = useDataManagementJob();

  // ── Instance selection (Online vs Offline) ─────────────────────
  const [dhis2Instance, setDhis2Instance] = useState(null);
  const [connecting, setConnecting] = useState(false);
  const [connState, setConnState] = useState({
    connected: false,
    unreachable: false,
    user: '',
    server: '',
    error: '',
  });

  const onlineInfo = vaultConns?.online;
  const offlineInfo = vaultConns?.offline;

  // ── Facility Scope & Filters ───────────────────────────────────
  const [orgUnits, setOrgUnits] = useState([]);
  const [orgMode, setOrgMode] = useState('ALL'); // 'ALL' or 'SPECIFIC'
  const [selectedOu, setSelectedOu] = useState('');
  const [searchQuery, setSearchQuery] = useState('');
  const [startDate, setStartDate] = useState('');
  const [endDate, setEndDate] = useState('');

  // ── Options state ─────────────────────────────────────────────
  const [verbose, setVerbose] = useState(false);
  const [showOverrides, setShowOverrides] = useState(false);
  const [customUrl, setCustomUrl] = useState('');
  const [customUser, setCustomUser] = useState('');
  const [customPass, setCustomPass] = useState('');

  const [showConfirm, setShowConfirm] = useState(false);
  const [loading, setLoading] = useState(false);

  // Connect & Load Org Units for the chosen instance
  const handleLoadOrgUnits = useCallback(async (targetInstance = dhis2Instance) => {
    setConnecting(true);
    setConnState({ connected: false, unreachable: false, user: '', server: '', error: '' });

    try {
      const payload = { system: targetInstance };
      if (showOverrides && customUrl) payload.server = customUrl;
      if (showOverrides && customUser) payload.username = customUser;
      if (showOverrides && customPass) payload.password = customPass;

      const res = await fetch('/api/data-management/ncf-nid/connect', {
        method: 'POST',
        headers: { ...authHeader(), 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });

      const data = await res.json().catch(() => ({}));
      if (data.unreachable) {
        setOrgUnits([]);
        setSelectedOu('');
        setSearchQuery('');
        setConnState({
          connected: false,
          unreachable: true,
          user: '',
          server: '',
          error: '',
        });
        return;
      }
      if (!res.ok || !data.ok) {
        const msg = data.error || data.detail || 'Connection failed';
        if (isUnreachableMessage(msg)) {
          setOrgUnits([]);
          setSelectedOu('');
          setSearchQuery('');
          setConnState({
            connected: false,
            unreachable: true,
            user: '',
            server: '',
            error: '',
          });
          return;
        }
        throw new Error(msg);
      }

      const list = data.org_units || [];
      setOrgUnits(list);
      setConnState({
        connected: true,
        unreachable: false,
        user: data.user,
        server: data.server,
        error: '',
      });

      if (list.length > 0) {
        setSelectedOu((prev) => (prev && list.some((ou) => ou.id === prev) ? prev : ''));
      }
    } catch (err) {
      const msg = err?.message || 'Connection failed';
      setOrgUnits([]);
      setSelectedOu('');
      setSearchQuery('');
      if (isUnreachableMessage(msg)) {
        setConnState({
          connected: false,
          unreachable: true,
          user: '',
          server: '',
          error: '',
        });
        return;
      }
      setConnState({
        connected: false,
        unreachable: false,
        user: '',
        server: '',
        error: msg,
      });
      showToast(msg, 'error');
    } finally {
      setConnecting(false);
    }
  }, [dhis2Instance, showOverrides, customUrl, customUser, customPass, authHeader, showToast]);

  // Auto-connect and load org units when instance changes (only if selected)
  useEffect(() => {
    if (dhis2Instance) {
      handleLoadOrgUnits(dhis2Instance);
    } else {
      setOrgUnits([]);
      setConnState({ connected: false, unreachable: false, user: '', server: '', error: '' });
    }
  }, [dhis2Instance, handleLoadOrgUnits]);

  // Filter org units based on search input
  const filteredOrgUnits = useMemo(() => {
    if (!searchQuery.trim()) return orgUnits;
    const q = searchQuery.toLowerCase();
    return orgUnits.filter(
      (ou) =>
        ou.name?.toLowerCase().includes(q) ||
        ou.displayName?.toLowerCase().includes(q) ||
        ou.id?.toLowerCase().includes(q)
    );
  }, [orgUnits, searchQuery]);

  // Quick Date Range Presets
  const applyDatePreset = (preset) => {
    const today = new Date();
    const pad = (n) => String(n).padStart(2, '0');
    const fmt = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;

    if (preset === 'all') {
      setStartDate('');
      setEndDate('');
    } else if (preset === 'last30') {
      const d = new Date();
      d.setDate(d.getDate() - 30);
      setStartDate(fmt(d));
      setEndDate(fmt(today));
    } else if (preset === 'month') {
      const d = new Date(today.getFullYear(), today.getMonth(), 1);
      setStartDate(fmt(d));
      setEndDate(fmt(today));
    } else if (preset === 'year') {
      const d = new Date(today.getFullYear(), 0, 1);
      setStartDate(fmt(d));
      setEndDate(fmt(today));
    }
  };

  const validateInputs = () => {
    if (!dhis2Instance) {
      showToast('Please select a target DHIS2 instance (Online or Offline).', 'warning');
      return false;
    }
    if (orgMode === 'SPECIFIC' && !selectedOu) {
      showToast('Please select a specific organization unit from the list.', 'warning');
      return false;
    }
    if (startDate && endDate && startDate > endDate) {
      showToast('Start Date must be before or equal to End Date', 'error');
      return false;
    }
    return true;
  };

  const executeSync = async (isDryRun) => {
    if (!validateInputs()) return;

    setLoading(true);
    try {
      const endpoint = isDryRun
        ? '/api/data-management/ncf-nid-sync/dry-run'
        : '/api/data-management/ncf-nid-sync/run';

      const targetOu = orgMode === 'ALL' ? null : selectedOu || null;

      const payload = {
        system: dhis2Instance,
        org_unit_id: targetOu,
        start_date: startDate || '',
        end_date: endDate || '',
        dry_run: isDryRun,
        verbose: verbose,
      };

      if (showOverrides) {
        if (customUrl) payload.dhis2_url = customUrl;
        if (customUser) payload.username = customUser;
        if (customPass) payload.password = customPass;
      }

      const res = await fetch(endpoint, {
        method: 'POST',
        headers: { ...authHeader(), 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });

      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(extractErrorMessage(data, 'Failed to submit NCF to NID sync job'));

      subscribeToJob(data.job_id);
      showToast(
        isDryRun
          ? `NCF to NID preview job #${data.job_id} submitted`
          : `Started NCF to NID sync job #${data.job_id}`,
        'info'
      );
    } catch (err) {
      showToast(err.message, 'error');
    } finally {
      setLoading(false);
      setShowConfirm(false);
    }
  };

  const counters = jobState?.meta?.counters || null;
  const activeDhisConn = dhis2Instance === 'dhis2_offline' ? offlineInfo : onlineInfo;
  const instanceName = dhis2Instance === 'dhis2_offline' ? 'Offline DHIS2' : 'Online DHIS2';
  const selectedFacilityObj = orgUnits.find((o) => o.id === selectedOu);
  const facilityDisplayName = orgMode === 'ALL'
    ? 'All Accessible Facilities'
    : selectedFacilityObj?.displayName || selectedFacilityObj?.name || selectedOu;

  return (
    <div className="space-y-6 w-full">
      <PageHeader
        title="NCF to NID Sync"
        breadcrumbs={[
          { label: 'Data Management', href: '/data-management' },
          { label: 'NCF to NID Sync' },
        ]}
        actions={
          <Link
            to="/data-management/dhis2-sync-scheduler?task_type=ncf_to_nid"
            className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold rounded-lg border border-teal-200 dark:border-teal-800 bg-teal-50/70 dark:bg-teal-950/40 text-teal-700 dark:text-teal-300 hover:bg-teal-100 dark:hover:bg-teal-900/50 transition-colors"
          >
            <Clock className="w-3.5 h-3.5" />
            Schedule Sync
          </Link>
        }
      />

      <Card>
        <CardContent className="space-y-5">
          {/* Step 1: Target Instance & Facility Scope */}
          <FormSection
            step="1"
            title="DHIS2 Instance & Facility Scope"
            action={
              <Button
                variant="ghost"
                size="sm"
                icon={<RefreshCw className={`w-3.5 h-3.5 ${connecting ? 'animate-spin' : ''}`} />}
                loading={connecting}
                disabled={connecting || !dhis2Instance}
                onClick={() => dhis2Instance && handleLoadOrgUnits(dhis2Instance)}
                className="text-xs h-7"
              >
                Reload Facilities
              </Button>
            }
          >
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <button
                type="button"
                onClick={() => setDhis2Instance('dhis2_offline')}
                className={`p-3 rounded-lg border text-left flex items-center justify-between transition-all ${
                  dhis2Instance === 'dhis2_offline'
                    ? 'border-teal-500 bg-teal-50/70 dark:bg-teal-950/30 ring-1 ring-teal-500'
                    : 'border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/60 hover:bg-slate-50 dark:hover:bg-slate-800/60'
                }`}
              >
                <div className="flex items-center gap-2.5 min-w-0">
                  <HardDrive className="w-4 h-4 text-amber-500 shrink-0" />
                  <div className="min-w-0">
                    <span className="font-semibold text-xs text-slate-800 dark:text-slate-100 block">Offline DHIS2</span>
                    <span className="font-mono text-[10px] text-slate-500 truncate block max-w-[220px]">
                      {offlineInfo?.effective_url || 'http://localhost:8080'}
                    </span>
                  </div>
                </div>
                <span className="text-[10px] font-medium px-1.5 py-0.5 rounded bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-400 shrink-0">
                  {offlineInfo?.source === 'env' ? 'Env' : 'Vault'}
                </span>
              </button>

              <button
                type="button"
                onClick={() => setDhis2Instance('dhis2_online')}
                className={`p-3 rounded-lg border text-left flex items-center justify-between transition-all ${
                  dhis2Instance === 'dhis2_online'
                    ? 'border-teal-500 bg-teal-50/70 dark:bg-teal-950/30 ring-1 ring-teal-500'
                    : 'border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/60 hover:bg-slate-50 dark:hover:bg-slate-800/60'
                }`}
              >
                <div className="flex items-center gap-2.5 min-w-0">
                  <Globe className="w-4 h-4 text-emerald-600 shrink-0" />
                  <div className="min-w-0">
                    <span className="font-semibold text-xs text-slate-800 dark:text-slate-100 block">Online DHIS2</span>
                    <span className="font-mono text-[10px] text-slate-500 truncate block max-w-[220px]">
                      {onlineInfo?.effective_url || 'https://central.dhis2.org'}
                    </span>
                  </div>
                </div>
                <span className="text-[10px] font-medium px-1.5 py-0.5 rounded bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-400 shrink-0">
                  {onlineInfo?.source === 'env' ? 'Env' : 'Vault'}
                </span>
              </button>
            </div>

            {/* Connection Status Pill */}
            {connState.connected ? (
              <div className="flex items-center gap-2 text-xs text-emerald-700 dark:text-emerald-400 font-medium bg-emerald-50/60 dark:bg-emerald-950/20 px-3 py-1.5 rounded-lg border border-emerald-200 dark:border-emerald-900/30">
                <CheckCircle2 className="w-3.5 h-3.5 shrink-0" />
                <span>
                  Connected as <strong>{connState.user}</strong> ({orgUnits.length} facilities loaded)
                </span>
              </div>
            ) : connState.error ? (
              <div className="flex items-center gap-2 text-xs text-rose-600 dark:text-rose-400 font-medium bg-rose-50/60 dark:bg-rose-950/20 px-3 py-1.5 rounded-lg border border-rose-200 dark:border-rose-900/30">
                <XCircle className="w-3.5 h-3.5 shrink-0" />
                <span>{connState.error}</span>
              </div>
            ) : null}

            {/* Program Transformation Banner */}
            <div className="p-2.5 rounded-lg bg-white dark:bg-slate-900/50 border border-slate-200/80 dark:border-slate-800 flex flex-col sm:flex-row sm:items-center justify-between gap-2">
              <div className="flex items-center gap-2 text-xs font-medium text-slate-800 dark:text-slate-200">
                <span className="font-semibold">{NCF_PROGRAM_NAME}</span>
                <ArrowRight className="w-3.5 h-3.5 text-teal-600 dark:text-teal-400 shrink-0" />
                <span className="font-semibold">{NID_PROGRAM_NAME}</span>
              </div>
              <div className="text-[11px] text-slate-500 font-mono">
                Key: Record ID (Xam97lYmJB7 ↔ UGwDTPoObkT)
              </div>
            </div>

            <div className={`grid grid-cols-1 ${orgMode === 'SPECIFIC' ? 'md:grid-cols-3' : 'md:grid-cols-2'} gap-4 items-start`}>
              <Select
                label="Organization Unit Scope"
                tooltip={`Run ${NCF_PROGRAM_NAME} → ${NID_PROGRAM_NAME} sync for all accessible facilities or focus on one specific facility.`}
                value={orgMode}
                onChange={(e) => setOrgMode(e.target.value)}
                options={[
                  { value: 'ALL', label: 'All Accessible Facilities' },
                  { value: 'SPECIFIC', label: 'Specific Organization Unit' },
                ]}
              />

              {orgMode === 'ALL' && (
                <div className="md:pt-6">
                  <Switch
                    id="verbose_toggle"
                    label="Verbose Diagnostic Logging"
                    tooltip="Stream detailed field-by-field transformation traces into the job log."
                    checked={verbose}
                    onChange={setVerbose}
                  />
                </div>
              )}

              {orgMode === 'SPECIFIC' && (
                <TextInput
                  id="ncf_facility_search"
                  label="Search Facilities"
                  placeholder="Filter by facility name or UID..."
                  leadingIcon={<Search className="w-4 h-4 text-teal-600" />}
                  trailingIcon={
                    searchQuery ? (
                      <button
                        type="button"
                        onClick={() => setSearchQuery('')}
                        className="text-slate-400 hover:text-slate-600 dark:hover:text-slate-200"
                      >
                        <X className="w-3.5 h-3.5" />
                      </button>
                    ) : null
                  }
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                  disabled={connecting || orgUnits.length === 0}
                />
              )}

              {orgMode === 'SPECIFIC' && (
                <Select
                  label={`Target Facility (${filteredOrgUnits.length} available)`}
                  value={selectedOu}
                  onChange={(e) => setSelectedOu(e.target.value)}
                  disabled={connecting || orgUnits.length === 0}
                  options={
                    filteredOrgUnits.length > 0
                      ? [
                          { value: '', label: '— Select a facility —' },
                          ...filteredOrgUnits.map((o) => ({
                            value: o.id,
                            label: `${o.display || o.displayName || o.name} (${o.id})`,
                          })),
                        ]
                      : [
                          {
                            value: '',
                            label: connecting ? 'Loading facilities...' : 'No facilities loaded',
                          },
                        ]
                  }
                />
              )}
            </div>
          </FormSection>

          {/* Step 2: Enrollment Date Range */}
          <FormSection
            step="2"
            title="Enrollment Date Range"
            icon={<Calendar className="w-3.5 h-3.5" />}
            action={
              <>
                <span className="text-slate-400 text-[11px] font-medium">Presets:</span>
                {['all', 'last30', 'month', 'year'].map((p) => (
                  <button
                    key={p}
                    type="button"
                    onClick={() => applyDatePreset(p)}
                    className="px-2 py-0.5 rounded text-[11px] bg-white dark:bg-slate-800 hover:bg-slate-200 dark:hover:bg-slate-700 text-slate-700 dark:text-slate-300 border border-slate-200/80 dark:border-slate-700 transition cursor-pointer"
                  >
                    {p === 'all' ? 'All Time' : p === 'last30' ? 'Last 30 Days' : p === 'month' ? 'This Month' : 'This Year'}
                  </button>
                ))}
              </>
            }
          >
            <div className={`grid grid-cols-1 ${orgMode === 'SPECIFIC' ? 'md:grid-cols-3' : 'sm:grid-cols-2'} gap-4 items-start`}>
              <TextInput
                type="date"
                label="Start Date"
                tooltip="Optional earliest enrollment date to include."
                value={startDate}
                onChange={(e) => setStartDate(e.target.value)}
              />
              <TextInput
                type="date"
                label="End Date"
                tooltip="Optional latest enrollment date to include."
                value={endDate}
                onChange={(e) => setEndDate(e.target.value)}
              />
              {orgMode === 'SPECIFIC' && (
                <div className="md:pt-6">
                  <Switch
                    id="verbose_toggle"
                    label="Verbose Diagnostic Logging"
                    tooltip="Stream detailed field-by-field transformation traces into the job log."
                    checked={verbose}
                    onChange={setVerbose}
                  />
                </div>
              )}
            </div>
          </FormSection>

          {/* Overrides */}
          <AdvancedOptionsPanel
            title="Custom DHIS2 Endpoint Overrides"
            hint="Optional per-run DHIS2 URL and credentials override. Uses your Settings vault connection by default."
            isOpen={showOverrides}
            onToggle={setShowOverrides}
            isModified={Boolean(customUrl || customUser || customPass)}
            onReset={() => {
              setCustomUrl('');
              setCustomUser('');
              setCustomPass('');
            }}
            summaryChips={[
              {
                label: 'DHIS2 URL',
                value: customUrl || activeDhisConn?.base_url || 'Settings Vault',
                modified: Boolean(customUrl),
              },
              {
                label: 'Username',
                value: customUser || activeDhisConn?.username || 'Saved',
                modified: Boolean(customUser || customPass),
              },
            ]}
          >
            <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
              <TextInput
                label="Custom DHIS2 URL"
                placeholder={activeDhisConn?.base_url || 'http://localhost:8080'}
                value={customUrl}
                onChange={(e) => setCustomUrl(e.target.value)}
              />
              <TextInput
                label="Custom DHIS2 Username"
                placeholder={activeDhisConn?.username || 'admin'}
                value={customUser}
                onChange={(e) => setCustomUser(e.target.value)}
              />
              <TextInput
                type="password"
                label="Custom DHIS2 Password"
                placeholder="••••••••"
                value={customPass}
                onChange={(e) => setCustomPass(e.target.value)}
              />
            </div>
          </AdvancedOptionsPanel>

          {/* Action Buttons Centered */}
          <div className="flex items-center justify-center gap-3 pt-2">
            <Button
              variant="secondary"
              icon={<Eye className="w-4 h-4 mr-1.5 text-slate-600" />}
              loading={loading}
              disabled={isViewer || loading || !dhis2Instance}
              onClick={() => executeSync(true)}
            >
              Validate & Preview (Dry-Run)
            </Button>
            <Button
              variant="primary"
              icon={<Play className="w-4 h-4 mr-1.5" />}
              loading={loading}
              disabled={isViewer || loading || !dhis2Instance}
              onClick={() => {
                if (validateInputs()) {
                  setShowConfirm(true);
                }
              }}
            >
              Start NCF to NID Sync
            </Button>
          </div>
        </CardContent>
      </Card>

      {/* Metrics Counters */}
      {counters && (
        <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
          <div className="p-3.5 rounded-xl border border-emerald-200 dark:border-emerald-900/50 bg-emerald-50/70 dark:bg-emerald-950/20">
            <div className="flex items-center justify-between">
              <span className="text-xs uppercase tracking-wider font-semibold text-emerald-800 dark:text-emerald-300">
                Updated
              </span>
              <CheckCircle2 className="w-4 h-4 text-emerald-600 dark:text-emerald-400" />
            </div>
            <div className="text-2xl font-bold font-mono text-emerald-700 dark:text-emerald-400 mt-1">
              {counters.updated ?? 0}
            </div>
          </div>

          <div className="p-3.5 rounded-xl border border-sky-200 dark:border-sky-900/50 bg-sky-50/70 dark:bg-sky-950/20">
            <div className="flex items-center justify-between">
              <span className="text-xs uppercase tracking-wider font-semibold text-sky-800 dark:text-sky-300">
                Created
              </span>
              <PlusCircle className="w-4 h-4 text-sky-600 dark:text-sky-400" />
            </div>
            <div className="text-2xl font-bold font-mono tabular-nums text-sky-700 dark:text-sky-400 mt-1">
              {counters.created ?? 0}
            </div>
          </div>

          <div className="p-3.5 rounded-xl border border-amber-200 dark:border-amber-900/50 bg-amber-50/70 dark:bg-amber-950/20">
            <div className="flex items-center justify-between">
              <span className="text-xs uppercase tracking-wider font-semibold text-amber-800 dark:text-amber-300">
                Skipped
              </span>
              <AlertTriangle className="w-4 h-4 text-amber-600 dark:text-amber-400" />
            </div>
            <div className="text-2xl font-bold font-mono text-amber-700 dark:text-amber-400 mt-1">
              {counters.skipped ?? 0}
            </div>
          </div>

          <div className="p-3.5 rounded-xl border border-rose-200 dark:border-rose-900/50 bg-rose-50/70 dark:bg-rose-950/20">
            <div className="flex items-center justify-between">
              <span className="text-xs uppercase tracking-wider font-semibold text-rose-800 dark:text-rose-300">
                Errors
              </span>
              <XCircle className="w-4 h-4 text-rose-600 dark:text-rose-400" />
            </div>
            <div className="text-2xl font-bold font-mono text-rose-700 dark:text-rose-400 mt-1">
              {counters.errors ?? 0}
            </div>
          </div>
        </div>
      )}

      {/* Live Job & Log Panel */}
      <JobPanel
        jobId={activeJobId}
        jobState={jobState}
        logs={liveLogs}
        isStreaming={isStreaming}
        onCancel={cancelActiveJob}
        onReset={resetJob}
        title="NCF to NID Sync Progress"
      />

      {/* Confirmation Dialog */}
      <ConfirmDialog
        open={showConfirm}
        targetSystem={dhis2Instance}
        title="Confirm NCF to NID Sync"
        message={`This will execute real intra-system synchronization of Neonatal Care Form records into Newborn Inpatient Data on ${instanceName} for "${facilityDisplayName}". Do you want to proceed?`}
        confirmText="Confirm & Synchronize"
        onConfirm={() => executeSync(false)}
        onCancel={() => setShowConfirm(false)}
      />
    </div>
  );
};

export default NcfNidSyncPage;
