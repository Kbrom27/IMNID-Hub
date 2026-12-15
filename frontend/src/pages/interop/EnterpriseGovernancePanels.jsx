import React, { useState, useEffect, useCallback } from 'react';
import {
  BarChart3,
  Building2,
  BookOpen,
  ShieldCheck,
  Bell,
  RefreshCw,
  Trash2,
  Download,
  Plus,
  Send,
  Database,
  Lock,
  ExternalLink,
  CheckCircle2,
  AlertTriangle,
  FileJson,
  Upload,
} from 'lucide-react';
import {
  Card,
  CardHeader,
  CardTitle,
  CardDescription,
  CardContent,
  Button,
  Badge,
  TextInput,
  Select,
  ConfirmDialog,
  TrendBarAreaChart,
  HorizontalBreakdownChart,
} from '../../ui';
import { useAuth } from '../../context/AuthContext';
import { useToast } from '../../ui/ToastProvider';

const TABS = [
  { id: 'fhir_r4', label: 'HL7 FHIR R4 & SHR', icon: FileJson },
  { id: 'analytics', label: 'Analytics & Prometheus', icon: BarChart3 },
  { id: 'facilities', label: 'Facility Registry (DHIS2 / MFR)', icon: Building2 },
  { id: 'terminology', label: 'Terminology / OCL & ConceptMap', icon: BookOpen },
  { id: 'phi_watermarks', label: 'Delta Watermarks & PHI Protection', icon: Lock },
  { id: 'alerts_openhim', label: 'Alerts, OpenHIM mTLS & Access', icon: Bell },
];

