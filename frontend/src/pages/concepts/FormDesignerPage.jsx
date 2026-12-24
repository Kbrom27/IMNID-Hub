import React, { useState, useEffect, useMemo, useCallback } from 'react';
import {
  Wand2,
  Plus,
  Trash2,
  ArrowUp,
  ArrowDown,
  Search,
  Save,
  FolderOpen,
  History,
  Download,
  Eye,
  Sliders,
  GitBranch,
  Play,
  RotateCcw,
  RefreshCw,
  AlertTriangle,
  CheckCircle2,
  Layers,
  Server,
  FileJson,
  Lock,
  Unlock,
  Clock,
  ShieldCheck,
  X,
} from 'lucide-react';
import {
  PageHeader,
  Card,
  CardHeader,
  CardTitle,
  CardContent,
  Button,
  Badge,
  ConfirmDialog,
  useToast,
} from '../../ui';
import { useAuth } from '../../context/AuthContext';
import InteractiveFormPreview from './InteractiveFormPreview';

const O3_RENDER_OPTIONS = [
  { value: 'select', label: 'Dropdown (select)' },
  { value: 'multiCheckbox', label: 'Multi-Select Checkboxes' },
  { value: 'checkbox-searchable', label: 'Multi-Select (Searchable)' },
  { value: 'radio', label: 'Radio Buttons' },
  { value: 'content-switcher', label: 'Button Switcher' },
  { value: 'toggle', label: 'Toggle (Yes/No)' },
  { value: 'text', label: 'Short Text' },
  { value: 'textarea', label: 'Long Text (Textarea)' },
  { value: 'number', label: 'Number' },
  { value: 'date', label: 'Date' },
  { value: 'datetime', label: 'Date & Time' },
  { value: 'drug', label: 'Drug Selector' },
  { value: 'ui-select-extended', label: 'Searchable Autocomplete' },
  { value: 'group', label: 'Section / ObsGroup' },
  { value: 'repeating', label: 'Repeating Group (Add More)' },
];

const BAHMNI_BEHAVIOR_TOGGLES = [
  { key: 'required', label: 'Mandatory (required)' },
  { key: 'dropdown', label: 'Dropdown' },
  { key: 'multiSelect', label: 'Multi-Select' },
  { key: 'buttonSelect', label: 'Button Select' },
  { key: 'allowAddMore', label: 'Allow Add More (Repeating)' },
  { key: 'disableAddNotes', label: 'Hide Add Notes' },
  { key: 'conciseText', label: 'Concise Single-Line Text' },
  { key: 'stepper', label: 'Numeric Stepper' },
  { key: 'autocomplete', label: 'Autocomplete Search' },
  { key: 'addMore', label: 'Auto Add More' },
  { key: 'grid', label: 'Grid Layout' },
  { key: 'location', label: 'Location Field' },
];

function getFieldKind(field) {
  if (!field) return 'text';
  const dt = String(field.datatype || '').trim().toLowerCase();
  const ren = String(field.behaviors?.rendering || '').trim().toLowerCase();
  if ((field.children && field.children.length > 0) || field.type === 'obsGroup' || ren === 'group' || ren === 'repeating' || dt === 'n/a') {
    return 'group';
  }
  if (dt.includes('numeric') || dt.includes('integer') || dt.includes('float') || ren === 'number') {
    return 'numeric';
  }
  if (dt.includes('datetime') || ren === 'datetime') {
    return 'datetime';
  }
  if (dt.includes('date') || ren === 'date') {
    return 'date';
  }
  if (dt.includes('boolean') || ren === 'toggle') {
    return 'boolean';
  }
  if (dt.includes('drug') || ren === 'drug') {
    return 'drug';
  }
  if (
    dt.includes('coded') ||
    (field.answers && field.answers.length > 0) ||
    ['select', 'multicheckbox', 'checkbox-searchable', 'content-switcher', 'ui-select-extended'].includes(ren)
  ) {
    return 'coded';
  }
  return 'text';
}

const FIELD_KIND_LABELS = {
  group: 'Section / ObsGroup',
  numeric: 'Numeric',
  datetime: 'Date & Time',
  date: 'Date',
  boolean: 'Boolean (Yes/No)',
  coded: 'Coded',
  drug: 'Drug',
  text: 'Text',
};

function getAvailableO3Renderings(field) {
  const kind = getFieldKind(field);
  const allowMap = {
    group: ['group', 'repeating'],
    numeric: ['number'],
    date: ['date', 'datetime'],
    datetime: ['datetime', 'date'],
    boolean: ['radio', 'toggle', 'select', 'content-switcher'],
    coded: ['select', 'radio', 'multiCheckbox', 'checkbox-searchable', 'content-switcher', 'ui-select-extended'],
    drug: ['drug', 'ui-select-extended', 'select'],
    text: ['text', 'textarea', 'fixed-value'],
  };
  const allowed = allowMap[kind] || ['text', 'textarea'];
  const current = field?.behaviors?.rendering;
  return O3_RENDER_OPTIONS.filter((opt) => allowed.includes(opt.value) || opt.value === current);
}

function getAvailableBahmniToggles(field) {
  const kind = getFieldKind(field);
  const allowMap = {
    group: ['allowAddMore', 'addMore', 'grid', 'disableAddNotes'],
    numeric: ['required', 'stepper', 'disableAddNotes', 'allowAddMore', 'addMore'],
    date: ['required', 'disableAddNotes', 'allowAddMore', 'addMore'],
    datetime: ['required', 'disableAddNotes', 'allowAddMore', 'addMore'],
    boolean: ['required', 'dropdown', 'buttonSelect', 'disableAddNotes'],
    coded: ['required', 'dropdown', 'multiSelect', 'buttonSelect', 'autocomplete', 'disableAddNotes', 'allowAddMore', 'addMore'],
    drug: ['required', 'autocomplete', 'disableAddNotes', 'allowAddMore'],
    text: ['required', 'conciseText', 'disableAddNotes', 'allowAddMore', 'addMore', 'location'],
  };
  const allowed = allowMap[kind] || ['required', 'disableAddNotes'];
  return BAHMNI_BEHAVIOR_TOGGLES.filter((t) => allowed.includes(t.key));
}

function getAvailableBahmniExtras(field) {
  const kind = getFieldKind(field);
  if (kind === 'group') return ['displayOrder'];
  if (kind === 'numeric') return ['units', 'min', 'max', 'default', 'displayOrder'];
  return ['default', 'displayOrder'];
}

const MUTUALLY_EXCLUSIVE_BAHMNI_CODED = new Set(['dropdown', 'multiSelect', 'buttonSelect']);

const OPERATORS = [
  { value: 'equals', label: 'equals (=)' },
  { value: 'not_equals', label: 'does not equal (≠)' },
  { value: 'includes', label: 'includes (multi-select)' },
  { value: 'not_includes', label: 'does not include' },
  { value: 'gt', label: 'greater than (>)' },
  { value: 'gte', label: '≥' },
  { value: 'lt', label: 'less than (<)' },
  { value: 'lte', label: '≤' },
  { value: 'is_empty', label: 'is empty' },
  { value: 'is_not_empty', label: 'is not empty' },
];

const uid = (p = 'f') => `${p}_${Math.random().toString(36).slice(2, 8)}`;

const defaultFormLock = () => ({
  readonly: false,
  readonlyInitial: false,
  readonlyFoundIn: [],
  readonlySource: null,
  lockAfterHoursEnabled: false,
  lockAfterHours: 24,
  lockAfterHoursInitial: false,
  lockAfterHoursSource: null,
  lockAfterHoursKey: '',
  lockAfterHoursRaw: '',
  previouslyReadonlyIds: [],
  timeLockExpression: '',
});

const blankModel = (platform = 'o3') => ({
  platform,
  formUuid: '',
  formName: platform === 'o3' ? 'New OpenMRS 3 Form' : 'New Bahmni Form',
  description: '',
  version: '1.0',
  published: false,
  encounterTypeUuid: '',
  encounterTypeName: '',
  processor: platform === 'o3' ? 'EncounterFormProcessor' : 'BahmniConceptSet',
  formType: platform === 'o3' ? 'o3_schema' : 'obs_template',
  pages: [
    {
      id: 'page_0',
      label: 'Clinical Assessment',
      sections: [
        {
          id: 'sec_0_0',
          label: 'General Observations',
          isExpanded: true,
          fields: [],
        },
      ],
    },
  ],
  bahmniRules: [],
  formLock: defaultFormLock(),
});

function flattenFields(model) {
  const out = [];
  const walk = (items, path) => {
    (items || []).forEach((f) => {
      out.push({ field: f, path });
      if (f.children && f.children.length > 0) {
        walk(f.children, `${path} › ${f.label}`);
      }
    });
  };
  (model?.pages || []).forEach((p) => {
    (p.sections || []).forEach((s) => walk(s.fields, `${p.label} › ${s.label}`));
  });
  return out;
}

function updateFieldById(model, fieldId, updater) {
  const walk = (items) =>
    (items || []).map((f) => {
      if (f.id === fieldId) return updater(f);
      if (f.children && f.children.length > 0) {
        return { ...f, children: walk(f.children) };
      }
      return f;
    });
  return {
    ...model,
    pages: (model.pages || []).map((p) => ({
      ...p,
      sections: (p.sections || []).map((s) => ({ ...s, fields: walk(s.fields) })),
    })),
  };
}

function deleteFieldById(model, fieldId) {
  const walk = (items) =>
    (items || [])
      .filter((f) => f.id !== fieldId)
      .map((f) => (f.children ? { ...f, children: walk(f.children) } : f));
  return {
    ...model,
    pages: (model.pages || []).map((p) => ({
      ...p,
      sections: (p.sections || []).map((s) => ({ ...s, fields: walk(s.fields) })),
    })),
  };
}

function moveInArray(arr, idx, dir) {
  const target = idx + dir;
  if (target < 0 || target >= arr.length) return arr;
  const next = [...arr];
  [next[idx], next[target]] = [next[target], next[idx]];
  return next;
}

function buildO3ExprFromConds(conditions, combinator, fieldById) {
  const parts = (conditions || [])
    .filter((c) => c.sourceFieldId)
    .map((c) => {
      const src = c.sourceFieldId;
      const op = c.operator || 'equals';
      const srcField = fieldById[src];
      let valLit = c.value || '';
      if (srcField?.answers?.length) {
        const hit = srcField.answers.find(
          (a) =>
            String(a.uuid || '').toLowerCase() === String(valLit).toLowerCase() ||
            String(a.label || '').toLowerCase() === String(valLit).toLowerCase()
        );
        if (hit?.uuid) valLit = hit.uuid;
      }
      if (op === 'is_empty') return `isEmpty(${src})`;
      if (op === 'is_not_empty') return `!isEmpty(${src})`;
      if (['gt', 'gte', 'lt', 'lte'].includes(op)) {
        const sym = { gt: '>', gte: '>=', lt: '<', lte: '<=' }[op];
        return `(!isEmpty(${src}) && Number(${src}) ${sym} ${Number(valLit) || 0})`;
      }
      if (op === 'includes') return `includes(${src}, ${JSON.stringify(valLit)})`;
      if (op === 'not_includes') return `!includes(${src}, ${JSON.stringify(valLit)})`;
      if (op === 'not_equals') return `${src} !== ${JSON.stringify(valLit)}`;
      return `${src} === ${JSON.stringify(valLit)}`;
    });
  if (parts.length === 0) return '';
  if (parts.length === 1) return parts[0];
  return `(${parts.join(combinator === 'OR' ? ' || ' : ' && ')})`;
}

function downloadTextFile(filename, content, mime = 'application/json') {
  const blob = new Blob([content], { type: mime });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

const FormDesignerPage = () => {
  const { authHeader, isViewer } = useAuth();
  const { showToast } = useToast();

  const [platform, setPlatform] = useState('o3');
  const [model, setModel] = useState(() => blankModel('o3'));
  const [selectedPageIdx, setSelectedPageIdx] = useState(0);
  const [selectedSecIdx, setSelectedSecIdx] = useState(0);
  const [selectedFieldId, setSelectedFieldId] = useState(null);
  const [inspectorTab, setInspectorTab] = useState('behavior'); // behavior | rules | preview

  // Connection overrides (blank uses saved Settings & Connections)
  const [showConn, setShowConn] = useState(false);
  const [baseUrl, setBaseUrl] = useState('');
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [insecure, setInsecure] = useState(true);
  const [deployViaSsh, setDeployViaSsh] = useState(false);
  const [deploymentType, setDeploymentType] = useState('centos_bare_metal');
  const [sshHost, setSshHost] = useState('');
  const [sshUser, setSshUser] = useState('');
  const [sshPassword, setSshPassword] = useState('');
  const [sshRemoteDir, setSshRemoteDir] = useState('');

  // Server catalogs
  const [formsList, setFormsList] = useState([]);
  const [encounterTypes, setEncounterTypes] = useState([]);
  const [selectedFormRef, setSelectedFormRef] = useState('');
  const [loadingForms, setLoadingForms] = useState(false);
  const [loadingForm, setLoadingForm] = useState(false);

  // Concept search
  const [conceptQuery, setConceptQuery] = useState('');
  const [conceptResults, setConceptResults] = useState([]);
  const [searchingConcepts, setSearchingConcepts] = useState(false);

  // Preview / Apply / Drafts / Backups
  const [previewData, setPreviewData] = useState(null);
  const [previewing, setPreviewing] = useState(false);
  const [applying, setApplying] = useState(false);
  const [publishMode, setPublishMode] = useState('preserve');
  const [saveAsNew, setSaveAsNew] = useState(false);
  const [showConfirmApply, setShowConfirmApply] = useState(false);

  const [showDrafts, setShowDrafts] = useState(false);
  const [drafts, setDrafts] = useState([]);
  const [draftName, setDraftName] = useState('');
  const [showBackups, setShowBackups] = useState(false);
  const [backups, setBackups] = useState([]);
  const [timeLockUnit, setTimeLockUnit] = useState('hours'); // hours | days

  const formLock = model.formLock || defaultFormLock();
  const updateFormLock = (patch) =>
    setModel((prev) => ({
      ...prev,
      formLock: { ...defaultFormLock(), ...(prev.formLock || {}), ...patch },
    }));
  const timeLockDisplayValue =
    timeLockUnit === 'days'
      ? Number(((Number(formLock.lockAfterHours || 0) || 24) / 24).toFixed(4))
      : Number(formLock.lockAfterHours || 24);

  // Quick O3 rule-builder state for selected field
  const [o3RuleTarget, setO3RuleTarget] = useState('hide'); // hide | disable | required
  const [o3Combinator, setO3Combinator] = useState('AND');
  const [o3Conds, setO3Conds] = useState([{ sourceFieldId: '', operator: 'not_equals', value: '' }]);

  // Bahmni rule-builder draft state
  const [bhRuleName, setBhRuleName] = useState('');
  const [bhRuleAction, setBhRuleAction] = useState('show');
  const [bhCombinator, setBhCombinator] = useState('AND');
  const [bhConds, setBhConds] = useState([{ sourceConceptName: '', operator: 'equals', value: '' }]);
  const [bhTargets, setBhTargets] = useState([]);
  const [bhErrMsg, setBhErrMsg] = useState('');

  const allFlatFields = useMemo(() => flattenFields(model), [model]);
  const fieldById = useMemo(() => {
    const map = {};
    allFlatFields.forEach(({ field }) => {
      map[field.id] = field;
    });
    return map;
  }, [allFlatFields]);
  const selectedField = selectedFieldId ? fieldById[selectedFieldId] || null : null;

  const connPayload = useCallback(
    () => ({
      platform,
      base_url: baseUrl.trim() || undefined,
      username: username.trim() || undefined,
      password: password || undefined,
      insecure,
      ssh_host: sshHost.trim() || undefined,
      ssh_user: sshUser.trim() || undefined,
      ssh_password: sshPassword || undefined,
      ssh_remote_dir: sshRemoteDir.trim() || undefined,
      deployment_type: deploymentType,
    }),
    [platform, baseUrl, username, password, insecure, sshHost, sshUser, sshPassword, sshRemoteDir, deploymentType]
  );

  const apiPost = useCallback(
    async (url, body) => {
      const res = await fetch(url, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...authHeader() },
        body: JSON.stringify(body),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || data.message || `HTTP ${res.status}`);
      return data;
    },
    [authHeader]
  );

  const fetchForms = useCallback(async () => {
    setLoadingForms(true);
    try {
      const data = await apiPost('/api/concepts/designer/forms', connPayload());
      setFormsList(data.forms || []);
      setEncounterTypes(data.encounterTypes || []);
      showToast(`Loaded ${(data.forms || []).length} ${platform === 'o3' ? 'OpenMRS 3 form(s)' : 'Bahmni form(s) / template(s)'}.`, 'success');
    } catch (err) {
      showToast(err.message, 'error');
    } finally {
      setLoadingForms(false);
    }
  }, [apiPost, connPayload, platform, showToast]);

  const loadSelectedForm = async () => {
    if (!selectedFormRef) return;
    const item = formsList.find((f) => f.uuid === selectedFormRef);
    setLoadingForm(true);
    setPreviewData(null);
    try {
      const data = await apiPost('/api/concepts/designer/load', {
        ...connPayload(),
        form_uuid: selectedFormRef,
        form_type: item?.formType || (platform === 'o3' ? 'o3_schema' : 'obs_template'),
      });
      setModel(data.model);
      setSelectedPageIdx(0);
      setSelectedSecIdx(0);
      const firstF = data.model?.pages?.[0]?.sections?.[0]?.fields?.[0];
      setSelectedFieldId(firstF ? firstF.id : null);
      setSaveAsNew(false);
      if (data.warnings?.length) {
        showToast(`Loaded with notice: ${data.warnings[0]}`, 'warning');
      } else {
        showToast(`Loaded '${data.model?.formName}' (${data.source}).`, 'success');
      }
    } catch (err) {
      showToast(err.message, 'error');
    } finally {
      setLoadingForm(false);
    }
  };

  const searchConcepts = async () => {
    if (!conceptQuery.trim()) return;
    setSearchingConcepts(true);
    try {
      const data = await apiPost('/api/concepts/designer/concepts/search', {
        ...connPayload(),
        query: conceptQuery.trim(),
        limit: 20,
      });
      setConceptResults(data.concepts || []);
    } catch (err) {
      showToast(err.message, 'error');
    } finally {
      setSearchingConcepts(false);
    }
  };

  const addFieldToActiveSection = (concept = null, targetPageIdx = selectedPageIdx, targetSecIdx = selectedSecIdx) => {
    const newId = concept
      ? `${concept.name.toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_|_$/g, '').slice(0, 28) || 'q'}_${Math.random().toString(36).slice(2, 5)}`
      : uid('field');
    const rendering = concept?.defaultRendering || 'text';
    const newField = {
      id: newId,
      label: concept ? concept.name : 'New Question',
      conceptUuid: concept ? concept.uuid : '',
      conceptName: concept ? concept.name : 'New Question',
      type: rendering === 'group' ? 'obsGroup' : 'obs',
      datatype: concept ? concept.datatype : 'Text',
      answers: concept?.answers || [],
      behaviors: {
        rendering,
        required: false,
        readonly: false,
        multiSelect: false,
        dropdown: rendering === 'select',
        buttonSelect: rendering === 'radio',
        allowAddMore: false,
        disableAddNotes: false,
        conciseText: false,
        stepper: false,
        autocomplete: false,
        addMore: false,
        grid: false,
        location: false,
        default: '',
        placeholder: '',
        units: '',
      },
      rules: {
        hideWhenExpression: '',
        disableWhenExpression: '',
        calculateExpression: '',
        requiredExpression: '',
        validators: [],
        bahmniRules: [],
        raw: {},
      },
      children: [],
    };
    setModel((prev) => {
      const pages = prev.pages.map((p, pi) => {
        if (pi !== targetPageIdx) return p;
        return {
          ...p,
          sections: p.sections.map((s, si) =>
            si === targetSecIdx ? { ...s, fields: [...(s.fields || []), newField] } : s
          ),
        };
      });
      return { ...prev, pages };
    });
    setSelectedPageIdx(targetPageIdx);
    setSelectedSecIdx(targetSecIdx);
    setSelectedFieldId(newId);
    setInspectorTab('behavior');
  };

  const handlePlatformSwitch = (nextPlat) => {
    if (nextPlat === platform) return;
    setPlatform(nextPlat);
    setFormsList([]);
    setSelectedFormRef('');
    setConceptResults([]);
    setPreviewData(null);
    setSelectedFieldId(null);
    setModel(blankModel(nextPlat));
    setSelectedPageIdx(0);
    setSelectedSecIdx(0);
  };

  const runPreview = async () => {
    setPreviewing(true);
    try {
      const data = await apiPost('/api/concepts/designer/preview', {
        ...connPayload(),
        model,
      });
      setPreviewData(data);
      setInspectorTab('preview');
      showToast('Preview generated (no changes written to EMR).', 'success');
    } catch (err) {
      showToast(err.message, 'error');
    } finally {
      setPreviewing(false);
    }
  };

  const executeApply = async () => {
    setShowConfirmApply(false);
    setApplying(true);
    try {
      const data = await apiPost('/api/concepts/designer/apply', {
        ...connPayload(),
        model,
        apply: true,
        save_as_new: saveAsNew,
        publish_mode: publishMode,
        deploy_via_ssh: platform === 'bahmni' && deployViaSsh,
      });
      if (data.status === 'created' && data.formUuid) {
        setModel((m) => ({ ...m, formUuid: data.formUuid, published: Boolean(data.published) }));
        setSaveAsNew(false);
      }
      if (platform === 'o3' || (platform === 'bahmni' && deployViaSsh)) {
        setModel((m) => {
          const cur = { ...defaultFormLock(), ...(m.formLock || {}) };
          return {
            ...m,
            formLock: {
              ...cur,
              readonlyInitial: Boolean(cur.readonly),
              readonlyFoundIn: cur.readonly
                ? platform === 'bahmni'
                  ? ['formConditions.js', 'customControl.js']
                  : ['o3_schema']
                : [],
              readonlySource: cur.readonly ? (platform === 'bahmni' ? 'imnid' : 'o3_schema') : null,
              lockAfterHoursInitial: Boolean(cur.lockAfterHoursEnabled),
              lockAfterHoursSource: cur.lockAfterHoursEnabled
                ? cur.lockAfterHoursSource || (platform === 'bahmni' ? 'imnid' : 'o3_schema')
                : null,
              lockAfterHoursRaw: cur.lockAfterHoursEnabled ? String(cur.lockAfterHours) : '',
            },
          };
        });
      }
      if (data.downloadFilename) {
        const dlRes = await fetch(`/api/concepts/download/${encodeURIComponent(data.downloadFilename)}`, {
          headers: authHeader(),
        });
        if (!dlRes.ok) throw new Error(`Download failed (HTTP ${dlRes.status})`);
        const blob = await dlRes.blob();
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = data.downloadFilename;
        document.body.appendChild(a);
        a.click();
        a.remove();
        URL.revokeObjectURL(url);
      }
      showToast(data.message || 'Applied successfully.', 'success');
      if (platform === 'o3' || deployViaSsh) {
        setPreviewData((prev) => ({ ...(prev || {}), lastApply: data }));
      }
    } catch (err) {
      showToast(err.message, 'error');
    } finally {
      setApplying(false);
    }
  };

  const loadDrafts = async () => {
    try {
      const res = await fetch('/api/concepts/designer/drafts', { headers: authHeader() });
      const data = await res.json();
      setDrafts(data.drafts || []);
      setDraftName(model.formName || '');
      setShowDrafts(true);
    } catch (err) {
      showToast(err.message, 'error');
    }
  };

  const saveCurrentDraft = async () => {
    try {
      await apiPost('/api/concepts/designer/drafts', {
        name: draftName.trim() || model.formName || 'Untitled Draft',
        model,
      });
      showToast('Draft saved.', 'success');
      const res = await fetch('/api/concepts/designer/drafts', { headers: authHeader() });
      const data = await res.json();
      setDrafts(data.drafts || []);
    } catch (err) {
      showToast(err.message, 'error');
    }
  };

  const removeDraft = async (did) => {
    try {
      const res = await fetch(`/api/concepts/designer/drafts/${encodeURIComponent(did)}`, {
        method: 'DELETE',
        headers: authHeader(),
      });
      if (!res.ok) throw new Error('Could not delete draft');
      setDrafts((prev) => prev.filter((d) => d.draftId !== did));
      showToast('Draft deleted.', 'success');
    } catch (err) {
      showToast(err.message, 'error');
    }
  };

  const loadBackups = async () => {
    try {
      const res = await fetch('/api/concepts/designer/backups', { headers: authHeader() });
      const data = await res.json();
      setBackups(data.backups || []);
      setShowBackups(true);
    } catch (err) {
      showToast(err.message, 'error');
    }
  };

  const runRollback = async (backupId, bPlatform) => {
    try {
      const data = await apiPost('/api/concepts/designer/rollback', {
        ...connPayload(),
        platform: bPlatform || platform,
        backup_id: backupId,
      });
      showToast(data.message || 'Rolled back successfully.', 'success');
    } catch (err) {
      showToast(err.message, 'error');
    }
  };

  const applyBuiltO3Expression = () => {
    if (!selectedField) return;
    const expr = buildO3ExprFromConds(o3Conds, o3Combinator, fieldById);
    if (!expr) {
      showToast('Select at least one source field for the condition.', 'warning');
      return;
    }
    const key =
      o3RuleTarget === 'disable'
        ? 'disableWhenExpression'
        : o3RuleTarget === 'required'
        ? 'requiredExpression'
        : 'hideWhenExpression';
    setModel((prev) =>
      updateFieldById(prev, selectedField.id, (f) => ({
        ...f,
        rules: { ...(f.rules || {}), [key]: expr },
      }))
    );
    showToast(`Applied ${o3RuleTarget} expression to '${selectedField.label}'.`, 'success');
  };

  const addBahmniRule = () => {
    const validConds = bhConds.filter((c) => c.sourceConceptName);
    if (!validConds.length || !bhTargets.length) {
      showToast('Pick at least one trigger field and one target field.', 'warning');
      return;
    }
    const newRule = {
      id: uid('rule'),
      name: bhRuleName.trim() || `${bhRuleAction.toUpperCase()} ${bhTargets.join(', ')}`.slice(0, 60),
      combinator: bhCombinator,
      conditions: validConds,
      action: bhRuleAction,
      targetConceptNames: [...bhTargets],
      errorMessage: bhErrMsg.trim(),
    };
    setModel((prev) => ({
      ...prev,
      bahmniRules: [...(prev.bahmniRules || []), newRule],
    }));
    setBhRuleName('');
    setBhTargets([]);
    setBhErrMsg('');
    showToast('Added Bahmni skip/validation rule.', 'success');
  };

  useEffect(() => {
    if (selectedField && platform === 'bahmni' && bhTargets.length === 0) {
      setBhTargets([selectedField.conceptName || selectedField.label]);
    }
  }, [selectedFieldId]); // eslint-disable-line react-hooks/exhaustive-deps

  const activePage = model.pages[selectedPageIdx] || model.pages[0];
  const activeSec = activePage?.sections?.[selectedSecIdx] || activePage?.sections?.[0];

  const renderFieldTreeRow = (field, pIdx, sIdx, fIdx, depth = 0) => {
    const fKind = getFieldKind(field);
    const hasRule =
      field.rules?.hideWhenExpression ||
      field.rules?.disableWhenExpression ||
      field.rules?.calculateExpression ||
      (field.rules?.validators || []).length > 0 ||
      (model.bahmniRules || []).some((r) => (r.targetConceptNames || []).includes(field.conceptName || field.label));
    return (
      <div key={field.id} className="space-y-1">
        <div
          onClick={(e) => {
            e.stopPropagation();
            setSelectedPageIdx(pIdx);
            setSelectedSecIdx(sIdx);
            setSelectedFieldId(field.id);
          }}
          style={{ marginLeft: `${depth * 14}px` }}
          className={`flex items-center justify-between gap-1.5 px-2.5 py-1.5 rounded-lg border text-xs transition-colors cursor-pointer ${
            selectedFieldId === field.id
              ? platform === 'bahmni'
                ? 'border-amber-500 bg-amber-50 dark:bg-amber-950/30 text-amber-950 dark:text-amber-100'
                : 'border-violet-500 bg-violet-50 dark:bg-violet-950/40 text-violet-900 dark:text-violet-100'
              : 'border-slate-200 dark:border-slate-800 hover:bg-slate-50 dark:hover:bg-slate-800/60'
          }`}
        >
          <div className="min-w-0 flex-1">
            <div className="flex items-center gap-1.5 truncate font-medium">
              <span className="truncate">{field.label}</span>
              {field.behaviors?.required && <span className="text-rose-500 font-bold">*</span>}
              {field.behaviors?.multiSelect && <Badge variant="info">Multi</Badge>}
              {field.behaviors?.dropdown && <Badge variant="neutral">Drop</Badge>}
              {field.behaviors?.stepper && <Badge variant="neutral">Stepper</Badge>}
              {field.behaviors?.allowAddMore && <Badge variant="neutral">Repeat</Badge>}
              {hasRule && <Badge variant="warning">Rule</Badge>}
            </div>
            <div className="text-[10px] text-slate-400 truncate">
              {FIELD_KIND_LABELS[fKind] || field.datatype || 'Text'}
              {platform === 'o3' ? ` · ${field.behaviors?.rendering || 'text'}` : ''}
              {field.answers?.length ? ` · ${field.answers.length} answers` : ''}
            </div>
          </div>
          {depth === 0 && (
            <div className="flex items-center gap-0.5 shrink-0">
              <button
                type="button"
                onClick={(e) => {
                  e.stopPropagation();
                  setModel((m) => ({
                    ...m,
                    pages: m.pages.map((pg, i) =>
                      i !== pIdx
                        ? pg
                        : {
                            ...pg,
                            sections: pg.sections.map((sc, j) =>
                              j === sIdx ? { ...sc, fields: moveInArray(sc.fields, fIdx, -1) } : sc
                            ),
                          }
                    ),
                  }));
                }}
                className="p-0.5 text-slate-400 hover:text-slate-700"
              >
                <ArrowUp className="w-3 h-3" />
              </button>
              <button
                type="button"
                onClick={(e) => {
                  e.stopPropagation();
                  setModel((m) => ({
                    ...m,
                    pages: m.pages.map((pg, i) =>
                      i !== pIdx
                        ? pg
                        : {
                            ...pg,
                            sections: pg.sections.map((sc, j) =>
                              j === sIdx ? { ...sc, fields: moveInArray(sc.fields, fIdx, 1) } : sc
                            ),
                          }
                    ),
                  }));
                }}
                className="p-0.5 text-slate-400 hover:text-slate-700"
              >
                <ArrowDown className="w-3 h-3" />
              </button>
              <button
                type="button"
                onClick={(e) => {
                  e.stopPropagation();
                  setModel((m) => deleteFieldById(m, field.id));
                  if (selectedFieldId === field.id) setSelectedFieldId(null);
                }}
                className="p-0.5 text-slate-400 hover:text-rose-600"
              >
                <Trash2 className="w-3 h-3" />
              </button>
            </div>
          )}
        </div>
        {(field.children || []).map((ch, ci) => renderFieldTreeRow(ch, pIdx, sIdx, ci, depth + 1))}
      </div>
    );
  };

  const renderSectionCard = (sec, pIdx, sIdx) => {
    const isActiveSec = pIdx === selectedPageIdx && sIdx === selectedSecIdx;
    const secBeh = sec.behaviors || {};
    return (
      <div
        key={sec.id}
        onClick={() => {
          setSelectedPageIdx(pIdx);
          setSelectedSecIdx(sIdx);
        }}
        className={`rounded-xl border p-2.5 space-y-1.5 cursor-pointer transition-colors ${
          isActiveSec
            ? platform === 'bahmni'
              ? 'border-amber-400 bg-white dark:bg-slate-900 shadow-sm'
              : 'border-violet-400 bg-white dark:bg-slate-900 shadow-sm'
            : 'border-slate-200 dark:border-slate-800 bg-white/70 dark:bg-slate-950/30'
        }`}
      >
        <div className="flex items-center justify-between gap-2 pb-1 border-b border-slate-100 dark:border-slate-800">
          <input
            value={sec.label}
            onChange={(e) =>
              setModel((m) => ({
                ...m,
                pages: m.pages.map((pg, i) =>
                  i !== pIdx
                    ? pg
                    : { ...pg, sections: pg.sections.map((sc, j) => (j === sIdx ? { ...sc, label: e.target.value } : sc)) }
                ),
              }))
            }
            className="flex-1 h-6 px-1.5 text-xs font-semibold bg-transparent border border-transparent hover:border-slate-300 rounded"
          />
          {platform === 'bahmni' && sec.conceptName && (
            <label
              onClick={(e) => e.stopPropagation()}
              className="flex items-center gap-1 text-[10px] text-slate-500 whitespace-nowrap"
              title="Allow Add More (repeating section in Bahmni)"
            >
              <input
                type="checkbox"
                checked={Boolean(secBeh.allowAddMore)}
                onChange={(e) =>
                  setModel((m) => ({
                    ...m,
                    pages: m.pages.map((pg, i) =>
                      i !== pIdx
                        ? pg
                        : {
                            ...pg,
                            sections: pg.sections.map((sc, j) =>
                              j === sIdx ? { ...sc, behaviors: { ...(sc.behaviors || {}), allowAddMore: e.target.checked } } : sc
                            ),
                          }
                    ),
                  }))
                }
              />
              Add More
            </label>
          )}
          <span className="text-[10px] text-slate-400">{(sec.fields || []).length}</span>
          <button
            type="button"
            onClick={(e) => {
              e.stopPropagation();
              addFieldToActiveSection(null, pIdx, sIdx);
            }}
            className={`text-[11px] hover:underline font-medium whitespace-nowrap ${platform === 'bahmni' ? 'text-amber-700 dark:text-amber-400' : 'text-violet-600 dark:text-violet-400'}`}
          >
            + Field
          </button>
        </div>

        {(sec.fields || []).length === 0 ? (
          <div className="text-[11px] text-slate-400 italic px-1 py-1">
            No fields yet — search concepts below to add.
          </div>
        ) : (
          (sec.fields || []).map((f, fIdx) => renderFieldTreeRow(f, pIdx, sIdx, fIdx, 0))
        )}
      </div>
    );
  };

  return (
    <div className="space-y-4 w-full">
      <PageHeader
        hero
        accent="violet"
        icon={<Wand2 className="w-5 h-5" />}
        title="Form Designer & Rule Studio"
        subtitle="Design forms, configure field behaviors (dropdown, multi-select, mandatory, repeating), and apply skip/validation rules to OpenMRS 3.x and Bahmni Legacy 2.1 — with zero concept edits, backups, and rollback."
        breadcrumbs={[
          { label: 'Overview', to: '/' },
          { label: 'Concepts & Forms', to: '/concepts' },
          { label: 'Form Designer & Rules', to: '/concepts/designer' },
        ]}
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <Button variant="secondary" size="sm" onClick={loadDrafts}>
              <FolderOpen className="w-3.5 h-3.5 mr-1.5" /> Drafts
            </Button>
            <Button variant="secondary" size="sm" onClick={loadBackups}>
              <History className="w-3.5 h-3.5 mr-1.5" /> Backups
            </Button>
          </div>
        }
      />

      {/* Top Toolbar: Platform + Load Existing Form + New Form */}
      <Card>
        <CardContent className="p-4 space-y-3">
          <div className="flex flex-wrap items-center gap-3 justify-between">
            <div className="inline-flex rounded-xl border border-slate-200 dark:border-slate-700 p-1 bg-slate-50 dark:bg-slate-900">
              <button
                type="button"
                onClick={() => handlePlatformSwitch('o3')}
                className={`px-3 py-1.5 text-xs font-semibold rounded-lg flex items-center gap-1.5 transition-colors ${
                  platform === 'o3'
                    ? 'bg-violet-600 text-white shadow-sm'
                    : 'text-slate-600 dark:text-slate-300 hover:bg-white dark:hover:bg-slate-800'
                }`}
              >
                <Server className="w-3.5 h-3.5" /> OpenMRS 3.x
              </button>
              <button
                type="button"
                onClick={() => handlePlatformSwitch('bahmni')}
                className={`px-3 py-1.5 text-xs font-semibold rounded-lg flex items-center gap-1.5 transition-colors ${
                  platform === 'bahmni'
                    ? 'bg-amber-600 text-white shadow-sm'
                    : 'text-slate-600 dark:text-slate-300 hover:bg-white dark:hover:bg-slate-800'
                }`}
              >
                <Layers className="w-3.5 h-3.5" /> Bahmni Legacy 2.1
              </button>
            </div>

            <div className="flex flex-wrap items-center gap-2 flex-1 min-w-[260px]">
              <Button variant="secondary" size="sm" onClick={fetchForms} disabled={loadingForms}>
                <RefreshCw className={`w-3.5 h-3.5 mr-1.5 ${loadingForms ? 'animate-spin' : ''}`} />
                {loadingForms ? 'Fetching...' : 'Fetch Forms'}
              </Button>
              <select
                value={selectedFormRef}
                onChange={(e) => setSelectedFormRef(e.target.value)}
                className="flex-1 min-w-[200px] h-8 px-2.5 text-xs rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900"
              >
                <option value="">
                  {formsList.length
                    ? `-- Select existing form (${formsList.length}) --`
                    : '-- Fetch forms from EMR first --'}
                </option>
                {formsList.map((f) => (
                  <option key={f.uuid} value={f.uuid}>
                    {f.name}
                    {f.formType === 'obs_template' ? ' [Obs Template]' : f.formType === 'form_builder' ? ' [Form Builder]' : ''}
                    {f.published ? ' • Published' : ' • Draft'}
                  </option>
                ))}
              </select>
              <Button size="sm" onClick={loadSelectedForm} disabled={!selectedFormRef || loadingForm}>
                {loadingForm ? 'Loading...' : 'Load Form'}
              </Button>
              <Button
                variant="secondary"
                size="sm"
                onClick={() => setInspectorTab('preview')}
              >
                <Eye className="w-3.5 h-3.5 mr-1" /> Live Preview
              </Button>
              <Button
                variant="secondary"
                size="sm"
                onClick={() => {
                  setModel(blankModel(platform));
                  setSelectedFieldId(null);
                  setPreviewData(null);
                  setSelectedPageIdx(0);
                  setSelectedSecIdx(0);
                }}
              >
                <Plus className="w-3.5 h-3.5 mr-1" /> New Blank
              </Button>
              <button
                type="button"
                onClick={() => setShowConn((v) => !v)}
                className="text-xs font-medium text-slate-600 dark:text-slate-300 underline px-2"
              >
                {showConn ? 'Hide Connection' : 'Connection / SSH'}
              </button>
            </div>
          </div>

          {showConn && (
            <div className="grid grid-cols-1 md:grid-cols-4 gap-2.5 pt-3 border-t border-slate-200 dark:border-slate-800">
              <input
                value={baseUrl}
                onChange={(e) => setBaseUrl(e.target.value)}
                placeholder={`EMR URL (optional — uses Settings)`}
                className="h-8 px-2.5 text-xs rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900"
              />
              <input
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                placeholder="Username (optional)"
                className="h-8 px-2.5 text-xs rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900"
              />
              <input
                type="password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="Password (optional)"
                className="h-8 px-2.5 text-xs rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900"
              />
              <label className="flex items-center gap-2 text-xs text-slate-600 dark:text-slate-300">
                <input type="checkbox" checked={insecure} onChange={(e) => setInsecure(e.target.checked)} />
                Allow self-signed HTTPS
              </label>

              {platform === 'bahmni' && (
                <>
                  <input
                    value={sshHost}
                    onChange={(e) => setSshHost(e.target.value)}
                    placeholder="SSH Host (optional — uses Settings)"
                    className="h-8 px-2.5 text-xs rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900"
                  />
                  <input
                    value={sshUser}
                    onChange={(e) => setSshUser(e.target.value)}
                    placeholder="SSH User (e.g. root)"
                    className="h-8 px-2.5 text-xs rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900"
                  />
                  <input
                    type="password"
                    value={sshPassword}
                    onChange={(e) => setSshPassword(e.target.value)}
                    placeholder="SSH Password (optional)"
                    className="h-8 px-2.5 text-xs rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900"
                  />
                  <select
                    value={deploymentType}
                    onChange={(e) => setDeploymentType(e.target.value)}
                    className="h-8 px-2.5 text-xs rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900"
                  >
                    <option value="centos_bare_metal">CentOS Bare-Metal</option>
                    <option value="docker">Linux Docker</option>
                    <option value="windows_docker">Windows Docker</option>
                  </select>
                  <input
                    value={sshRemoteDir}
                    onChange={(e) => setSshRemoteDir(e.target.value)}
                    placeholder="Remote clinical dir override (optional)"
                    className="h-8 px-2.5 text-xs rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 md:col-span-2"
                  />
                </>
              )}
            </div>
          )}

          {/* Form metadata strip */}
          <div className="grid grid-cols-1 md:grid-cols-4 gap-2.5 pt-2 border-t border-slate-200 dark:border-slate-800">
            <div>
              <label className="text-[11px] font-semibold text-slate-500">Form Name</label>
              <input
                value={model.formName}
                onChange={(e) => setModel((m) => ({ ...m, formName: e.target.value }))}
                className="w-full h-8 px-2.5 text-xs rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900"
              />
            </div>
            <div>
              <label className="text-[11px] font-semibold text-slate-500">Version</label>
              <input
                value={model.version}
                onChange={(e) => setModel((m) => ({ ...m, version: e.target.value }))}
                className="w-full h-8 px-2.5 text-xs rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900"
              />
            </div>
            {platform === 'o3' && (
              <div>
                <label className="text-[11px] font-semibold text-slate-500">Encounter Type</label>
                <select
                  value={model.encounterTypeUuid}
                  onChange={(e) => {
                    const hit = encounterTypes.find((et) => et.uuid === e.target.value);
                    setModel((m) => ({ ...m, encounterTypeUuid: e.target.value, encounterTypeName: hit?.name || '' }));
                  }}
                  className="w-full h-8 px-2.5 text-xs rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900"
                >
                  <option value="">-- Select Encounter Type --</option>
                  {encounterTypes.map((et) => (
                    <option key={et.uuid} value={et.uuid}>{et.name}</option>
                  ))}
                </select>
              </div>
            )}
            <div className="flex items-end gap-2">
              <Badge variant={model.formUuid ? 'info' : 'neutral'}>
                {model.formUuid ? `Editing Live (${model.formUuid.slice(0, 8)}…)` : 'New / Local Form'}
              </Badge>
              <Badge variant="success">
                <ShieldCheck className="w-3 h-3 mr-1 inline" /> Zero Concept Writes
              </Badge>
            </div>
          </div>

          {/* Form Access & Edit Lock Rules (shown only after a form is loaded or has fields) */}
          <div className="pt-3 border-t border-slate-200 dark:border-slate-800 space-y-2.5">
            {!(
              model.formUuid ||
              allFlatFields.length > 0 ||
              formLock.readonly ||
              formLock.readonlyInitial ||
              formLock.lockAfterHoursEnabled ||
              formLock.lockAfterHoursInitial
            ) ? (
              <div className="flex items-center gap-2 text-[11px] text-slate-500 dark:text-slate-400">
                <Lock className="w-3.5 h-3.5 text-slate-400 shrink-0" />
                <span>Load a form (or add fields to a new form) to configure whole-form Read-Only and time-based edit lock rules.</span>
              </div>
            ) : (
              <>
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="text-xs font-semibold flex items-center gap-1.5 text-slate-700 dark:text-slate-200">
                    <Lock className="w-3.5 h-3.5 text-amber-600" />
                    Form Access &amp; Edit Lock Rules
                  </div>
                  <span className="text-[11px] text-slate-500">
                    {platform === 'bahmni'
                      ? 'Uses CM-13 read-only guard (formConditions.js) & customControl.js time-lock rules (preserves all other forms).'
                      : 'Reversible O3 schema lock rules (read-only sets readonly="true"; time-lock adds a guarded edit-mode expression).'}
                  </span>
                </div>

                <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
                  {/* Whole-Form Read-Only */}
                  <div
                    className={`rounded-xl border p-3 space-y-2 ${
                      formLock.readonly
                        ? 'border-rose-300 dark:border-rose-800 bg-rose-50/50 dark:bg-rose-950/20'
                        : formLock.readonlyInitial
                        ? 'border-emerald-300 dark:border-emerald-800 bg-emerald-50/50 dark:bg-emerald-950/20'
                        : 'border-slate-200 dark:border-slate-800 bg-slate-50/50 dark:bg-slate-900/40'
                    }`}
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <label className="flex items-center gap-2 text-xs font-semibold cursor-pointer">
                        <input
                          type="checkbox"
                          checked={Boolean(formLock.readonly)}
                          onChange={(e) => updateFormLock({ readonly: e.target.checked })}
                        />
                        Make Entire Form Read-Only
                      </label>
                      <div className="flex items-center gap-1.5">
                        {formLock.readonly ? (
                          <Badge variant="danger">Locked (Read-Only)</Badge>
                        ) : formLock.readonlyInitial ? (
                          <Badge variant="success">Will Unlock on Apply</Badge>
                        ) : (
                          <Badge variant="neutral">Editable</Badge>
                        )}
                        {(formLock.readonly || formLock.readonlyInitial) && (
                          <Button
                            size="sm"
                            variant="secondary"
                            disabled={!formLock.readonly}
                            onClick={() => updateFormLock({ readonly: false })}
                          >
                            <Unlock className="w-3 h-3 mr-1" /> Undo Read-Only
                          </Button>
                        )}
                      </div>
                    </div>
                    <p className="text-[11px] text-slate-600 dark:text-slate-400">
                      {formLock.readonlyInitial
                        ? `Currently present in ${
                            formLock.readonlyFoundIn?.length
                              ? formLock.readonlyFoundIn.join(', ')
                              : platform === 'bahmni'
                              ? 'formConditions.js / customControl.js'
                              : 'O3 schema'
                          }. Uncheck or click Undo Read-Only to restore data entry & editing.`
                        : 'Keeps historical records visible while preventing new entries and edits on this form.'}
                    </p>
                  </div>

                  {/* Time-Based Edit Lock */}
                  <div
                    className={`rounded-xl border p-3 space-y-2 ${
                      formLock.lockAfterHoursEnabled
                        ? 'border-amber-300 dark:border-amber-800 bg-amber-50/50 dark:bg-amber-950/20'
                        : formLock.lockAfterHoursInitial
                        ? 'border-emerald-300 dark:border-emerald-800 bg-emerald-50/50 dark:bg-emerald-950/20'
                        : 'border-slate-200 dark:border-slate-800 bg-slate-50/50 dark:bg-slate-900/40'
                    }`}
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <label className="flex items-center gap-2 text-xs font-semibold cursor-pointer">
                        <input
                          type="checkbox"
                          checked={Boolean(formLock.lockAfterHoursEnabled)}
                          onChange={(e) => updateFormLock({ lockAfterHoursEnabled: e.target.checked })}
                        />
                        <Clock className="w-3.5 h-3.5 text-amber-600" />
                        Lock Editing After Specified Time
                      </label>
                      <div className="flex items-center gap-1.5">
                        {formLock.lockAfterHoursEnabled ? (
                          <Badge variant="warning">
                            {formLock.lockAfterHoursSource === 'hospital'
                              ? 'Hospital LOCK_AFTER_HOURS'
                              : formLock.lockAfterHoursSource === 'imnid'
                              ? 'IMNID Time Lock'
                              : formLock.lockAfterHoursSource === 'o3_schema'
                              ? 'O3 Schema Lock'
                              : 'Will Lock on Apply'}
                          </Badge>
                        ) : formLock.lockAfterHoursInitial ? (
                          <Badge variant="success">Will Remove on Apply</Badge>
                        ) : (
                          <Badge variant="neutral">No Time Limit</Badge>
                        )}
                        {(formLock.lockAfterHoursEnabled || formLock.lockAfterHoursInitial) && (
                          <Button
                            size="sm"
                            variant="secondary"
                            disabled={!formLock.lockAfterHoursEnabled}
                            onClick={() => updateFormLock({ lockAfterHoursEnabled: false })}
                          >
                            <RotateCcw className="w-3 h-3 mr-1" /> Undo Time Lock
                          </Button>
                        )}
                      </div>
                    </div>

                    {formLock.lockAfterHoursEnabled && (
                      <div className="flex flex-wrap items-center gap-2 text-xs">
                        <span className="text-slate-600 dark:text-slate-300">Prevent editing after</span>
                        <input
                          type="number"
                          min="0.01"
                          step="any"
                          value={timeLockDisplayValue}
                          onChange={(e) => {
                            const rawVal = parseFloat(e.target.value);
                            if (!Number.isFinite(rawVal) || rawVal <= 0) return;
                            const hrs = timeLockUnit === 'days' ? rawVal * 24 : rawVal;
                            updateFormLock({ lockAfterHours: Number(hrs.toFixed(6)) });
                          }}
                          className="w-24 h-7 px-2 text-xs rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900"
                        />
                        <select
                          value={timeLockUnit}
                          onChange={(e) => setTimeLockUnit(e.target.value)}
                          className="h-7 px-2 text-xs rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900"
                        >
                          <option value="hours">hour(s)</option>
                          <option value="days">day(s)</option>
                        </select>
                        <span className="text-[11px] text-slate-500">
                          ({Number(formLock.lockAfterHours || 24)}h total)
                        </span>
                      </div>
                    )}

                    <p className="text-[11px] text-slate-600 dark:text-slate-400">
                      {formLock.lockAfterHoursInitial
                        ? `Existing rule found (${
                            formLock.lockAfterHoursSource === 'hospital'
                              ? `hospital LOCK_AFTER_HOURS key '${formLock.lockAfterHoursKey}' = ${formLock.lockAfterHoursRaw}`
                              : formLock.lockAfterHoursSource === 'imnid'
                              ? `IMNID_TIME_LOCK_FORMS = ${formLock.lockAfterHoursRaw}h`
                              : `O3 schema = ${formLock.lockAfterHoursRaw}h`
                          }). Edit the duration or click Undo Time Lock to remove only this form.`
                        : platform === 'o3'
                        ? 'Adds a guarded edit-mode expression checking encounter.encounterDatetime (servers that do not expose mode/encounter in expression scope need a server-side privilege rule).'
                        : 'Blocks editing expired saved entries in formsTableDirective & Dashboard while failing open if no timestamp exists.'}
                    </p>
                  </div>
                </div>
              </>
            )}
          </div>
        </CardContent>
      </Card>

      {/* Main 3-Pane Studio */}
      <div className="grid grid-cols-1 xl:grid-cols-12 gap-4 items-start">
        {/* LEFT PANE: Form Outline + Concept Search */}
        <div className="xl:col-span-5 space-y-4">
          <Card>
            <CardHeader className="py-3 px-4 flex flex-row items-center justify-between">
              <div className="min-w-0">
                <CardTitle className="text-sm flex items-center gap-2">
                  <span>{platform === 'o3' ? 'O3 Form Structure' : 'Bahmni Form Sections'}</span>
                  <Badge variant={platform === 'o3' ? 'info' : 'warning'}>
                    {platform === 'o3' ? `${model.pages.length} page(s)` : 'No Pages'}
                  </Badge>
                </CardTitle>
                <div className="text-[11px] text-slate-400 mt-0.5 truncate">
                  {platform === 'o3'
                    ? 'Pages → Sections → Questions'
                    : `${model.formName} · Sections → Fields (${allFlatFields.length})`}
                </div>
              </div>
              <div className="flex gap-1.5 shrink-0">
                {platform === 'o3' && (
                  <Button
                    size="sm"
                    variant="secondary"
                    onClick={() => {
                      setModel((m) => ({
                        ...m,
                        pages: [
                          ...m.pages,
                          { id: uid('page'), label: `Page ${m.pages.length + 1}`, sections: [{ id: uid('sec'), label: 'Section 1', isExpanded: true, fields: [] }] },
                        ],
                      }));
                      setSelectedPageIdx(model.pages.length);
                      setSelectedSecIdx(0);
                    }}
                  >
                    + Page
                  </Button>
                )}
                <Button
                  size="sm"
                  variant="secondary"
                  onClick={() => {
                    setModel((m) => ({
                      ...m,
                      pages: m.pages.map((p, pi) =>
                        pi === selectedPageIdx
                          ? { ...p, sections: [...p.sections, { id: uid('sec'), label: `Section ${p.sections.length + 1}`, isExpanded: true, fields: [] }] }
                          : p
                      ),
                    }));
                  }}
                >
                  + Section
                </Button>
              </div>
            </CardHeader>
            <CardContent className="p-3 space-y-3 max-h-[540px] overflow-y-auto">
              {platform === 'o3' ? (
                model.pages.map((page, pIdx) => (
                  <div key={page.id} className="rounded-xl border border-slate-200 dark:border-slate-800 p-2.5 space-y-2 bg-slate-50/60 dark:bg-slate-900/40">
                    <div className="flex items-center gap-2">
                      <Badge variant="info">Page {pIdx + 1}</Badge>
                      <input
                        value={page.label}
                        onFocus={() => setSelectedPageIdx(pIdx)}
                        onChange={(e) =>
                          setModel((m) => ({
                            ...m,
                            pages: m.pages.map((pg, i) => (i === pIdx ? { ...pg, label: e.target.value } : pg)),
                          }))
                        }
                        className="flex-1 h-7 px-2 text-xs font-bold rounded border border-transparent hover:border-slate-300 focus:border-violet-500 bg-transparent"
                      />
                      {model.pages.length > 1 && (
                        <button
                          type="button"
                          onClick={() => setModel((m) => ({ ...m, pages: m.pages.filter((_, i) => i !== pIdx) }))}
                          className="text-slate-400 hover:text-rose-600 p-1"
                          title="Delete page"
                        >
                          <Trash2 className="w-3.5 h-3.5" />
                        </button>
                      )}
                    </div>
                    {page.sections.map((sec, sIdx) => renderSectionCard(sec, pIdx, sIdx))}
                  </div>
                ))
              ) : (
                <div className="space-y-2.5">
                  {model.pages.flatMap((page, pIdx) =>
                    page.sections.map((sec, sIdx) => renderSectionCard(sec, pIdx, sIdx))
                  )}
                </div>
              )}
            </CardContent>
          </Card>

          {/* Concept Search Adder */}
          <Card>
            <CardHeader className="py-3 px-4">
              <CardTitle className="text-sm">Add Existing EMR Concept</CardTitle>
            </CardHeader>
            <CardContent className="p-3 space-y-2">
              <div className="flex gap-2">
                <input
                  value={conceptQuery}
                  onChange={(e) => setConceptQuery(e.target.value)}
                  onKeyDown={(e) => e.key === 'Enter' && searchConcepts()}
                  placeholder="Search concept (e.g. Temperature, Mode of delivery)..."
                  className="flex-1 h-8 px-2.5 text-xs rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900"
                />
                <Button size="sm" onClick={searchConcepts} disabled={searchingConcepts}>
                  <Search className="w-3.5 h-3.5 mr-1" /> {searchingConcepts ? '...' : 'Search'}
                </Button>
              </div>
              {conceptResults.length > 0 && (
                <div className="max-h-52 overflow-y-auto divide-y divide-slate-100 dark:divide-slate-800 border border-slate-200 dark:border-slate-800 rounded-lg">
                  {conceptResults.map((c) => (
                    <div key={c.uuid} className="flex items-center justify-between gap-2 px-2.5 py-1.5 text-xs">
                      <div className="min-w-0">
                        <div className="font-medium truncate">{c.name}</div>
                        <div className="text-[10px] text-slate-400">
                          {c.datatype || 'Unknown'} {c.answers?.length ? `· ${c.answers.length} answers` : ''} {c.isSet ? '· Concept Set' : ''}
                        </div>
                      </div>
                      <Button size="sm" variant="secondary" onClick={() => addFieldToActiveSection(c)}>
                        + Add
                      </Button>
                    </div>
                  ))}
                </div>
              )}
              <p className="text-[11px] text-slate-500">
                Adds to active section: <strong>{activeSec?.label || '—'}</strong>. Concepts are read-only; no concepts are created or modified.
              </p>
            </CardContent>
          </Card>
        </div>

        {/* RIGHT PANE: Behavior / Rules / Preview & Apply */}
        <div className="xl:col-span-7 space-y-4">
          <Card>
            <div className="flex flex-wrap items-center justify-between gap-2 px-4 pt-3 border-b border-slate-200 dark:border-slate-800">
              <div className="flex gap-1">
                {[
                  { id: 'behavior', label: 'Field Behavior', icon: Sliders },
                  { id: 'rules', label: 'Rules & Skip Logic', icon: GitBranch },
                  { id: 'preview', label: 'Preview & Apply', icon: Eye },
                ].map((t) => {
                  const Icon = t.icon;
                  return (
                    <button
                      key={t.id}
                      type="button"
                      onClick={() => setInspectorTab(t.id)}
                      className={`px-3 py-2 text-xs font-semibold border-b-2 flex items-center gap-1.5 transition-colors ${
                        inspectorTab === t.id
                          ? 'border-violet-600 text-violet-700 dark:text-violet-300'
                          : 'border-transparent text-slate-500 hover:text-slate-700 dark:hover:text-slate-200'
                      }`}
                    >
                      <Icon className="w-3.5 h-3.5" /> {t.label}
                    </button>
                  );
                })}
              </div>

              <div className="flex items-center gap-2 pb-2">
                <Button variant="secondary" size="sm" onClick={runPreview} disabled={previewing}>
                  <FileJson className="w-3.5 h-3.5 mr-1" /> {previewing ? 'Compiling...' : 'Dry Run / Diff'}
                </Button>
                <Button
                  size="sm"
                  disabled={applying || isViewer}
                  onClick={() => {
                    if (platform === 'bahmni' && !deployViaSsh) {
                      executeApply();
                    } else {
                      setShowConfirmApply(true);
                    }
                  }}
                >
                  <Play className="w-3.5 h-3.5 mr-1" />
                  {platform === 'bahmni' && !deployViaSsh
                    ? 'Download Package'
                    : saveAsNew
                    ? 'Create Form Live'
                    : 'Apply Live'}
                </Button>
              </div>
            </div>

            <CardContent className="p-4 space-y-4">
              {/* TAB 1: FIELD BEHAVIOR */}
              {inspectorTab === 'behavior' && (
                <>
                  {!selectedField ? (
                    <div className="text-center py-12 text-xs text-slate-400">
                      Select any field in the Form Structure outline to configure its behaviors, rendering, mandatory flag, and options.
                    </div>
                  ) : (
                    <div className="space-y-4">
                      <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                        <div>
                          <label className="text-[11px] font-semibold text-slate-500">Field Label</label>
                          <input
                            value={selectedField.label}
                            onChange={(e) =>
                              setModel((m) =>
                                updateFieldById(m, selectedField.id, (f) => ({ ...f, label: e.target.value }))
                              )
                            }
                            className="w-full h-8 px-2.5 text-xs rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900"
                          />
                        </div>
                        <div>
                          <label className="text-[11px] font-semibold text-slate-500 flex items-center gap-1">
                            Concept UUID <Lock className="w-3 h-3 text-slate-400" />
                          </label>
                          <input
                            value={selectedField.conceptUuid || ''}
                            readOnly
                            className="w-full h-8 px-2.5 text-xs rounded-lg border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-900/50 text-slate-500 font-mono"
                          />
                        </div>
                      </div>

                      <div className="flex flex-wrap items-center gap-2 text-[11px]">
                        <Badge variant={platform === 'bahmni' ? 'warning' : 'info'}>
                          Type: {FIELD_KIND_LABELS[getFieldKind(selectedField)] || selectedField.datatype || 'Text'}
                          {selectedField.answers?.length ? ` (${selectedField.answers.length} answers)` : ''}
                        </Badge>
                        <span className="text-slate-500">
                          Only behaviors supported for this field type are shown.
                        </span>
                      </div>

                      {platform === 'o3' ? (
                        <div className="space-y-3">
                          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                            <div>
                              <label className="text-[11px] font-semibold text-slate-500">O3 Rendering Type</label>
                              <select
                                value={selectedField.behaviors?.rendering || 'text'}
                                onChange={(e) => {
                                  const r = e.target.value;
                                  setModel((m) =>
                                    updateFieldById(m, selectedField.id, (f) => ({
                                      ...f,
                                      behaviors: {
                                        ...(f.behaviors || {}),
                                        rendering: r,
                                        multiSelect: r === 'multiCheckbox' || r === 'checkbox-searchable',
                                        dropdown: r === 'select',
                                        buttonSelect: r === 'radio' || r === 'content-switcher',
                                        allowAddMore: r === 'repeating',
                                      },
                                    }))
                                  );
                                }}
                                className="w-full h-8 px-2.5 text-xs rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900"
                              >
                                {getAvailableO3Renderings(selectedField).map((opt) => (
                                  <option key={opt.value} value={opt.value}>{opt.label}</option>
                                ))}
                              </select>
                            </div>
                            <div className="flex items-end gap-4 pb-1">
                              {getFieldKind(selectedField) !== 'group' && (
                                <label className="flex items-center gap-2 text-xs font-medium">
                                  <input
                                    type="checkbox"
                                    checked={Boolean(selectedField.behaviors?.required)}
                                    onChange={(e) =>
                                      setModel((m) =>
                                        updateFieldById(m, selectedField.id, (f) => ({
                                          ...f,
                                          behaviors: { ...(f.behaviors || {}), required: e.target.checked },
                                        }))
                                      )
                                    }
                                  />
                                  Mandatory (Required)
                                </label>
                              )}
                              <label className="flex items-center gap-2 text-xs font-medium">
                                <input
                                  type="checkbox"
                                  checked={Boolean(selectedField.behaviors?.readonly)}
                                  onChange={(e) =>
                                    setModel((m) =>
                                      updateFieldById(m, selectedField.id, (f) => ({
                                        ...f,
                                        behaviors: { ...(f.behaviors || {}), readonly: e.target.checked },
                                      }))
                                    )
                                  }
                                />
                                Read-Only
                              </label>
                            </div>
                          </div>

                          <div className="grid grid-cols-2 md:grid-cols-4 gap-2.5">
                            {(() => {
                              const kind = getFieldKind(selectedField);
                              const ren = selectedField.behaviors?.rendering;
                              const keys = [];
                              if (kind === 'numeric') keys.push('min', 'max');
                              if (ren === 'textarea') keys.push('rows');
                              if (kind === 'date' || kind === 'datetime') keys.push('datePickerFormat');
                              if (kind !== 'group') keys.push('default', 'placeholder');
                              return keys.map((k) => (
                                <div key={k}>
                                  <label className="text-[11px] font-semibold text-slate-500 capitalize">{k}</label>
                                  <input
                                    value={selectedField.behaviors?.[k] ?? ''}
                                    onChange={(e) =>
                                      setModel((m) =>
                                        updateFieldById(m, selectedField.id, (f) => ({
                                          ...f,
                                          behaviors: { ...(f.behaviors || {}), [k]: e.target.value },
                                        }))
                                      )
                                    }
                                    className="w-full h-8 px-2 text-xs rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900"
                                  />
                                </div>
                              ));
                            })()}
                          </div>
                        </div>
                      ) : (
                        <div className="space-y-3">
                          <div className="grid grid-cols-2 md:grid-cols-3 gap-2">
                            {getAvailableBahmniToggles(selectedField).map((t) => (
                              <label
                                key={t.key}
                                className="flex items-center gap-2 p-2 rounded-lg border border-slate-200 dark:border-slate-800 text-xs cursor-pointer hover:bg-slate-50 dark:hover:bg-slate-900"
                              >
                                <input
                                  type="checkbox"
                                  checked={Boolean(selectedField.behaviors?.[t.key])}
                                  onChange={(e) => {
                                    const checked = e.target.checked;
                                    setModel((m) =>
                                      updateFieldById(m, selectedField.id, (f) => {
                                        const nextBeh = { ...(f.behaviors || {}), [t.key]: checked };
                                        if (checked && MUTUALLY_EXCLUSIVE_BAHMNI_CODED.has(t.key)) {
                                          MUTUALLY_EXCLUSIVE_BAHMNI_CODED.forEach((other) => {
                                            if (other !== t.key) nextBeh[other] = false;
                                          });
                                        }
                                        return { ...f, behaviors: nextBeh };
                                      })
                                    );
                                  }}
                                />
                                {t.label}
                              </label>
                            ))}
                          </div>
                          <div className="grid grid-cols-2 md:grid-cols-4 gap-2.5">
                            {getAvailableBahmniExtras(selectedField).map((k) => (
                              <div key={k}>
                                <label className="text-[11px] font-semibold text-slate-500 capitalize">{k}</label>
                                <input
                                  value={selectedField.behaviors?.[k] ?? ''}
                                  onChange={(e) =>
                                    setModel((m) =>
                                      updateFieldById(m, selectedField.id, (f) => ({
                                        ...f,
                                        behaviors: { ...(f.behaviors || {}), [k]: e.target.value },
                                      }))
                                    )
                                  }
                                  className="w-full h-8 px-2 text-xs rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900"
                                />
                              </div>
                            ))}
                          </div>
                        </div>
                      )}

                      {selectedField.answers?.length > 0 && (
                        <div className="rounded-lg border border-slate-200 dark:border-slate-800 p-2.5">
                          <div className="text-[11px] font-semibold text-slate-500 mb-1.5">
                            Coded Answers ({selectedField.answers.length})
                          </div>
                          <div className="flex flex-wrap gap-1.5">
                            {selectedField.answers.map((a) => (
                              <Badge key={a.uuid || a.label} variant="neutral">{a.label}</Badge>
                            ))}
                          </div>
                        </div>
                      )}
                    </div>
                  )}
                </>
              )}

              {/* TAB 2: RULES & SKIP LOGIC */}
              {inspectorTab === 'rules' && (
                <>
                  {platform === 'o3' ? (
                    !selectedField ? (
                      <div className="text-center py-12 text-xs text-slate-400">
                        Select a target field on the left to build show/hide, disable, conditional mandatory, validation, or auto-calculation rules.
                      </div>
                    ) : (
                      <div className="space-y-4">
                        <div className="rounded-xl border border-violet-200 dark:border-violet-800 bg-violet-50/50 dark:bg-violet-950/20 p-3 space-y-2.5">
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <span className="text-xs font-bold text-violet-900 dark:text-violet-200">
                              Visual Condition Builder → {selectedField.label}
                            </span>
                            <div className="flex gap-2">
                              <select
                                value={o3RuleTarget}
                                onChange={(e) => setO3RuleTarget(e.target.value)}
                                className="h-7 px-2 text-xs rounded border border-violet-300 dark:border-violet-700 bg-white dark:bg-slate-900"
                              >
                                <option value="hide">Hide When</option>
                                <option value="disable">Disable When</option>
                                <option value="required">Mandatory When</option>
                              </select>
                              <select
                                value={o3Combinator}
                                onChange={(e) => setO3Combinator(e.target.value)}
                                className="h-7 px-2 text-xs rounded border border-violet-300 dark:border-violet-700 bg-white dark:bg-slate-900"
                              >
                                <option value="AND">ALL (AND)</option>
                                <option value="OR">ANY (OR)</option>
                              </select>
                            </div>
                          </div>

                          {o3Conds.map((c, idx) => {
                            const srcObj = fieldById[c.sourceFieldId];
                            return (
                              <div key={idx} className="grid grid-cols-1 md:grid-cols-12 gap-2 items-center">
                                <select
                                  value={c.sourceFieldId}
                                  onChange={(e) =>
                                    setO3Conds((prev) => prev.map((r, i) => (i === idx ? { ...r, sourceFieldId: e.target.value, value: '' } : r)))
                                  }
                                  className="md:col-span-5 h-8 px-2 text-xs rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900"
                                >
                                  <option value="">-- Trigger Field --</option>
                                  {allFlatFields.map(({ field }) => (
                                    <option key={field.id} value={field.id}>{field.label} ({field.id})</option>
                                  ))}
                                </select>
                                <select
                                  value={c.operator}
                                  onChange={(e) =>
                                    setO3Conds((prev) => prev.map((r, i) => (i === idx ? { ...r, operator: e.target.value } : r)))
                                  }
                                  className="md:col-span-3 h-8 px-2 text-xs rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900"
                                >
                                  {OPERATORS.map((op) => (
                                    <option key={op.value} value={op.value}>{op.label}</option>
                                  ))}
                                </select>
                                {srcObj?.answers?.length ? (
                                  <select
                                    value={c.value}
                                    onChange={(e) =>
                                      setO3Conds((prev) => prev.map((r, i) => (i === idx ? { ...r, value: e.target.value } : r)))
                                    }
                                    className="md:col-span-3 h-8 px-2 text-xs rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900"
                                  >
                                    <option value="">-- Answer --</option>
                                    {srcObj.answers.map((a) => (
                                      <option key={a.uuid} value={a.uuid}>{a.label}</option>
                                    ))}
                                  </select>
                                ) : (
                                  <input
                                    value={c.value}
                                    disabled={c.operator === 'is_empty' || c.operator === 'is_not_empty'}
                                    onChange={(e) =>
                                      setO3Conds((prev) => prev.map((r, i) => (i === idx ? { ...r, value: e.target.value } : r)))
                                    }
                                    placeholder="Value"
                                    className="md:col-span-3 h-8 px-2 text-xs rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900"
                                  />
                                )}
                                <button
                                  type="button"
                                  onClick={() => setO3Conds((prev) => (prev.length > 1 ? prev.filter((_, i) => i !== idx) : prev))}
                                  className="md:col-span-1 text-slate-400 hover:text-rose-600 justify-self-center"
                                >
                                  <Trash2 className="w-3.5 h-3.5" />
                                </button>
                              </div>
                            );
                          })}

                          <div className="flex items-center justify-between pt-1">
                            <button
                              type="button"
                              onClick={() => setO3Conds((prev) => [...prev, { sourceFieldId: '', operator: 'equals', value: '' }])}
                              className="text-xs font-medium text-violet-700 dark:text-violet-300 hover:underline"
                            >
                              + Add Condition
                            </button>
                            <Button size="sm" onClick={applyBuiltO3Expression}>
                              Set {o3RuleTarget} Expression
                            </Button>
                          </div>
                        </div>

                        {/* Raw O3 expressions */}
                        <div className="grid grid-cols-1 gap-2.5">
                          {[
                            { key: 'hideWhenExpression', label: 'hide.hideWhenExpression' },
                            { key: 'disableWhenExpression', label: 'disabled.disableWhenExpression' },
                            { key: 'requiredExpression', label: 'required.requiredWhenExpression' },
                            { key: 'calculateExpression', label: 'questionOptions.calculate.calculateExpression' },
                          ].map((rf) => (
                            <div key={rf.key}>
                              <label className="text-[11px] font-semibold text-slate-500 font-mono">{rf.label}</label>
                              <input
                                value={selectedField.rules?.[rf.key] || ''}
                                onChange={(e) =>
                                  setModel((m) =>
                                    updateFieldById(m, selectedField.id, (f) => ({
                                      ...f,
                                      rules: { ...(f.rules || {}), [rf.key]: e.target.value },
                                    }))
                                  )
                                }
                                placeholder="e.g. modeOfDelivery !== 'uuid-here'"
                                className="w-full h-8 px-2.5 text-xs font-mono rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900"
                              />
                            </div>
                          ))}
                        </div>

                        {/* Validators */}
                        <div className="space-y-2 border-t border-slate-200 dark:border-slate-800 pt-3">
                          <div className="flex items-center justify-between">
                            <span className="text-xs font-semibold">Validation Rules</span>
                            <Button
                              size="sm"
                              variant="secondary"
                              onClick={() =>
                                setModel((m) =>
                                  updateFieldById(m, selectedField.id, (f) => ({
                                    ...f,
                                    rules: {
                                      ...(f.rules || {}),
                                      validators: [...(f.rules?.validators || []), { type: 'js_expression', failsWhenExpression: '', message: '' }],
                                    },
                                  }))
                                )
                              }
                            >
                              + Validator
                            </Button>
                          </div>
                          {(selectedField.rules?.validators || []).map((v, idx) => (
                            <div key={idx} className="grid grid-cols-1 md:grid-cols-12 gap-2 items-center">
                              <input
                                value={v.failsWhenExpression}
                                onChange={(e) =>
                                  setModel((m) =>
                                    updateFieldById(m, selectedField.id, (f) => ({
                                      ...f,
                                      rules: {
                                        ...(f.rules || {}),
                                        validators: f.rules.validators.map((it, i) => (i === idx ? { ...it, failsWhenExpression: e.target.value } : it)),
                                      },
                                    }))
                                  )
                                }
                                placeholder={`failsWhenExpression (e.g. ${selectedField.id} > 250)`}
                                className="md:col-span-6 h-8 px-2 text-xs font-mono rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900"
                              />
                              <input
                                value={v.message}
                                onChange={(e) =>
                                  setModel((m) =>
                                    updateFieldById(m, selectedField.id, (f) => ({
                                      ...f,
                                      rules: {
                                        ...(f.rules || {}),
                                        validators: f.rules.validators.map((it, i) => (i === idx ? { ...it, message: e.target.value } : it)),
                                      },
                                    }))
                                  )
                                }
                                placeholder="Error message shown to clinician"
                                className="md:col-span-5 h-8 px-2 text-xs rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900"
                              />
                              <button
                                type="button"
                                onClick={() =>
                                  setModel((m) =>
                                    updateFieldById(m, selectedField.id, (f) => ({
                                      ...f,
                                      rules: { ...(f.rules || {}), validators: f.rules.validators.filter((_, i) => i !== idx) },
                                    }))
                                  )
                                }
                                className="md:col-span-1 text-slate-400 hover:text-rose-600 justify-self-center"
                              >
                                <Trash2 className="w-3.5 h-3.5" />
                              </button>
                            </div>
                          ))}
                        </div>
                      </div>
                    )
                  ) : (
                    /* Bahmni Skip Pattern & Validation Rules Builder */
                    <div className="space-y-4">
                      <div className="rounded-xl border border-amber-200 dark:border-amber-800 bg-amber-50/50 dark:bg-amber-950/20 p-3 space-y-2.5">
                        <div className="text-xs font-bold text-amber-900 dark:text-amber-200">
                          Add Skip Pattern / Validation Rule (formConditions.js)
                        </div>
                        <div className="grid grid-cols-1 md:grid-cols-3 gap-2">
                          <input
                            value={bhRuleName}
                            onChange={(e) => setBhRuleName(e.target.value)}
                            placeholder="Rule label (optional)"
                            className="h-8 px-2 text-xs rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900"
                          />
                          <select
                            value={bhRuleAction}
                            onChange={(e) => setBhRuleAction(e.target.value)}
                            className="h-8 px-2 text-xs rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900"
                          >
                            <option value="show">Show Target(s)</option>
                            <option value="hide">Hide Target(s)</option>
                            <option value="enable">Enable Target(s)</option>
                            <option value="disable">Disable Target(s)</option>
                            <option value="error">Show Validation Error</option>
                          </select>
                          <select
                            value={bhCombinator}
                            onChange={(e) => setBhCombinator(e.target.value)}
                            className="h-8 px-2 text-xs rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900"
                          >
                            <option value="AND">Match ALL (AND)</option>
                            <option value="OR">Match ANY (OR)</option>
                          </select>
                        </div>

                        {bhConds.map((c, idx) => {
                          const matchF = allFlatFields.find(({ field }) => (field.conceptName || field.label) === c.sourceConceptName)?.field;
                          return (
                            <div key={idx} className="grid grid-cols-1 md:grid-cols-12 gap-2 items-center">
                              <select
                                value={c.sourceConceptName}
                                onChange={(e) =>
                                  setBhConds((prev) => prev.map((r, i) => (i === idx ? { ...r, sourceConceptName: e.target.value, value: '' } : r)))
                                }
                                className="md:col-span-5 h-8 px-2 text-xs rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900"
                              >
                                <option value="">-- Trigger Concept --</option>
                                {allFlatFields.map(({ field }) => (
                                  <option key={field.id} value={field.conceptName || field.label}>
                                    {field.conceptName || field.label}
                                  </option>
                                ))}
                              </select>
                              <select
                                value={c.operator}
                                onChange={(e) =>
                                  setBhConds((prev) => prev.map((r, i) => (i === idx ? { ...r, operator: e.target.value } : r)))
                                }
                                className="md:col-span-3 h-8 px-2 text-xs rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900"
                              >
                                {OPERATORS.map((op) => (
                                  <option key={op.value} value={op.value}>{op.label}</option>
                                ))}
                              </select>
                              {matchF?.answers?.length ? (
                                <select
                                  value={c.value}
                                  onChange={(e) =>
                                    setBhConds((prev) => prev.map((r, i) => (i === idx ? { ...r, value: e.target.value } : r)))
                                  }
                                  className="md:col-span-3 h-8 px-2 text-xs rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900"
                                >
                                  <option value="">-- Answer --</option>
                                  {matchF.answers.map((a) => (
                                    <option key={a.uuid || a.label} value={a.label}>{a.label}</option>
                                  ))}
                                </select>
                              ) : (
                                <input
                                  value={c.value}
                                  disabled={c.operator === 'is_empty' || c.operator === 'is_not_empty'}
                                  onChange={(e) =>
                                    setBhConds((prev) => prev.map((r, i) => (i === idx ? { ...r, value: e.target.value } : r)))
                                  }
                                  placeholder="Value"
                                  className="md:col-span-3 h-8 px-2 text-xs rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900"
                                />
                              )}
                              <button
                                type="button"
                                onClick={() => setBhConds((prev) => (prev.length > 1 ? prev.filter((_, i) => i !== idx) : prev))}
                                className="md:col-span-1 text-slate-400 hover:text-rose-600 justify-self-center"
                              >
                                <Trash2 className="w-3.5 h-3.5" />
                              </button>
                            </div>
                          );
                        })}

                        <div>
                          <label className="text-[11px] font-semibold text-slate-600 dark:text-slate-300">
                            Target Concept(s) / Section(s)
                          </label>
                          <div className="max-h-28 overflow-y-auto flex flex-wrap gap-1.5 mt-1 p-2 rounded border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900">
                            {allFlatFields.map(({ field }) => {
                              const cname = field.conceptName || field.label;
                              const checked = bhTargets.includes(cname);
                              return (
                                <label
                                  key={field.id}
                                  className={`px-2 py-0.5 rounded-full text-[11px] border cursor-pointer ${
                                    checked
                                      ? 'bg-amber-600 text-white border-amber-600'
                                      : 'bg-slate-50 dark:bg-slate-800 border-slate-200 dark:border-slate-700'
                                  }`}
                                >
                                  <input
                                    type="checkbox"
                                    className="hidden"
                                    checked={checked}
                                    onChange={() =>
                                      setBhTargets((prev) =>
                                        checked ? prev.filter((x) => x !== cname) : [...prev, cname]
                                      )
                                    }
                                  />
                                  {cname}
                                </label>
                              );
                            })}
                          </div>
                        </div>

                        {bhRuleAction === 'error' && (
                          <input
                            value={bhErrMsg}
                            onChange={(e) => setBhErrMsg(e.target.value)}
                            placeholder="Validation error message displayed when condition matches"
                            className="w-full h-8 px-2.5 text-xs rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900"
                          />
                        )}

                        <div className="flex items-center justify-between pt-1">
                          <button
                            type="button"
                            onClick={() => setBhConds((prev) => [...prev, { sourceConceptName: '', operator: 'equals', value: '' }])}
                            className="text-xs font-medium text-amber-700 dark:text-amber-300 hover:underline"
                          >
                            + Add Condition
                          </button>
                          <Button size="sm" onClick={addBahmniRule}>+ Add Rule</Button>
                        </div>
                      </div>

                      <div className="space-y-2">
                        <div className="text-xs font-semibold">Active Designer Rules ({(model.bahmniRules || []).length})</div>
                        {(model.bahmniRules || []).length === 0 ? (
                          <p className="text-xs text-slate-400 italic">No skip/validation rules configured yet. Existing hospital rules, CM-16 rules, and CM-13 read-only locks are preserved automatically.</p>
                        ) : (
                          (model.bahmniRules || []).map((r) => (
                            <div key={r.id} className="flex items-start justify-between gap-2 p-2.5 rounded-lg border border-slate-200 dark:border-slate-800 text-xs">
                              <div className="space-y-0.5">
                                <div className="font-semibold flex items-center gap-1.5">
                                  <Badge variant="warning">{r.action}</Badge> {r.name}
                                </div>
                                <div className="text-[11px] text-slate-500">
                                  When {(r.conditions || []).map((c) => `${c.sourceConceptName} ${c.operator} ${c.value}`).join(` ${r.combinator} `)} → {(r.targetConceptNames || []).join(', ')}
                                </div>
                              </div>
                              <button
                                type="button"
                                onClick={() => setModel((m) => ({ ...m, bahmniRules: (m.bahmniRules || []).filter((x) => x.id !== r.id) }))}
                                className="text-slate-400 hover:text-rose-600 p-1"
                              >
                                <Trash2 className="w-3.5 h-3.5" />
                              </button>
                            </div>
                          ))
                        )}
                      </div>
                    </div>
                  )}
                </>
              )}

              {/* TAB 3: PREVIEW & APPLY */}
              {inspectorTab === 'preview' && (
                <div className="space-y-4">
                  {/* Live Publish / Deploy Controls */}
                  <div className="rounded-xl border border-slate-200 dark:border-slate-800 p-3 bg-slate-50/70 dark:bg-slate-900/50 flex flex-wrap items-center gap-4 text-xs">
                    {platform === 'o3' ? (
                      <>
                        <label className="flex items-center gap-2 font-medium">
                          <input type="checkbox" checked={saveAsNew} onChange={(e) => setSaveAsNew(e.target.checked)} />
                          Save as new form (keep original untouched)
                        </label>
                        <div className="flex items-center gap-1.5">
                          <span className="text-slate-500">Publish status:</span>
                          <select
                            value={publishMode}
                            onChange={(e) => setPublishMode(e.target.value)}
                            className="h-7 px-2 rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900"
                          >
                            <option value="preserve">Preserve existing</option>
                            <option value="draft">Save as Draft</option>
                            <option value="publish">Publish immediately</option>
                          </select>
                        </div>
                      </>
                    ) : (
                      <>
                        <label className="flex items-center gap-2 font-medium">
                          <input type="checkbox" checked={deployViaSsh} onChange={(e) => setDeployViaSsh(e.target.checked)} />
                          Deploy live to Bahmni via SSH (merges app.json & formConditions.js with backup)
                        </label>
                        <Button
                          size="sm"
                          variant="secondary"
                          onClick={() =>
                            downloadTextFile(`${(model.formName || 'form').replace(/\W+/g, '_')}.form2.json`, JSON.stringify(previewData?.form2Schema || model, null, 2))
                          }
                        >
                          <Download className="w-3.5 h-3.5 mr-1" /> Export Form 2 JSON
                        </Button>
                      </>
                    )}
                    <Button
                      size="sm"
                      variant="secondary"
                      onClick={() =>
                        downloadTextFile(`${(model.formName || 'form').replace(/\W+/g, '_')}.designer.json`, JSON.stringify(previewData?.compiledSchema || model, null, 2))
                      }
                    >
                      <Download className="w-3.5 h-3.5 mr-1" /> Export JSON
                    </Button>
                  </div>

                  {previewData?.warnings?.length > 0 && (
                    <div className="rounded-lg border border-amber-300 bg-amber-50 dark:bg-amber-950/30 p-2.5 text-xs text-amber-800 dark:text-amber-200 flex items-start gap-2">
                      <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5" />
                      <div>{previewData.warnings.join(' | ')}</div>
                    </div>
                  )}

                  {previewData?.lastApply && (
                    <div className="rounded-lg border border-emerald-300 bg-emerald-50 dark:bg-emerald-950/30 p-2.5 text-xs text-emerald-800 dark:text-emerald-200 flex items-center gap-2">
                      <CheckCircle2 className="w-4 h-4 shrink-0" />
                      <span>{previewData.lastApply.message}</span>
                    </div>
                  )}

                  {previewData?.formLockChanges?.length > 0 && (
                    <div className="rounded-lg border border-violet-300 bg-violet-50 dark:bg-violet-950/30 p-2.5 text-xs text-violet-900 dark:text-violet-100 space-y-1">
                      <div className="font-semibold flex items-center gap-1.5">
                        <Lock className="w-3.5 h-3.5" /> Form Access &amp; Edit Lock Changes ({previewData.formLockChanges.length})
                      </div>
                      <ul className="list-disc list-inside space-y-0.5 text-[11px]">
                        {previewData.formLockChanges.map((note, idx) => (
                          <li key={idx}>{note}</li>
                        ))}
                      </ul>
                    </div>
                  )}

                  {/* Authentic Interactive Live Form Preview */}
                  <InteractiveFormPreview model={model} platform={platform} />

                  {/* Compiled Diff / Code */}
                  {previewData && (
                    <div className="space-y-2">
                      {previewData.platform === 'o3' && (
                        <>
                          <div className="text-xs font-semibold">{previewData.diff ? 'Unified Schema Diff (live vs designed)' : 'Compiled O3 JSON Schema'}</div>
                          <pre className="max-h-72 overflow-auto rounded-lg bg-slate-950 text-slate-100 p-3 text-[11px] font-mono">
                            {previewData.diff || JSON.stringify(previewData.compiledSchema, null, 2)}
                          </pre>
                        </>
                      )}
                      {previewData.platform === 'bahmni' && (
                        <>
                          <div className="text-xs font-semibold">
                            conceptSetUI Changes ({previewData.conceptSetUiDiffs?.length || 0})
                          </div>
                          <pre className="max-h-40 overflow-auto rounded-lg bg-slate-950 text-slate-100 p-3 text-[11px] font-mono">
                            {JSON.stringify(previewData.conceptSetUiDiffs || [], null, 2)}
                          </pre>
                          <div className="text-xs font-semibold">
                            Generated formConditions.js Rule Block ({previewData.stats?.rules || 0} rule(s))
                          </div>
                          <pre className="max-h-56 overflow-auto rounded-lg bg-slate-950 text-slate-100 p-3 text-[11px] font-mono">
                            {previewData.formConditionsSnippet || '// No designer rules configured.'}
                          </pre>
                          {previewData.customControlChanged && previewData.mergedCustomControl && (
                            <>
                              <div className="text-xs font-semibold">
                                Updated customControl.js (Read-Only / Time-Lock rules)
                              </div>
                              <pre className="max-h-56 overflow-auto rounded-lg bg-slate-950 text-slate-100 p-3 text-[11px] font-mono">
                                {previewData.mergedCustomControl}
                              </pre>
                            </>
                          )}
                        </>
                      )}
                    </div>
                  )}
                </div>
              )}
            </CardContent>
          </Card>
        </div>
      </div>

      {/* Drafts Modal */}
      {showDrafts && (
        <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
          <div className="bg-white dark:bg-slate-900 rounded-2xl border border-slate-200 dark:border-slate-700 w-full max-w-lg p-5 space-y-4 shadow-2xl">
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-bold">Saved Form Designer Drafts</h3>
              <button type="button" onClick={() => setShowDrafts(false)}><X className="w-4 h-4" /></button>
            </div>
            <div className="flex gap-2">
              <input
                value={draftName}
                onChange={(e) => setDraftName(e.target.value)}
                placeholder="Draft name..."
                className="flex-1 h-9 px-3 text-xs rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950"
              />
              <Button size="sm" disabled={isViewer} onClick={saveCurrentDraft}>
                <Save className="w-3.5 h-3.5 mr-1" /> Save Draft
              </Button>
            </div>
            <div className="max-h-64 overflow-y-auto divide-y divide-slate-100 dark:divide-slate-800">
              {drafts.length === 0 ? (
                <p className="text-xs text-slate-400 py-6 text-center">No drafts saved yet.</p>
              ) : (
                drafts.map((d) => (
                  <div key={d.draftId} className="flex items-center justify-between gap-2 py-2.5 text-xs">
                    <div>
                      <div className="font-semibold">{d.name}</div>
                      <div className="text-[11px] text-slate-400">{d.platform.toUpperCase()} · {d.fieldsCount} fields</div>
                    </div>
                    <div className="flex gap-1.5">
                      <Button
                        size="sm"
                        variant="secondary"
                        onClick={() => {
                          setPlatform(d.platform);
                          setModel(d.model);
                          setShowDrafts(false);
                          showToast(`Loaded draft '${d.name}'.`, 'success');
                        }}
                      >
                        Open
                      </Button>
                      <button type="button" disabled={isViewer} onClick={() => removeDraft(d.draftId)} className="text-slate-400 hover:text-rose-600 px-1">
                        <Trash2 className="w-3.5 h-3.5" />
                      </button>
                    </div>
                  </div>
                ))
              )}
            </div>
          </div>
        </div>
      )}

      {/* Backups & Rollback Modal */}
      {showBackups && (
        <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
          <div className="bg-white dark:bg-slate-900 rounded-2xl border border-slate-200 dark:border-slate-700 w-full max-w-xl p-5 space-y-4 shadow-2xl">
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-bold">Automatic Backups & Rollback</h3>
              <button type="button" onClick={() => setShowBackups(false)}><X className="w-4 h-4" /></button>
            </div>
            <div className="max-h-72 overflow-y-auto divide-y divide-slate-100 dark:divide-slate-800">
              {backups.length === 0 ? (
                <p className="text-xs text-slate-400 py-6 text-center">No backups created yet. Every live apply automatically saves one.</p>
              ) : (
                backups.map((b) => (
                  <div key={b.backupId} className="flex items-center justify-between gap-2 py-2.5 text-xs">
                    <div className="min-w-0">
                      <div className="font-semibold truncate">{b.formName} <Badge variant="neutral">{String(b.platform || '').toUpperCase()}</Badge></div>
                      <div className="text-[11px] text-slate-400 truncate">{b.backupId} · {b.createdAt}</div>
                    </div>
                    <Button size="sm" variant="secondary" disabled={isViewer} onClick={() => runRollback(b.backupId, b.platform)}>
                      <RotateCcw className="w-3.5 h-3.5 mr-1" /> Rollback
                    </Button>
                  </div>
                ))
              )}
            </div>
          </div>
        </div>
      )}

      <ConfirmDialog
        open={showConfirmApply}
        targetSystem={platform === 'bahmni' ? 'bahmni' : 'openmrs'}
        title="Confirm Live Form / Rules Update"
        message={
          platform === 'o3'
            ? saveAsNew
              ? `Create new OpenMRS 3 form '${model.formName}' (${publishMode})? No concepts will be created or modified.`
              : `Update existing OpenMRS 3 form '${model.formName}' (${publishMode})? A full schema backup will be saved first for 1-click rollback.`
            : `Deploy merged app.json (conceptSetUI), formConditions.js rules${
                formLock.readonly || formLock.readonlyInitial || formLock.lockAfterHoursEnabled || formLock.lockAfterHoursInitial
                  ? ', and customControl.js (read-only / time-lock rules)'
                  : ''
              } to Bahmni via SSH? All unrelated locked forms and hospital rules are preserved, with automatic backup.`
        }
        confirmText="Apply Live"
        onConfirm={executeApply}
        onCancel={() => setShowConfirmApply(false)}
      />
    </div>
  );
};

export default FormDesignerPage;