const EnterpriseGovernancePanels = () => {
  const { authHeader, user, isViewer } = useAuth();
  const { showToast } = useToast();
  const isAdmin = user?.role === 'admin';

  const [tab, setTab] = useState('fhir_r4');
  const [loading, setLoading] = useState(false);

  // HL7 FHIR R4 & SHR
  const [fhirInfo, setFhirInfo] = useState(null);
  const [fhirValidation, setFhirValidation] = useState(null);
  const [fhirBusy, setFhirBusy] = useState(false);
  const [shrPushResult, setShrPushResult] = useState(null);

  // Analytics & Metrics
  const [analytics, setAnalytics] = useState(null);
  const [openhimCfg, setOpenhimCfg] = useState(null);

  // Facility Registry
  const [facilities, setFacilities] = useState([]);
  const [newFac, setNewFac] = useState({ name: '', code: '', dhis2_org_unit_id: '', mfr_code: '' });
  const [mfrUrl, setMfrUrl] = useState('');

  // Terminology & OCL
  const [bindings, setBindings] = useState([]);
  const [newBinding, setNewBinding] = useState({
    source_system: 'CIEL',
    source_code: '',
    source_display: '',
    dhis2_data_element_uid: '',
    dhis2_field_name: '',
  });
  const [oclForm, setOclForm] = useState({
    org: 'CIEL',
    source: 'CIEL',
    resource_type: 'sources',
    ocl_url: '',
    token: '',
  });

  // Watermarks & PHI
  const [watermarks, setWatermarks] = useState([]);
  const [phiStatus, setPhiStatus] = useState(null);

  // Alerts, OpenHIM Registration & Facility-Scoped RBAC
  const [alerts, setAlerts] = useState([]);
  const [newAlert, setNewAlert] = useState({
    name: '',
    channel_type: 'webhook',
    target: '',
    secret: '',
    error_rate_threshold: 0.2,
  });
  const [openhimReg, setOpenhimReg] = useState({ core_url: '', username: '', password: '' });
  const [registeringOpenhim, setRegisteringOpenhim] = useState(false);
  const [usersList, setUsersList] = useState([]);
  const [userFacDraft, setUserFacDraft] = useState({});
  const [confirmAction, setConfirmAction] = useState(null);

  const loadData = useCallback(async () => {
    setLoading(true);
    try {
      const headers = authHeader();
      const [anRes, facRes, termRes, wmRes, phiRes, alRes, ohRes, fhirRes] = await Promise.all([
        fetch('/api/v1/interop/analytics', { headers }),
        fetch('/api/v1/interop/facilities', { headers }),
        fetch('/api/v1/interop/terminology', { headers }),
        fetch('/api/v1/interop/watermarks', { headers }),
        fetch('/api/v1/interop/phi/status', { headers }),
        fetch('/api/v1/interop/alerts', { headers }),
        fetch('/api/v1/interop/openhim/config', { headers }),
        fetch('/api/v1/interop/fhir/bundle/latest/info', { headers }),
      ]);
      if (anRes.ok) setAnalytics(await anRes.json());
      if (facRes.ok) setFacilities((await facRes.json()).facilities || []);
      if (termRes.ok) setBindings((await termRes.json()).bindings || []);
      if (wmRes.ok) setWatermarks((await wmRes.json()).watermarks || []);
      if (phiRes.ok) setPhiStatus(await phiRes.json());
      if (alRes.ok) setAlerts((await alRes.json()).channels || []);
      if (ohRes.ok) setOpenhimCfg(await ohRes.json());
      if (fhirRes.ok) setFhirInfo(await fhirRes.json());

      if (isAdmin) {
        const uRes = await fetch('/api/auth/users', { headers });
        if (uRes.ok) {
          const uData = await uRes.json();
          const list = uData.users || [];
          setUsersList(list);
          const draft = {};
          list.forEach((u) => {
            draft[u.id] = (u.allowed_facilities || ['*']).join(', ');
          });
          setUserFacDraft(draft);
        }
      }
    } catch (err) {
      console.error('Governance load error:', err);
    } finally {
      setLoading(false);
    }
  }, [authHeader, isAdmin]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  const callJson = async (url, method = 'POST', body = undefined) => {
    const res = await fetch(url, {
      method,
      headers: { ...(body !== undefined ? { 'Content-Type': 'application/json' } : {}), ...authHeader() },
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      if (data?.detail && typeof data.detail === 'object') {
        if (data.detail.validation) setFhirValidation(data.detail.validation);
        throw new Error(data.detail.message || JSON.stringify(data.detail));
      }
      throw new Error(data.detail || `Request failed (${res.status})`);
    }
    return data;
  };

  const handleDownloadLatestBundle = async () => {
    try {
      const res = await fetch('/api/v1/interop/fhir/bundle/latest', { headers: authHeader() });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.detail || 'No FHIR R4 Bundle generated yet (export in FHIR JSON format or enable Emit FHIR R4 Bundle on sync).');
      }
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = fhirInfo?.filename || 'imnid_fhir_r4_bundle.fhir.json';
      a.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      showToast(err.message, 'error');
    }
  };

  const handleDownloadLatestNdjson = async () => {
    try {
      const res = await fetch('/api/v1/interop/fhir/bundle/latest/ndjson', { headers: authHeader() });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.detail || 'No FHIR R4 Bundle available to convert to Bulk NDJSON.');
      }
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = 'imnid_fhir_r4_bulk.ndjson.zip';
      a.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      showToast(err.message, 'error');
    }
  };

  const handleDownloadAuditEvents = async () => {
    try {
      const res = await fetch('/api/v1/interop/fhir/audit-events?limit=200', { headers: authHeader() });
      if (!res.ok) throw new Error(`AuditEvent export failed (${res.status})`);
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = 'imnid_fhir_r4_audit_events.json';
      a.click();
      URL.revokeObjectURL(url);
      showToast('Exported HL7 FHIR R4 AuditEvent Bundle.', 'success');
    } catch (err) {
      showToast(err.message, 'error');
    }
  };

  const handleValidateFhirBundle = async ({ remote = false, bundle = null } = {}) => {
    setFhirBusy(true);
    try {
      const qs = remote ? '?remote=true' : '';
      const data = await callJson(`/api/v1/interop/fhir/validate${qs}`, 'POST', bundle || {});
      setFhirValidation(data);
      showToast(
        data.valid
          ? `FHIR R4 Validation PASSED (${data.total_entries} resources, 0 errors, ${data.warnings} warning(s)).`
          : `FHIR R4 Validation found ${data.errors} error(s) and ${data.warnings} warning(s).`,
        data.valid ? 'success' : 'error'
      );
    } catch (err) {
      showToast(err.message, 'error');
    } finally {
      setFhirBusy(false);
    }
  };

  const handleValidateUploadedBundle = async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    try {
      const parsed = JSON.parse(await file.text());
      await handleValidateFhirBundle({ remote: false, bundle: parsed });
    } catch (err) {
      showToast(`Invalid JSON file: ${err.message}`, 'error');
    } finally {
      e.target.value = '';
    }
  };

  const handlePushFhirShr = async () => {
    setFhirBusy(true);
    setShrPushResult(null);
    try {
      const res = await callJson('/api/v1/interop/fhir/push', 'POST', {});
      setShrPushResult(res);
      showToast(`Pushed ${res.total_entries} FHIR R4 resources to ${res.target_url}.`, 'success');
    } catch (err) {
      showToast(typeof err.message === 'string' ? err.message : 'FHIR SHR push failed', 'error');
    } finally {
      setFhirBusy(false);
    }
  };

  const handleExportConceptMap = async () => {
    try {
      const data = await callJson('/api/v1/interop/terminology/concept-map', 'GET');
      const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/fhir+json' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = 'imnid_fhir_concept_map.json';
      a.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      showToast(err.message, 'error');
    }
  };

  const handleImportConceptMapFile = async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    try {
      const text = await file.text();
      const parsed = JSON.parse(text);
      const res = await callJson('/api/v1/interop/terminology/concept-map', 'POST', parsed);
      showToast(`Imported ${res.imported} ConceptMap binding(s).`, 'success');
      loadData();
    } catch (err) {
      showToast(err.message, 'error');
    } finally {
      e.target.value = '';
    }
  };

  const totals = analytics?.totals || {};

  return (
    <Card>
      <CardHeader className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div>
          <CardTitle className="flex items-center gap-2">
            <ShieldCheck className="w-4 h-4 text-teal-600 dark:text-teal-400" />
            National eHIE &amp; Enterprise Standards Control Center
          </CardTitle>
          <CardDescription>
            Facility Registry (DHIS2/MFR), HL7 FHIR R4 Bundles &amp; ConceptMap/OCL, Delta Watermarks, PHI Protection, Prometheus Metrics, and Alerting.
          </CardDescription>
        </div>
        <Button
          variant="secondary"
          size="sm"
          icon={<RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />}
          onClick={loadData}
          disabled={loading}
        >
          Refresh
        </Button>
      </CardHeader>

      <CardContent className="space-y-4">
        {/* Sub-tab Strip */}
        <div className="flex flex-wrap gap-1.5 border-b border-slate-200 dark:border-slate-800 pb-2.5">
          {TABS.map((t) => {
            const Icon = t.icon;
            const active = tab === t.id;
            return (
              <button
                key={t.id}
                type="button"
                onClick={() => setTab(t.id)}
                className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold transition-colors cursor-pointer ${
                  active
                    ? 'bg-teal-600 text-white shadow-xs'
                    : 'bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 hover:bg-slate-200 dark:hover:bg-slate-700'
                }`}
              >
                <Icon className="w-3.5 h-3.5" />
                {t.label}
              </button>
            );
          })}
        </div>

        {/* 0. HL7 FHIR R4 VALIDATION & SHR EXCHANGE */}
        {tab === 'fhir_r4' && (
          <div className="space-y-4">
            <div className="p-3.5 rounded-lg bg-slate-50 dark:bg-slate-800/50 border border-slate-200/70 dark:border-slate-700/70 flex flex-wrap items-center justify-between gap-3 text-xs">
              <div className="space-y-1">
                <div className="flex items-center gap-2 font-semibold text-slate-800 dark:text-slate-100">
                  <FileJson className="w-4 h-4 text-teal-600 dark:text-teal-400" />
                  <span>Latest Emitted HL7 FHIR R4 Bundle</span>
                  {fhirInfo?.available ? (
                    <Badge variant={fhirInfo.valid ? 'success' : 'danger'}>
                      {fhirInfo.valid ? `VALID R4 (${fhirInfo.bundle_type || 'transaction'})` : `${fhirInfo.errors || 0} ERROR(S)`}
                    </Badge>
                  ) : (
                    <Badge variant="neutral">None emitted yet</Badge>
                  )}
                </div>
                {fhirInfo?.available ? (
                  <div className="text-slate-500 dark:text-slate-400 space-y-1">
                    <div>
                      File: <code className="font-mono text-slate-700 dark:text-slate-200">{fhirInfo.filename}</code> •{' '}
                      Entries: <strong>{fhirInfo.total_resources ?? 0}</strong> •{' '}
                      Generated: <span className="font-mono">{fhirInfo.timestamp || '—'}</span>
                    </div>
                    {fhirInfo.resource_counts && Object.keys(fhirInfo.resource_counts).length > 0 && (
                      <div className="flex flex-wrap gap-1.5 pt-0.5">
                        {Object.entries(fhirInfo.resource_counts).map(([rtype, cnt]) => (
                          <span
                            key={rtype}
                            className="px-2 py-0.5 rounded bg-teal-50 dark:bg-teal-950/50 border border-teal-200 dark:border-teal-800 text-teal-800 dark:text-teal-300 font-mono text-[11px]"
                          >
                            {rtype}: {cnt}
                          </span>
                        ))}
                      </div>
                    )}
                  </div>
                ) : (
                  <p className="text-slate-500">
                    Run a Bahmni or OpenMRS 3 Export (FHIR R4 JSON format) or Full Sync with &ldquo;Emit Validated HL7 FHIR R4 Transaction Bundle&rdquo; enabled, or upload any FHIR JSON file below to validate.
                  </p>
                )}
              </div>
              <a
                href="/api/v1/interop/fhir/metadata"
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 text-slate-700 dark:text-slate-200 hover:bg-slate-50 shrink-0"
              >
                <ExternalLink className="w-3.5 h-3.5 text-teal-600" />
                CapabilityStatement (/fhir/metadata)
              </a>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <Button
                size="sm"
                variant="primary"
                icon={<CheckCircle2 className="w-3.5 h-3.5" />}
                loading={fhirBusy}
                disabled={!fhirInfo?.available}
                onClick={() => handleValidateFhirBundle({ remote: false })}
              >
                Validate Latest FHIR Bundle
              </Button>
              {!isViewer && (
                <Button
                  size="sm"
                  variant="secondary"
                  icon={<ShieldCheck className="w-3.5 h-3.5" />}
                  loading={fhirBusy}
                  disabled={!fhirInfo?.available}
                  onClick={() => handleValidateFhirBundle({ remote: true })}
                >
                  Remote $validate on SHR
                </Button>
              )}
              {!isViewer && (
                <Button
                  size="sm"
                  variant="primary"
                  icon={<Send className="w-3.5 h-3.5" />}
                  loading={fhirBusy}
                  disabled={!fhirInfo?.available}
                  onClick={() =>
                    setConfirmAction({
                      title: 'Push FHIR R4 Transaction Bundle to External SHR?',
                      message: `This will transmit ${fhirInfo?.total_resources ?? 0} FHIR R4 resources from "${fhirInfo?.filename || 'latest bundle'}" to the External FHIR R4 SHR configured in Settings.`,
                      confirmText: 'Push to SHR',
                      onConfirm: handlePushFhirShr,
                    })
                  }
                >
                  Push Transaction Bundle to FHIR SHR
                </Button>
              )}
              <Button
                size="sm"
                variant="secondary"
                icon={<Download className="w-3.5 h-3.5" />}
                disabled={!fhirInfo?.available}
                onClick={handleDownloadLatestBundle}
              >
                Download FHIR JSON
              </Button>
              <Button
                size="sm"
                variant="secondary"
                icon={<Download className="w-3.5 h-3.5" />}
                disabled={!fhirInfo?.available}
                onClick={handleDownloadLatestNdjson}
              >
                Download Bulk NDJSON (.zip)
              </Button>
              <Button
                size="sm"
                variant="secondary"
                icon={<Download className="w-3.5 h-3.5" />}
                onClick={handleDownloadAuditEvents}
              >
                Export FHIR AuditEvent Bundle
              </Button>
              <label className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 text-slate-700 dark:text-slate-200 hover:bg-slate-50 cursor-pointer">
                <Upload className="w-3.5 h-3.5 text-teal-600" />
                Validate Any FHIR JSON File
                <input type="file" accept=".json" className="hidden" onChange={handleValidateUploadedBundle} />
              </label>
            </div>

            {shrPushResult && (
              <div className="p-3 rounded-lg bg-emerald-50 dark:bg-emerald-950/40 border border-emerald-200 dark:border-emerald-800 text-xs text-emerald-800 dark:text-emerald-200 space-y-1">
                <div className="font-bold flex items-center gap-1.5">
                  <CheckCircle2 className="w-4 h-4 text-emerald-600" />
                  Transaction Bundle accepted by External FHIR SHR
                </div>
                <div className="font-mono text-[11px]">
                  Target: {shrPushResult.target_url} • Bundle ID: {shrPushResult.bundle_id} • Resources: {shrPushResult.total_entries}
                </div>
              </div>
            )}

            {fhirValidation && (
              <div className="p-3.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 space-y-2.5 text-xs">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2 font-semibold text-slate-800 dark:text-slate-100">
                    {fhirValidation.valid ? (
                      <CheckCircle2 className="w-4 h-4 text-emerald-500" />
                    ) : (
                      <AlertTriangle className="w-4 h-4 text-rose-500" />
                    )}
                    <span>
                      HL7 FHIR R4 ({fhirValidation.fhir_version}) OperationOutcome — Source: <code>{fhirValidation.source}</code>
                    </span>
                  </div>
                  <div className="flex items-center gap-2">
                    <Badge variant={fhirValidation.valid ? 'success' : 'danger'}>
                      {fhirValidation.valid ? 'PASS' : 'FAIL'}
                    </Badge>
                    <span className="font-mono text-slate-500">
                      errors: {fhirValidation.errors} • warnings: {fhirValidation.warnings} • entries: {fhirValidation.total_entries}
                    </span>
                  </div>
                </div>
                {fhirValidation.remote_validation && (
                  <div className="p-2 rounded bg-slate-50 dark:bg-slate-800/60 border border-slate-200 dark:border-slate-700 font-mono text-[11px] space-y-1">
                    <div>
                      Remote SHR $validate ({fhirValidation.remote_validation.target_url || 'not configured'}):{' '}
                      {fhirValidation.remote_validation.error
                        ? `Error — ${fhirValidation.remote_validation.error}`
                        : `OperationOutcome received (${(fhirValidation.remote_validation.operation_outcome?.issue || []).length} issue(s))`}
                    </div>
                    {(fhirValidation.remote_validation.operation_outcome?.issue || []).slice(0, 10).map((riss, ridx) => (
                      <div key={ridx} className="pl-2 text-[10px] text-slate-600 dark:text-slate-300">
                        [{String(riss.severity || 'info').toUpperCase()}] ({riss.code || 'issue'}) {riss.diagnostics || riss.details?.text || ''}
                      </div>
                    ))}
                  </div>
                )}
                <div className="max-h-[180px] overflow-y-auto space-y-1 font-mono text-[11px]">
                  {(fhirValidation.operation_outcome?.issue || []).slice(0, 25).map((iss, idx) => (
                    <div
                      key={idx}
                      className={`px-2.5 py-1.5 rounded ${
                        iss.severity === 'error' || iss.severity === 'fatal'
                          ? 'bg-rose-50 dark:bg-rose-950/40 text-rose-800 dark:text-rose-200'
                          : iss.severity === 'warning'
                          ? 'bg-amber-50 dark:bg-amber-950/30 text-amber-800 dark:text-amber-200'
                          : 'bg-emerald-50 dark:bg-emerald-950/30 text-emerald-800 dark:text-emerald-200'
                      }`}
                    >
                      <strong>[{String(iss.severity || 'info').toUpperCase()}]</strong> ({iss.code}) {iss.diagnostics}
                      {iss.expression?.length ? ` — ${iss.expression.join(', ')}` : ''}
                    </div>
                  ))}
                  {(fhirValidation.operation_outcome?.issue || []).length > 25 && (
                    <div className="px-2.5 py-1 text-[10px] text-slate-500 font-sans">
                      Showing first 25 of {(fhirValidation.operation_outcome?.issue || []).length} total OperationOutcome issues.
                    </div>
                  )}
                </div>
              </div>
            )}
          </div>
        )}

        {/* 1. ANALYTICS & PROMETHEUS */}
        {tab === 'analytics' && (
          <div className="space-y-4">
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 text-xs">
              <div className="p-3 rounded-lg bg-slate-50 dark:bg-slate-800/50 border border-slate-200/70 dark:border-slate-700/70">
                <div className="text-slate-500">Live Sync Runs</div>
                <div className="text-lg font-bold text-slate-800 dark:text-slate-100">{totals.live_sync_runs || 0}</div>
                <div className="text-[10px] text-slate-400">Dry-runs: {totals.dry_run_validations || 0}</div>
              </div>
              <div className="p-3 rounded-lg bg-slate-50 dark:bg-slate-800/50 border border-slate-200/70 dark:border-slate-700/70">
                <div className="text-slate-500">Records Imported</div>
                <div className="text-lg font-bold text-emerald-700 dark:text-emerald-400">{totals.records_imported_ok || 0}</div>
                <div className="text-[10px] text-slate-400">Extracted: {totals.patients_extracted || 0}</div>
              </div>
              <div className="p-3 rounded-lg bg-slate-50 dark:bg-slate-800/50 border border-slate-200/70 dark:border-slate-700/70">
                <div className="text-slate-500">Mother–Neonate Links</div>
                <div className="text-lg font-bold text-teal-700 dark:text-teal-400">{totals.mother_neonate_relationships_linked || 0}</div>
                <div className="text-[10px] text-slate-400">Self-healed conflicts: {totals.conflicts_self_healed || 0}</div>
              </div>
              <div className="p-3 rounded-lg bg-slate-50 dark:bg-slate-800/50 border border-slate-200/70 dark:border-slate-700/70">
                <div className="text-slate-500">Rejection Rate / Speed</div>
                <div className="text-lg font-bold text-slate-800 dark:text-slate-100">{totals.rejection_rate_pct || 0}%</div>
                <div className="text-[10px] text-slate-400">{totals.avg_throughput_records_per_sec || 0} rec/s avg</div>
              </div>
            </div>

            <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
              <TrendBarAreaChart
                title="Recent Sync Throughput (Imported vs. Row Errors)"
                subtitle="Latest recorded EMR-to-DHIS2 pipeline runs"
                primaryLabel="Imported OK"
                secondaryLabel="Row Errors"
                data={(analytics?.recent_runs || [])
                  .slice(0, 14)
                  .reverse()
                  .map((r, idx) => ({
                    label: String(r.created_at || `#${idx + 1}`).slice(5, 10) || `#${idx + 1}`,
                    primary: Number(r.imported_ok || 0),
                    secondary: Number(r.row_errors || 0),
                    meta: r.facility_name || r.system || '',
                  }))}
                emptyText="Run an interoperability sync to visualize throughput and error trends."
              />
              <HorizontalBreakdownChart
                title="Facility Sync Comparison"
                subtitle="Total Tracker records imported and errors by health facility"
                valueSuffix=" rec"
                items={Object.entries(analytics?.by_facility || {})
                  .map(([name, m]) => ({
                    label: name,
                    value: Number(m.imported_ok || 0),
                    errors: Number(m.row_errors || 0),
                    sublabel: `${m.runs || 0} run${m.runs === 1 ? '' : 's'}`,
                  }))
                  .sort((a, b) => b.value - a.value)
                  .slice(0, 8)}
                emptyText="No facility sync metrics recorded yet."
              />
            </div>

            <div className="flex flex-wrap items-center gap-2.5">
              <a
                href="/api/v1/interop/metrics"
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 text-slate-700 dark:text-slate-200 hover:bg-slate-50"
              >
                <ExternalLink className="w-3.5 h-3.5 text-teal-600" />
                Open Prometheus /metrics
              </a>
              <Button
                size="sm"
                variant="secondary"
                icon={<Download className="w-3.5 h-3.5" />}
                disabled={!fhirInfo?.available}
                onClick={handleDownloadLatestBundle}
              >
                Download Latest FHIR R4 Bundle
              </Button>
              <Button
                size="sm"
                variant="secondary"
                icon={<Download className="w-3.5 h-3.5" />}
                onClick={() => {
                  const blob = new Blob([JSON.stringify(analytics || {}, null, 2)], { type: 'application/json' });
                  const u = URL.createObjectURL(blob);
                  const a = document.createElement('a');
                  a.href = u;
                  a.download = 'imnid_interop_evaluation_report.json';
                  a.click();
                  URL.revokeObjectURL(u);
                }}
              >
                Export MOH Evaluation Report (JSON)
              </Button>
            </div>
          </div>
        )}

        {/* 2. FACILITY REGISTRY (DHIS2 / MFR) */}
        {tab === 'facilities' && (
          <div className="space-y-4">
            {isAdmin && (
              <div className="space-y-3 p-3.5 rounded-lg bg-slate-50 dark:bg-slate-800/40 border border-slate-200/70 dark:border-slate-700/70">
                <div className="flex flex-wrap items-end gap-2">
                  <Button
                    size="sm"
                    variant="primary"
                    icon={<RefreshCw className="w-3.5 h-3.5" />}
                    onClick={async () => {
                      try {
                        const r = await callJson('/api/v1/interop/facilities/sync-dhis2', 'POST', { dhis2_target: 'dhis2_online' });
                        showToast(`Synced ${r.synced} facilities from DHIS2 Online.`, 'success');
                        loadData();
                      } catch (e) {
                        showToast(e.message, 'error');
                      }
                    }}
                  >
                    Sync from DHIS2 Online
                  </Button>
                  <Button
                    size="sm"
                    variant="secondary"
                    icon={<RefreshCw className="w-3.5 h-3.5" />}
                    onClick={async () => {
                      try {
                        const r = await callJson('/api/v1/interop/facilities/sync-dhis2', 'POST', { dhis2_target: 'dhis2_offline' });
                        showToast(`Synced ${r.synced} facilities from DHIS2 Offline.`, 'success');
                        loadData();
                      } catch (e) {
                        showToast(e.message, 'error');
                      }
                    }}
                  >
                    Sync from DHIS2 Offline
                  </Button>
                  <div className="flex items-end gap-2 flex-1 min-w-[240px]">
                    <div className="flex-1">
                      <TextInput
                        label="MFR Server URL"
                        tooltip="Ethiopia Master Facility Registry (MFR) FHIR or REST base URL."
                        value={mfrUrl}
                        onChange={(e) => setMfrUrl(e.target.value)}
                        placeholder="https://mfr-api.moh.gov.et/fhir/Location"
                      />
                    </div>
                    <Button
                      size="sm"
                      variant="secondary"
                      onClick={async () => {
                        try {
                          const r = await callJson('/api/v1/interop/facilities/sync-mfr', 'POST', { mfr_url: mfrUrl || undefined });
                          showToast(`Synced ${r.synced} facilities from MFR.`, 'success');
                          loadData();
                        } catch (e) {
                          showToast(e.message, 'error');
                        }
                      }}
                    >
                      Sync MFR
                    </Button>
                  </div>
                </div>

                <div className="space-y-3 pt-2 border-t border-slate-200/70 dark:border-slate-700/70">
                  <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3 items-start">
                    <TextInput label="Facility Name" value={newFac.name} onChange={(e) => setNewFac({ ...newFac, name: e.target.value })} placeholder="Tikur Anbessa Hospital" />
                    <TextInput label="Code" value={newFac.code} onChange={(e) => setNewFac({ ...newFac, code: e.target.value })} placeholder="TAH" />
                    <TextInput
                      label="OrgUnit UID"
                      tooltip="Unique 11-character DHIS2 organisation unit ID matching this hospital or clinic."
                      value={newFac.dhis2_org_unit_id}
                      onChange={(e) => setNewFac({ ...newFac, dhis2_org_unit_id: e.target.value })}
                      placeholder="Optional"
                    />
                    <TextInput label="MFR Code" value={newFac.mfr_code} onChange={(e) => setNewFac({ ...newFac, mfr_code: e.target.value })} placeholder="Optional" />
                  </div>
                  <div className="flex justify-end">
                    <Button
                      size="md"
                      variant="primary"
                      icon={<Plus className="w-3.5 h-3.5" />}
                      onClick={async () => {
                        try {
                          await callJson('/api/v1/interop/facilities', 'POST', newFac);
                          showToast('Facility saved to registry.', 'success');
                          setNewFac({ name: '', code: '', dhis2_org_unit_id: '', mfr_code: '' });
                          loadData();
                        } catch (e) {
                          showToast(e.message, 'error');
                        }
                      }}
                    >
                      Add Facility
                    </Button>
                  </div>
                </div>
              </div>
            )}

            <div className="border border-slate-200 dark:border-slate-800 rounded-lg overflow-x-auto max-h-[260px]">
              <table className="w-full text-left text-xs">
                <thead className="bg-slate-50 dark:bg-slate-800 border-b border-slate-200 dark:border-slate-700 text-slate-600 dark:text-slate-400 uppercase text-[10px] sticky top-0">
                  <tr>
                    <th className="p-2.5">Name</th>
                    <th className="p-2.5">Code</th>
                    <th className="p-2.5">DHIS2 OrgUnit UID</th>
                    <th className="p-2.5">MFR Code</th>
                    <th className="p-2.5">Source</th>
                    {isAdmin && <th className="p-2.5 text-right">Action</th>}
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                  {facilities.map((f) => (
                    <tr key={f.code}>
                      <td className="p-2.5 font-medium text-slate-800 dark:text-slate-200">{f.name}</td>
                      <td className="p-2.5 font-mono">{f.code}</td>
                      <td className="p-2.5 font-mono text-slate-500">{f.dhis2_org_unit_id || '—'}</td>
                      <td className="p-2.5 font-mono text-slate-500">{f.mfr_code || '—'}</td>
                      <td className="p-2.5"><Badge variant="neutral">{f.source || 'builtin'}</Badge></td>
                      {isAdmin && (
                        <td className="p-2.5 text-right">
                          <Button
                            size="sm"
                            variant="secondary"
                            icon={<Trash2 className="w-3 h-3" />}
                            onClick={() =>
                              setConfirmAction({
                                title: 'Remove Facility from Registry?',
                                message: `Remove "${f.name}" (${f.code}) from the Facility Registry?`,
                                confirmText: 'Remove Facility',
                                onConfirm: async () => {
                                  try {
                                    await callJson(`/api/v1/interop/facilities/${encodeURIComponent(f.code)}`, 'DELETE');
                                    showToast(`Removed ${f.code}.`, 'success');
                                    loadData();
                                  } catch (e) {
                                    showToast(e.message, 'error');
                                  }
                                },
                              })
                            }
                          />
                        </td>
                      )}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}

        {/* 3. TERMINOLOGY / OCL & FHIR CONCEPTMAP */}
        {tab === 'terminology' && (
          <div className="space-y-4">
            <div className="flex flex-wrap items-center gap-2">
              <Button size="sm" variant="secondary" icon={<Download className="w-3.5 h-3.5" />} onClick={handleExportConceptMap}>
                Export FHIR R4 ConceptMap
              </Button>
              {!isViewer && (
                <label className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 text-slate-700 dark:text-slate-200 hover:bg-slate-50 cursor-pointer">
                  <Plus className="w-3.5 h-3.5 text-teal-600" />
                  Import FHIR ConceptMap JSON
                  <input type="file" accept=".json" className="hidden" onChange={handleImportConceptMapFile} />
                </label>
              )}
            </div>

            {!isViewer && (
              <div className="grid grid-cols-1 md:grid-cols-3 gap-3 items-end p-3.5 rounded-xl bg-slate-50 dark:bg-slate-800/40 border border-slate-200/70 dark:border-slate-700/70">
                <Select
                  label="Code System"
                  value={newBinding.source_system}
                  onChange={(e) => setNewBinding({ ...newBinding, source_system: e.target.value })}
                  options={[
                    { value: 'CIEL', label: 'CIEL' },
                    { value: 'SNOMED-CT', label: 'SNOMED-CT' },
                    { value: 'LOINC', label: 'LOINC' },
                    { value: 'ICD-10', label: 'ICD-10' },
                    { value: 'ICD-11', label: 'ICD-11' },
                  ]}
                />
                <TextInput label="Source Code" value={newBinding.source_code} onChange={(e) => setNewBinding({ ...newBinding, source_code: e.target.value })} placeholder="5085" />
                <TextInput label="Concept Display" value={newBinding.source_display} onChange={(e) => setNewBinding({ ...newBinding, source_display: e.target.value })} placeholder="Systolic BP" />
                <TextInput
                  label="Data Element ID"
                  tooltip="Optional DHIS2 data element UID linked to this clinical terminology concept."
                  value={newBinding.dhis2_data_element_uid}
                  onChange={(e) => setNewBinding({ ...newBinding, dhis2_data_element_uid: e.target.value })}
                  placeholder="abc123UID99"
                />
                <TextInput label="DHIS2 Field Name" value={newBinding.dhis2_field_name} onChange={(e) => setNewBinding({ ...newBinding, dhis2_field_name: e.target.value })} placeholder="Optional" />
                <Button
                  size="md"
                  variant="primary"
                  className="w-full"
                  icon={<Plus className="w-3.5 h-3.5" />}
                  onClick={async () => {
                    try {
                      await callJson('/api/v1/interop/terminology', 'POST', newBinding);
                      showToast('Terminology binding saved.', 'success');
                      setNewBinding({ source_system: 'CIEL', source_code: '', source_display: '', dhis2_data_element_uid: '', dhis2_field_name: '' });
                      loadData();
                    } catch (e) {
                      showToast(e.message, 'error');
                    }
                  }}
                >
                  Add Binding
                </Button>
              </div>
            )}

            {!isViewer && (
              <div className="grid grid-cols-1 md:grid-cols-3 gap-3 items-end p-3.5 rounded-xl bg-slate-50 dark:bg-slate-800/40 border border-slate-200/70 dark:border-slate-700/70">
                <TextInput label="OCL Org" value={oclForm.org} onChange={(e) => setOclForm({ ...oclForm, org: e.target.value })} />
                <Select
                  label="Resource Type"
                  value={oclForm.resource_type}
                  onChange={(e) => setOclForm({ ...oclForm, resource_type: e.target.value })}
                  options={[
                    { value: 'sources', label: 'Source' },
                    { value: 'collections', label: 'Collection' },
                  ]}
                />
                <TextInput label="OCL Source / Collection" value={oclForm.source} onChange={(e) => setOclForm({ ...oclForm, source: e.target.value })} />
                <TextInput
                  label="OCL Server URL"
                  tooltip="Optional custom Open Concept Lab server URL (defaults to api.openconceptlab.org)."
                  value={oclForm.ocl_url}
                  onChange={(e) => setOclForm({ ...oclForm, ocl_url: e.target.value })}
                  placeholder="https://api.openconceptlab.org"
                />
                <TextInput
                  label="OCL API Token"
                  tooltip="Optional API token required only when pulling private Open Concept Lab sources."
                  type="password"
                  value={oclForm.token}
                  onChange={(e) => setOclForm({ ...oclForm, token: e.target.value })}
                  placeholder="Optional API token"
                />
                <Button
                  size="md"
                  variant="secondary"
                  className="w-full"
                  icon={<RefreshCw className="w-3.5 h-3.5" />}
                  onClick={async () => {
                    try {
                      const r = await callJson('/api/v1/interop/terminology/sync-ocl', 'POST', {
                        org: oclForm.org,
                        source: oclForm.source,
                        resource_type: oclForm.resource_type,
                        ocl_url: oclForm.ocl_url || undefined,
                        token: oclForm.token || undefined,
                      });
                      showToast(`Imported ${r.imported} OCL mapping(s).`, 'success');
                      loadData();
                    } catch (e) {
                      showToast(e.message, 'error');
                    }
                  }}
                >
                  Sync OCL
                </Button>
              </div>
            )}

            <div className="border border-slate-200 dark:border-slate-800 rounded-lg overflow-x-auto max-h-[240px]">
              <table className="w-full text-left text-xs font-mono">
                <thead className="bg-slate-50 dark:bg-slate-800 border-b border-slate-200 dark:border-slate-700 text-slate-600 dark:text-slate-400 uppercase text-[10px]">
                  <tr>
                    <th className="p-2.5">System</th>
                    <th className="p-2.5">Code</th>
                    <th className="p-2.5">Display</th>
                    <th className="p-2.5">DHIS2 UID</th>
                    <th className="p-2.5">Field</th>
                    {!isViewer && <th className="p-2.5 text-right">Action</th>}
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                  {bindings.length === 0 ? (
                    <tr>
                      <td colSpan={6} className="p-4 text-center text-slate-500 font-sans">
                        No standard terminology bindings configured yet. Import a FHIR ConceptMap or add CIEL/SNOMED/LOINC bindings above.
                      </td>
                    </tr>
                  ) : (
                    bindings.map((b) => (
                      <tr key={b.id}>
                        <td className="p-2.5"><Badge variant="info">{b.source_system}</Badge></td>
                        <td className="p-2.5 font-bold">{b.source_code}</td>
                        <td className="p-2.5 font-sans text-slate-600 dark:text-slate-400">{b.source_display || '—'}</td>
                        <td className="p-2.5 text-teal-700 dark:text-teal-400">{b.dhis2_data_element_uid}</td>
                        <td className="p-2.5 font-sans">{b.dhis2_field_name || '—'}</td>
                        {!isViewer && (
                          <td className="p-2.5 text-right">
                            <Button
                              size="sm"
                              variant="secondary"
                              icon={<Trash2 className="w-3 h-3" />}
                              onClick={() =>
                                setConfirmAction({
                                  title: 'Delete Terminology Binding?',
                                  message: `Delete binding ${b.source_system}:${b.source_code} → ${b.dhis2_data_element_uid}?`,
                                  confirmText: 'Delete Binding',
                                  onConfirm: async () => {
                                    try {
                                      await callJson(`/api/v1/interop/terminology/${b.id}`, 'DELETE');
                                      showToast('Terminology binding deleted.', 'success');
                                      loadData();
                                    } catch (e) {
                                      showToast(e.message, 'error');
                                    }
                                  },
                                })
                              }
                            />
                          </td>
                        )}
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </div>
        )}

        {/* 4. DELTA WATERMARKS & PHI PROTECTION */}
        {tab === 'phi_watermarks' && (
          <div className="space-y-4">
            <div className="p-3.5 rounded-lg bg-slate-50 dark:bg-slate-800/40 border border-slate-200/70 dark:border-slate-700/70 flex flex-wrap items-center justify-between gap-3 text-xs">
              <div className="space-y-1">
                <div className="font-semibold text-slate-800 dark:text-slate-200 flex items-center gap-2">
                  <Lock className="w-3.5 h-3.5 text-teal-600" />
                  Staging PHI Artifact Protection
                </div>
                <div className="text-slate-500">
                  Files on disk: <strong>{phiStatus?.total_files ?? 0}</strong> ({phiStatus?.encrypted_files ?? 0} encrypted, {phiStatus?.plaintext_files ?? 0} plaintext) • Retention TTL: <strong>{phiStatus?.policy?.retention_hours ?? 24}h</strong> • Encrypt-at-rest: <strong>{phiStatus?.policy?.encrypt_staging ? 'ON' : 'OFF'}</strong>
                </div>
              </div>
              {isAdmin && (
                <div className="flex gap-2">
                  <Button
                    size="sm"
                    variant="secondary"
                    onClick={async () => {
                      try {
                        const r = await callJson('/api/v1/interop/phi/purge', 'POST', { force_all: false });
                        showToast(`Purged ${r.purged_files} expired staging file(s).`, 'success');
                        loadData();
                      } catch (e) {
                        showToast(e.message, 'error');
                      }
                    }}
                  >
                    Purge Expired (&gt;TTL)
                  </Button>
                  <Button
                    size="sm"
                    variant="danger"
                    icon={<Trash2 className="w-3.5 h-3.5" />}
                    onClick={() =>
                      setConfirmAction({
                        title: 'Secure Wipe All PHI Staging Files?',
                        message: 'This will overwrite with zeros and permanently delete all non-protected staging PHI CSV/JSON/ZIP artifacts on disk. Resumable checkpoints and active jobs are protected.',
                        confirmText: 'Secure Wipe Now',
                        onConfirm: async () => {
                          try {
                            const r = await callJson('/api/v1/interop/phi/purge', 'POST', { force_all: true });
                            showToast(`Securely wiped ${r.purged_files} PHI staging file(s).`, 'success');
                            loadData();
                          } catch (e) {
                            showToast(e.message, 'error');
                          }
                        },
                      })
                    }
                  >
                    Secure Wipe Staging Now
                  </Button>
                </div>
              )}
            </div>

            <div className="border border-slate-200 dark:border-slate-800 rounded-lg overflow-x-auto max-h-[240px]">
              <table className="w-full text-left text-xs">
                <thead className="bg-slate-50 dark:bg-slate-800 border-b border-slate-200 dark:border-slate-700 text-slate-600 dark:text-slate-400 uppercase text-[10px]">
                  <tr>
                    <th className="p-2.5">System</th>
                    <th className="p-2.5">Facility</th>
                    <th className="p-2.5">Visit Type</th>
                    <th className="p-2.5">High-Water Mark (UTC)</th>
                    <th className="p-2.5">Last Synced Count</th>
                    {!isViewer && <th className="p-2.5 text-right">Reset</th>}
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                  {watermarks.length === 0 ? (
                    <tr>
                      <td colSpan={6} className="p-4 text-center text-slate-500">
                        No incremental watermarks recorded yet. Run a live sync to establish per-facility high-water marks.
                      </td>
                    </tr>
                  ) : (
                    watermarks.map((w) => (
                      <tr key={w.watermark_key}>
                        <td className="p-2.5 uppercase font-mono text-[11px]">{w.system}</td>
                        <td className="p-2.5 font-medium">{w.facility_name}</td>
                        <td className="p-2.5">{w.visit_type}</td>
                        <td className="p-2.5 font-mono text-teal-700 dark:text-teal-400">{w.last_synced_at}</td>
                        <td className="p-2.5">{w.records_synced}</td>
                        {!isViewer && (
                          <td className="p-2.5 text-right">
                            <Button
                              size="sm"
                              variant="secondary"
                              icon={<Trash2 className="w-3 h-3" />}
                              onClick={() =>
                                setConfirmAction({
                                  title: 'Reset Facility Sync Watermark?',
                                  message: `Reset incremental watermark for ${w.facility_name} (${w.visit_type})? The next incremental sync will use the full requested date range.`,
                                  confirmText: 'Reset Watermark',
                                  onConfirm: async () => {
                                    try {
                                      await callJson(`/api/v1/interop/watermarks/${encodeURIComponent(w.watermark_key)}`, 'DELETE');
                                      showToast('Watermark reset.', 'success');
                                      loadData();
                                    } catch (e) {
                                      showToast(e.message, 'error');
                                    }
                                  },
                                })
                              }
                            />
                          </td>
                        )}
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </div>
        )}

        {/* 5. ALERTS, OPENHIM mTLS & FACILITY-SCOPED ACCESS */}
        {tab === 'alerts_openhim' && (
          <div className="space-y-4">
            <div className="p-3.5 rounded-lg bg-slate-50 dark:bg-slate-800/40 border border-slate-200/70 dark:border-slate-700/70 flex flex-wrap items-center justify-between gap-3 text-xs">
              <div className="space-y-1">
                <div className="font-semibold text-slate-800 dark:text-slate-200 flex items-center gap-2">
                  <Database className="w-3.5 h-3.5 text-teal-600" />
                  OpenHIM Core, mTLS &amp; Persistence Backend
                </div>
                <div className="text-slate-500">
                  DB Engine: <strong className="uppercase">{openhimCfg?.database_backend?.engine || 'sqlite'}</strong> • OpenHIM Core: <strong>{openhimCfg?.openhim_core_configured ? 'Configured' : 'Embedded/Local'}</strong> • mTLS Client Cert: <strong>{openhimCfg?.mtls_configured ? 'Enabled' : 'Not configured'}</strong> • Mediator URN: <code className="font-mono">{openhimCfg?.mediator?.urn || 'urn:mediator:imnid-hub-emr-dhis2-interop'}</code>
                </div>
              </div>
              {!isViewer && (
                <Button
                  size="sm"
                  variant="secondary"
                  icon={<Send className="w-3.5 h-3.5" />}
                  onClick={async () => {
                    try {
                      const r = await callJson('/api/v1/interop/openhim/heartbeat', 'POST');
                      showToast(r.ok ? 'OpenHIM heartbeat acknowledged.' : 'OpenHIM Core URL not configured or unreachable.', r.ok ? 'success' : 'info');
                    } catch (e) {
                      showToast(e.message, 'error');
                    }
                  }}
                >
                  Send OpenHIM Heartbeat
                </Button>
              )}
            </div>

            {isAdmin && (
              <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-3 items-end p-3.5 rounded-xl bg-slate-50 dark:bg-slate-800/40 border border-slate-200/70 dark:border-slate-700/70">
                <TextInput
                  label="OpenHIM Core URL"
                  value={openhimReg.core_url}
                  onChange={(e) => setOpenhimReg({ ...openhimReg, core_url: e.target.value })}
                  placeholder="https://openhim-core:8080"
                />
                <TextInput
                  label="OpenHIM Username"
                  value={openhimReg.username}
                  onChange={(e) => setOpenhimReg({ ...openhimReg, username: e.target.value })}
                  placeholder="root@openhim.org"
                />
                <TextInput
                  label="OpenHIM Password"
                  type="password"
                  value={openhimReg.password}
                  onChange={(e) => setOpenhimReg({ ...openhimReg, password: e.target.value })}
                  placeholder="••••••••"
                />
                <Button
                  size="md"
                  variant="secondary"
                  className="w-full"
                  loading={registeringOpenhim}
                  icon={<ShieldCheck className="w-3.5 h-3.5" />}
                  onClick={async () => {
                    setRegisteringOpenhim(true);
                    try {
                      const r = await callJson('/api/v1/interop/openhim/register', 'POST', {
                        core_url: openhimReg.core_url || undefined,
                        username: openhimReg.username || undefined,
                        password: openhimReg.password || undefined,
                      });
                      showToast(
                        r.registered ? `Registered mediator ${r.urn} with OpenHIM Core.` : r.reason || 'Registration skipped.',
                        r.registered ? 'success' : 'info'
                      );
                      loadData();
                    } catch (e) {
                      showToast(e.message, 'error');
                    } finally {
                      setRegisteringOpenhim(false);
                    }
                  }}
                >
                  Register Mediator
                </Button>
              </div>
            )}

            {isAdmin && (
              <div className="grid grid-cols-1 md:grid-cols-3 gap-3 items-end p-3.5 rounded-xl bg-slate-50 dark:bg-slate-800/40 border border-slate-200/70 dark:border-slate-700/70">
                <TextInput label="Channel Name" value={newAlert.name} onChange={(e) => setNewAlert({ ...newAlert, name: e.target.value })} placeholder="MOH Ops Webhook" />
                <Select
                  label="Type"
                  value={newAlert.channel_type}
                  onChange={(e) => setNewAlert({ ...newAlert, channel_type: e.target.value })}
                  options={[
                    { value: 'webhook', label: 'Webhook (HTTP POST)' },
                    { value: 'telegram', label: 'Telegram Bot' },
                    { value: 'smtp', label: 'SMTP Email' },
                  ]}
                />
                <TextInput
                  label={
                    newAlert.channel_type === 'telegram'
                      ? 'Telegram Chat ID'
                      : newAlert.channel_type === 'smtp'
                      ? 'SMTP Target'
                      : 'Webhook URL'
                  }
                  tooltip={
                    newAlert.channel_type === 'smtp'
                      ? 'Format: host:port|from@domain|to@domain'
                      : newAlert.channel_type === 'telegram'
                      ? 'Numeric Telegram chat or channel ID.'
                      : 'HTTPS webhook endpoint URL.'
                  }
                  value={newAlert.target}
                  onChange={(e) => setNewAlert({ ...newAlert, target: e.target.value })}
                  placeholder={
                    newAlert.channel_type === 'telegram'
                      ? '-1001234567890'
                      : newAlert.channel_type === 'smtp'
                      ? 'smtp.gmail.com:587|hub@moh.et|ops@moh.et'
                      : 'https://hooks.example.org/imnid'
                  }
                />
                <TextInput
                  label={
                    newAlert.channel_type === 'telegram'
                      ? 'Bot Token'
                      : newAlert.channel_type === 'smtp'
                      ? 'SMTP Credentials'
                      : 'Bearer Secret'
                  }
                  required={newAlert.channel_type === 'telegram'}
                  tooltip={
                    newAlert.channel_type === 'smtp'
                      ? 'Format: username:password for SMTP authentication.'
                      : newAlert.channel_type === 'telegram'
                      ? 'Required Telegram BotFather API token.'
                      : 'Optional Bearer secret sent in the Authorization header.'
                  }
                  type="password"
                  value={newAlert.secret}
                  onChange={(e) => setNewAlert({ ...newAlert, secret: e.target.value })}
                />
                <TextInput
                  label="Error Threshold"
                  tooltip="Failure rate (from 0 to 1, where 0.2 means 20%) that triggers an alert notification."
                  type="number"
                  step="0.05"
                  min={0}
                  max={1}
                  value={String(newAlert.error_rate_threshold)}
                  onChange={(e) => setNewAlert({ ...newAlert, error_rate_threshold: Math.min(1, Math.max(0, Number(e.target.value) || 0.2)) })}
                />
                <Button
                  size="md"
                  variant="primary"
                  className="w-full"
                  icon={<Plus className="w-3.5 h-3.5" />}
                  onClick={async () => {
                    try {
                      await callJson('/api/v1/interop/alerts', 'POST', newAlert);
                      showToast('Alert channel added.', 'success');
                      setNewAlert({ name: '', channel_type: 'webhook', target: '', secret: '', error_rate_threshold: 0.2 });
                      loadData();
                    } catch (e) {
                      showToast(e.message, 'error');
                    }
                  }}
                >
                  Add Alert
                </Button>
              </div>
            )}

            <div className="border border-slate-200 dark:border-slate-800 rounded-lg overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="bg-slate-50 dark:bg-slate-800 border-b border-slate-200 dark:border-slate-700 text-slate-600 dark:text-slate-400 uppercase text-[10px]">
                  <tr>
                    <th className="p-2.5">Channel</th>
                    <th className="p-2.5">Type</th>
                    <th className="p-2.5">Target</th>
                    {isAdmin && <th className="p-2.5 text-right">Actions</th>}
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                  {alerts.length === 0 ? (
                    <tr>
                      <td colSpan={4} className="p-3 text-center text-slate-500">
                        No automated failure alert channels configured yet.
                      </td>
                    </tr>
                  ) : (
                    alerts.map((a) => (
                      <tr key={a.id}>
                        <td className="p-2.5 font-medium">{a.name}</td>
                        <td className="p-2.5 uppercase font-mono text-[11px]">{a.channel_type}</td>
                        <td className="p-2.5 font-mono text-slate-500">{a.target}</td>
                        {isAdmin && (
                          <td className="p-2.5 text-right space-x-2">
                            <Button
                              size="sm"
                              variant="secondary"
                              onClick={async () => {
                                try {
                                  const r = await callJson(`/api/v1/interop/alerts/${a.id}/test`, 'POST');
                                  const ok = r.results?.[0]?.ok;
                                  showToast(ok ? 'Test alert delivered.' : `Delivery failed: ${r.results?.[0]?.error || 'check target'}`, ok ? 'success' : 'error');
                                } catch (e) {
                                  showToast(e.message, 'error');
                                }
                              }}
                            >
                              Test
                            </Button>
                            <Button
                              size="sm"
                              variant="secondary"
                              icon={<Trash2 className="w-3 h-3" />}
                              onClick={() =>
                                setConfirmAction({
                                  title: 'Delete Alert Channel?',
                                  message: `Delete alert channel "${a.name}" (${a.channel_type})?`,
                                  confirmText: 'Delete Channel',
                                  onConfirm: async () => {
                                    try {
                                      await callJson(`/api/v1/interop/alerts/${a.id}`, 'DELETE');
                                      showToast('Alert channel deleted.', 'success');
                                      loadData();
                                    } catch (e) {
                                      showToast(e.message, 'error');
                                    }
                                  },
                                })
                              }
                            />
                          </td>
                        )}
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>

            {isAdmin && usersList.length > 0 && (
              <div className="space-y-2 pt-2">
                <h4 className="text-xs font-bold text-slate-700 dark:text-slate-300 uppercase tracking-wider">
                  Facility-Scoped RBAC Access Control
                </h4>
                <div className="border border-slate-200 dark:border-slate-800 rounded-lg overflow-x-auto">
                  <table className="w-full text-left text-xs">
                    <thead className="bg-slate-50 dark:bg-slate-800 border-b border-slate-200 dark:border-slate-700 text-slate-600 dark:text-slate-400 uppercase text-[10px]">
                      <tr>
                        <th className="p-2.5">User</th>
                        <th className="p-2.5">Role</th>
                        <th className="p-2.5">Allowed Facilities (comma-separated codes/names, or *)</th>
                        <th className="p-2.5 text-right">Save</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                      {usersList.map((u) => (
                        <tr key={u.id}>
                          <td className="p-2.5 font-semibold">{u.username}</td>
                          <td className="p-2.5"><Badge variant={u.role === 'admin' ? 'primary' : 'neutral'}>{u.role}</Badge></td>
                          <td className="p-2.5">
                            <input
                              type="text"
                              value={userFacDraft[u.id] ?? '*'}
                              onChange={(e) => setUserFacDraft((prev) => ({ ...prev, [u.id]: e.target.value }))}
                              className="w-full px-2.5 py-1 rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-xs font-mono"
                            />
                          </td>
                          <td className="p-2.5 text-right">
                            <Button
                              size="sm"
                              variant="secondary"
                              onClick={async () => {
                                try {
                                  const list = String(userFacDraft[u.id] || '*')
                                    .split(',')
                                    .map((s) => s.trim())
                                    .filter(Boolean);
                                  await callJson(`/api/auth/users/${u.id}/facilities`, 'PUT', { allowed_facilities: list.length ? list : ['*'] });
                                  showToast(`Updated facility scope for ${u.username}.`, 'success');
                                } catch (e) {
                                  showToast(e.message, 'error');
                                }
                              }}
                            >
                              Save Scope
                            </Button>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            )}
          </div>
        )}
      </CardContent>
      <ConfirmDialog
        open={Boolean(confirmAction)}
        title={confirmAction?.title || 'Confirm Action'}
        message={confirmAction?.message || 'Are you sure you want to proceed?'}
        confirmText={confirmAction?.confirmText || 'Confirm'}
        onConfirm={async () => {
          const fn = confirmAction?.onConfirm;
          setConfirmAction(null);
          if (fn) await fn();
        }}
        onCancel={() => setConfirmAction(null)}
      />
    </Card>
  );
};

export default EnterpriseGovernancePanels;
