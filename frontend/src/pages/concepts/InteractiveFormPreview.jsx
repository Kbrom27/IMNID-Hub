import React, { useState, useMemo } from 'react';
import {
  RotateCcw,
  CheckCircle2,
  AlertTriangle,
  Plus,
  Trash2,
  ChevronDown,
  ChevronRight,
  Maximize2,
  Minimize2,
  MessageSquare,
  Lock,
  Clock,
} from 'lucide-react';
import { Badge, Button } from '../../ui';

function getFieldKind(field) {
  if (!field) return 'text';
  const dt = String(field.datatype || '').trim().toLowerCase();
  const ren = String(field.behaviors?.rendering || '').trim().toLowerCase();
  if (
    (field.children && field.children.length > 0) ||
    field.type === 'obsGroup' ||
    ren === 'group' ||
    ren === 'repeating' ||
    dt === 'n/a'
  ) {
    return 'group';
  }
  if (dt.includes('numeric') || dt.includes('integer') || dt.includes('float') || ren === 'number') return 'numeric';
  if (dt.includes('datetime') || ren === 'datetime') return 'datetime';
  if (dt.includes('date') || ren === 'date') return 'date';
  if (dt.includes('boolean') || ren === 'toggle') return 'boolean';
  if (dt.includes('drug') || ren === 'drug') return 'drug';
  if (
    dt.includes('coded') ||
    (field.answers && field.answers.length > 0) ||
    ['select', 'multicheckbox', 'checkbox-searchable', 'content-switcher', 'ui-select-extended'].includes(ren)
  ) {
    return 'coded';
  }
  return 'text';
}

function isEmptyVal(v) {
  if (v === undefined || v === null || v === '') return true;
  if (Array.isArray(v)) return v.length === 0;
  return false;
}

function normStr(v) {
  return v == null ? '' : String(v).trim().toLowerCase();
}

function evalBahmniCondition(cond, valuesByConcept) {
  const src = String(cond?.sourceConceptName || cond?.sourceFieldLabel || cond?.sourceFieldId || '').trim();
  if (!src) return false;
  const actual = valuesByConcept[src];
  const expected = cond?.value;
  const op = String(cond?.operator || 'equals').toLowerCase();

  if (op === 'is_empty' || op === 'empty') return isEmptyVal(actual);
  if (op === 'is_not_empty' || op === 'not_empty') return !isEmptyVal(actual);
  if (['gt', 'gte', 'lt', 'lte'].includes(op)) {
    if (isEmptyVal(actual)) return false;
    const a = Number(actual);
    const b = Number(expected);
    if (Number.isNaN(a) || Number.isNaN(b)) return false;
    if (op === 'gt') return a > b;
    if (op === 'gte') return a >= b;
    if (op === 'lt') return a < b;
    return a <= b;
  }
  if (op === 'includes') {
    if (Array.isArray(actual)) return actual.some((x) => normStr(x) === normStr(expected));
    return normStr(actual) === normStr(expected);
  }
  if (op === 'not_includes') {
    if (Array.isArray(actual)) return !actual.some((x) => normStr(x) === normStr(expected));
    return normStr(actual) !== normStr(expected);
  }
  if (op === 'not_equals' || op === 'neq' || op === '!=') {
    if (isEmptyVal(actual)) return false;
    return normStr(actual) !== normStr(expected);
  }
  return normStr(actual) === normStr(expected);
}

function evalBahmniRules(rules, valuesByConcept) {
  const hidden = new Set();
  const shown = new Set();
  const disabled = new Set();
  const enabled = new Set();
  const errors = {};

  (rules || []).forEach((r) => {
    const conds = r?.conditions || [];
    if (!conds.length) return;
    const matched =
      String(r.combinator || 'AND').toUpperCase() === 'OR'
        ? conds.some((c) => evalBahmniCondition(c, valuesByConcept))
        : conds.every((c) => evalBahmniCondition(c, valuesByConcept));
    (r.targetConceptNames || []).forEach((t) => {
      if (!t) return;
      if (r.action === 'show') {
        if (matched) {
          shown.add(t);
          hidden.delete(t);
        } else if (!shown.has(t)) {
          hidden.add(t);
        }
      } else if (r.action === 'hide') {
        if (matched) hidden.add(t);
      } else if (r.action === 'enable') {
        if (matched) {
          enabled.add(t);
          disabled.delete(t);
        } else if (!enabled.has(t)) {
          disabled.add(t);
        }
      } else if (r.action === 'disable') {
        if (matched) disabled.add(t);
      } else if (r.action === 'error' && matched) {
        errors[t] = r.errorMessage || `Validation rule triggered for ${t}`;
      }
    });
  });

  return { hidden, disabled, errors };
}

function evalO3Expression(expr, valuesById) {
  const trimmed = String(expr || '').trim();
  if (!trimmed) return false;
  try {
    const keys = Object.keys(valuesById).filter((k) => /^[A-Za-z_$][A-Za-z0-9_$]*$/.test(k));
    const vals = keys.map((k) => valuesById[k]);
    const isEmpty = (v) => isEmptyVal(v);
    const includes = (arr, item) => (Array.isArray(arr) ? arr.includes(item) : arr === item);
    // Restricted preview evaluator (never runs arbitrary server code; only user's local preview expressions)
    // eslint-disable-next-line no-new-func
    const fn = new Function('isEmpty', 'includes', ...keys, `return Boolean(${trimmed});`);
    return Boolean(fn(isEmpty, includes, ...vals));
  } catch {
    return false;
  }
}

function collectAllFields(model) {
  const list = [];
  const walk = (arr) => {
    (arr || []).forEach((f) => {
      list.push(f);
      if (f.children?.length) walk(f.children);
    });
  };
  (model?.pages || []).forEach((p) => {
    (p.sections || []).forEach((s) => walk(s.fields));
  });
  return list;
}

const InteractiveFormPreview = ({ model, platform }) => {
  const [values, setValues] = useState({});
  const [notesOpen, setNotesOpen] = useState({});
  const [notesVal, setNotesVal] = useState({});
  const [repeatCounts, setRepeatCounts] = useState({});
  const [collapsedSecs, setCollapsedSecs] = useState({});
  const [pageIdx, setPageIdx] = useState(0);
  const [showValidation, setShowValidation] = useState(false);
  const [expanded, setExpanded] = useState(false);

  const allFields = useMemo(() => collectAllFields(model), [model]);

  const valuesById = useMemo(() => {
    const map = {};
    allFields.forEach((f) => {
      map[f.id] = values[f.id];
    });
    return map;
  }, [allFields, values]);

  const valuesByConcept = useMemo(() => {
    const map = {};
    allFields.forEach((f) => {
      const k = f.conceptName || f.label;
      if (k) map[k] = values[f.id] !== undefined ? values[f.id] : values[`${f.id}__s0`];
    });
    return map;
  }, [allFields, values]);

  const bahmniEval = useMemo(
    () => (platform === 'bahmni' ? evalBahmniRules(model?.bahmniRules || [], valuesByConcept) : null),
    [platform, model?.bahmniRules, valuesByConcept]
  );

  const getBahmniRowEval = (suffix) => {
    if (!suffix) return bahmniEval;
    const rowMap = { ...valuesByConcept };
    allFields.forEach((f) => {
      const k = f.conceptName || f.label;
      const rk = `${f.id}${suffix}`;
      if (k && values[rk] !== undefined) rowMap[k] = values[rk];
    });
    return evalBahmniRules(model?.bahmniRules || [], rowMap);
  };

  const setVal = (fid, nextVal) => {
    setValues((prev) => ({ ...prev, [fid]: nextVal }));
  };

  const toggleMulti = (fid, optVal) => {
    setValues((prev) => {
      const cur = Array.isArray(prev[fid]) ? prev[fid] : [];
      const exists = cur.includes(optVal);
      return { ...prev, [fid]: exists ? cur.filter((x) => x !== optVal) : [...cur, optVal] };
    });
  };

  const isFormReadonly = Boolean(model?.formLock?.readonly);
  const timeLockHours = model?.formLock?.lockAfterHoursEnabled ? Number(model.formLock.lockAfterHours || 0) : 0;

  const getFieldState = (f, evalOverride = null) => {
    const cname = f.conceptName || f.label;
    if (platform === 'bahmni') {
      const ev = evalOverride || bahmniEval;
      const isHidden = ev.hidden.has(cname) || ev.hidden.has(f.label);
      const isDisabled = isFormReadonly || Boolean(f.behaviors?.readonly) || ev.disabled.has(cname);
      const isRequired = Boolean(f.behaviors?.required);
      const ruleErr = ev.errors[cname] || '';
      return { isHidden, isDisabled, isRequired, ruleErr };
    }
    const isHidden = evalO3Expression(f.rules?.hideWhenExpression, valuesById);
    const isDisabled =
      isFormReadonly || Boolean(f.behaviors?.readonly) || evalO3Expression(f.rules?.disableWhenExpression, valuesById);
    const isRequired =
      Boolean(f.behaviors?.required) || evalO3Expression(f.rules?.requiredExpression, valuesById);
    let ruleErr = '';
    if (!isEmptyVal(valuesById[f.id])) {
      for (const v of f.rules?.validators || []) {
        if (v?.failsWhenExpression && evalO3Expression(v.failsWhenExpression, valuesById)) {
          ruleErr = v.message || 'Validation error';
          break;
        }
      }
    }
    return { isHidden, isDisabled, isRequired, ruleErr };
  };

  const hiddenCount = allFields.filter((f) => getFieldState(f).isHidden).length;
  const missingRequiredCount = allFields.filter((f) => {
    const st = getFieldState(f);
    const curVal = values[f.id] !== undefined ? values[f.id] : values[`${f.id}__s0`];
    return !st.isHidden && st.isRequired && getFieldKind(f) !== 'group' && isEmptyVal(curVal);
  }).length;

  const renderControl = (f, st, storageKey = f.id) => {
    const kind = getFieldKind(f);
    const ren = f.behaviors?.rendering;
    const val = values[storageKey];
    const answers =
      f.answers && f.answers.length > 0
        ? f.answers
        : kind === 'boolean'
        ? [
            { uuid: 'true', label: 'Yes' },
            { uuid: 'false', label: 'No' },
          ]
        : [
            { uuid: 'opt_a', label: 'Option A' },
            { uuid: 'opt_b', label: 'Option B' },
          ];
    const useUuidVal = platform === 'o3';
    const optValue = (a) => (useUuidVal ? a.uuid || a.label : a.label);

    if (kind === 'group') {
      const isRep = Boolean(f.behaviors?.allowAddMore || ren === 'repeating');
      const count = isRep ? Math.max(1, repeatCounts[storageKey] || 1) : 1;
      return (
        <div className="space-y-2 border border-dashed border-slate-300 dark:border-slate-700 rounded-lg p-2.5 bg-slate-50/50 dark:bg-slate-900/30">
          {Array.from({ length: count }).map((_, rowI) => (
            <div key={rowI} className="space-y-2 pb-2 border-b last:border-b-0 border-slate-200 dark:border-slate-800">
              {isRep && (
                <div className="flex items-center justify-between text-[10px] font-semibold text-slate-500">
                  <span>Entry #{rowI + 1}</span>
                  {count > 1 && (
                    <button
                      type="button"
                      onClick={() => setRepeatCounts((p) => ({ ...p, [storageKey]: Math.max(1, count - 1) }))}
                      className="text-rose-500 hover:underline flex items-center gap-0.5"
                    >
                      <Trash2 className="w-3 h-3" /> Remove
                    </button>
                  )}
                </div>
              )}
              {(f.children || []).map((ch) => {
                const chKey = isRep ? `${ch.id}__${rowI}` : ch.id;
                const chSt = getFieldState(ch);
                if (chSt.isHidden) return null;
                return (
                  <div key={chKey} className={platform === 'bahmni' ? 'grid grid-cols-12 gap-2 items-center' : 'space-y-1'}>
                    <div className={platform === 'bahmni' ? 'col-span-5 text-xs font-medium' : 'text-xs font-medium'}>
                      {ch.label}
                      {chSt.isRequired && <span className="text-rose-500 ml-0.5">*</span>}
                    </div>
                    <div className={platform === 'bahmni' ? 'col-span-7' : ''}>
                      {renderControl(ch, chSt, chKey)}
                    </div>
                  </div>
                );
              })}
            </div>
          ))}
          {isRep && (
            <button
              type="button"
              onClick={() => setRepeatCounts((p) => ({ ...p, [storageKey]: count + 1 }))}
              className="inline-flex items-center gap-1 text-[11px] font-semibold text-teal-700 dark:text-teal-400 hover:underline"
            >
              <Plus className="w-3 h-3" /> Add More
            </button>
          )}
        </div>
      );
    }

    if (
      (platform === 'o3' && ren === 'select') ||
      (platform === 'bahmni' && f.behaviors?.dropdown)
    ) {
      return (
        <select
          disabled={st.isDisabled}
          value={val || ''}
          onChange={(e) => setVal(storageKey, e.target.value)}
          className="w-full h-9 px-2.5 text-xs rounded-md border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 disabled:opacity-50"
        >
          <option value="">Select…</option>
          {answers.map((a) => (
            <option key={a.uuid || a.label} value={optValue(a)}>
              {a.label}
            </option>
          ))}
        </select>
      );
    }

    if (
      (platform === 'o3' && (ren === 'multiCheckbox' || ren === 'checkbox-searchable')) ||
      (platform === 'bahmni' && f.behaviors?.multiSelect)
    ) {
      const selected = Array.isArray(val) ? val : [];
      return (
        <div className="flex flex-wrap gap-2">
          {answers.map((a) => {
            const ov = optValue(a);
            const checked = selected.includes(ov);
            return (
              <label
                key={a.uuid || a.label}
                className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md border text-xs cursor-pointer ${
                  checked
                    ? 'border-violet-500 bg-violet-50 dark:bg-violet-950/40 text-violet-900 dark:text-violet-100'
                    : 'border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900'
                } ${st.isDisabled ? 'opacity-50 pointer-events-none' : ''}`}
              >
                <input
                  type="checkbox"
                  disabled={st.isDisabled}
                  checked={checked}
                  onChange={() => toggleMulti(storageKey, ov)}
                />
                {a.label}
              </label>
            );
          })}
        </div>
      );
    }

    if (
      (platform === 'o3' && (ren === 'radio' || ren === 'content-switcher' || ren === 'toggle')) ||
      (platform === 'bahmni' && f.behaviors?.buttonSelect)
    ) {
      return (
        <div className="flex flex-wrap gap-1.5">
          {answers.map((a) => {
            const ov = optValue(a);
            const active = val === ov;
            return (
              <button
                key={a.uuid || a.label}
                type="button"
                disabled={st.isDisabled}
                onClick={() => setVal(storageKey, active ? '' : ov)}
                className={`px-3 py-1.5 rounded-md border text-xs font-medium transition-colors disabled:opacity-50 ${
                  active
                    ? platform === 'bahmni'
                      ? 'bg-emerald-600 text-white border-emerald-600'
                      : 'bg-violet-600 text-white border-violet-600'
                    : 'border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 hover:bg-slate-50 dark:hover:bg-slate-800'
                }`}
              >
                {a.label}
              </button>
            );
          })}
        </div>
      );
    }

    if (kind === 'numeric') {
      const minV = f.behaviors?.min !== '' && f.behaviors?.min != null ? Number(f.behaviors.min) : null;
      const maxV = f.behaviors?.max !== '' && f.behaviors?.max != null ? Number(f.behaviors.max) : null;
      const numVal = val === '' || val == null ? null : Number(val);
      const outOfRange =
        numVal !== null &&
        !Number.isNaN(numVal) &&
        ((minV !== null && numVal < minV) || (maxV !== null && numVal > maxV));
      return (
        <div className="space-y-1">
          <div className="flex items-center gap-2">
            {platform === 'bahmni' && f.behaviors?.stepper ? (
              <div className="inline-flex items-center border border-slate-300 dark:border-slate-700 rounded-md overflow-hidden">
                <button
                  type="button"
                  disabled={st.isDisabled}
                  onClick={() => setVal(storageKey, String((Number(val) || 0) - 1))}
                  className="px-3 py-1.5 bg-slate-100 dark:bg-slate-800 hover:bg-slate-200 dark:hover:bg-slate-700 font-bold text-xs"
                >
                  −
                </button>
                <input
                  type="number"
                  disabled={st.isDisabled}
                  value={val ?? ''}
                  onChange={(e) => setVal(storageKey, e.target.value)}
                  className="w-20 h-8 text-center text-xs bg-white dark:bg-slate-900 focus:outline-none"
                />
                <button
                  type="button"
                  disabled={st.isDisabled}
                  onClick={() => setVal(storageKey, String((Number(val) || 0) + 1))}
                  className="px-3 py-1.5 bg-slate-100 dark:bg-slate-800 hover:bg-slate-200 dark:hover:bg-slate-700 font-bold text-xs"
                >
                  +
                </button>
              </div>
            ) : (
              <input
                type="number"
                disabled={st.isDisabled}
                value={val ?? ''}
                onChange={(e) => setVal(storageKey, e.target.value)}
                placeholder={minV !== null || maxV !== null ? `${minV ?? ''} – ${maxV ?? ''}` : 'Enter number'}
                className="w-full h-9 px-2.5 text-xs rounded-md border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 disabled:opacity-50"
              />
            )}
            {f.behaviors?.units && <span className="text-xs text-slate-500 shrink-0">{f.behaviors.units}</span>}
          </div>
          {outOfRange && (
            <div className="text-[11px] text-rose-600">
              Value out of configured range ({minV ?? '−∞'} to {maxV ?? '∞'}).
            </div>
          )}
        </div>
      );
    }

    if (platform === 'o3' && ren === 'textarea') {
      return (
        <textarea
          disabled={st.isDisabled}
          rows={Number(f.behaviors?.rows) || 3}
          value={val ?? ''}
          onChange={(e) => setVal(storageKey, e.target.value)}
          placeholder={f.behaviors?.placeholder || 'Enter clinical notes…'}
          className="w-full px-2.5 py-2 text-xs rounded-md border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 disabled:opacity-50"
        />
      );
    }

    return (
      <input
        disabled={st.isDisabled}
        type={kind === 'date' ? 'date' : kind === 'datetime' ? 'datetime-local' : 'text'}
        value={val ?? ''}
        onChange={(e) => setVal(storageKey, e.target.value)}
        placeholder={f.behaviors?.placeholder || (kind === 'drug' ? 'Search drug…' : 'Enter value…')}
        className="w-full h-9 px-2.5 text-xs rounded-md border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 disabled:opacity-50"
      />
    );
  };

  const toolbar = (
    <div className="flex flex-wrap items-center justify-between gap-2 px-3 py-2 border-b border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-900/60">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-xs font-bold">
          {platform === 'o3' ? 'OpenMRS 3 Live Preview' : 'Bahmni Live Preview'} — {model?.formName}
        </span>
        {isFormReadonly && (
          <Badge variant="danger">
            <Lock className="w-3 h-3 mr-1 inline" /> Read-Only Form
          </Badge>
        )}
        {timeLockHours > 0 && (
          <Badge variant="warning">
            <Clock className="w-3 h-3 mr-1 inline" /> Edit lock after {timeLockHours}h
          </Badge>
        )}
        {hiddenCount > 0 && <Badge variant="warning">{hiddenCount} hidden by rule</Badge>}
        {showValidation && missingRequiredCount > 0 && (
          <Badge variant="danger">{missingRequiredCount} mandatory missing</Badge>
        )}
        {showValidation && missingRequiredCount === 0 && (
          <Badge variant="success">
            <CheckCircle2 className="w-3 h-3 mr-1 inline" /> Mandatory OK
          </Badge>
        )}
      </div>
      <div className="flex items-center gap-1.5">
        <Button size="sm" variant="secondary" onClick={() => setShowValidation(true)}>
          Test Validation
        </Button>
        <Button
          size="sm"
          variant="secondary"
          onClick={() => {
            setValues({});
            setShowValidation(false);
            setRepeatCounts({});
          }}
        >
          <RotateCcw className="w-3 h-3 mr-1" /> Reset
        </Button>
        <button
          type="button"
          onClick={() => setExpanded((v) => !v)}
          className="p-1.5 rounded-lg border border-slate-200 dark:border-slate-700 hover:bg-white dark:hover:bg-slate-800"
          title={expanded ? 'Exit full preview' : 'Expand full preview'}
        >
          {expanded ? <Minimize2 className="w-3.5 h-3.5" /> : <Maximize2 className="w-3.5 h-3.5" />}
        </button>
      </div>
    </div>
  );

  const safePageIdx = pageIdx < (model?.pages?.length || 1) ? pageIdx : 0;

  const body =
    allFields.length === 0 ? (
      <div className="p-10 text-center text-xs text-slate-400">
        This form has no fields yet. Load an existing form or add concepts on the left to see the live interactive preview.
      </div>
    ) : platform === 'o3' ? (
      <div className="grid grid-cols-1 md:grid-cols-12 min-h-[300px]">
        <div className="md:col-span-3 border-b md:border-b-0 md:border-r border-slate-200 dark:border-slate-800 p-2 bg-slate-50/70 dark:bg-slate-900/40 space-y-1">
          {(model?.pages || []).map((p, pi) => (
            <button
              key={p.id}
              type="button"
              onClick={() => setPageIdx(pi)}
              className={`w-full text-left px-3 py-2 rounded-lg text-xs font-medium transition-colors ${
                safePageIdx === pi
                  ? 'bg-violet-600 text-white shadow-sm'
                  : 'hover:bg-slate-200/70 dark:hover:bg-slate-800 text-slate-700 dark:text-slate-300'
              }`}
            >
              {p.label}
            </button>
          ))}
        </div>
        <div className="md:col-span-9 p-4 space-y-3 bg-white dark:bg-slate-950">
          {(model?.pages?.[safePageIdx]?.sections || []).map((s) => {
            const isCollapsed = Boolean(collapsedSecs[s.id]);
            return (
              <div key={s.id} className="border border-slate-200 dark:border-slate-800 rounded-lg overflow-hidden">
                <button
                  type="button"
                  onClick={() => setCollapsedSecs((prev) => ({ ...prev, [s.id]: !isCollapsed }))}
                  className="w-full px-3 py-2 bg-slate-100/80 dark:bg-slate-900 text-xs font-bold flex items-center justify-between border-b border-slate-200 dark:border-slate-800"
                >
                  <span>{s.label}</span>
                  {isCollapsed ? <ChevronRight className="w-3.5 h-3.5" /> : <ChevronDown className="w-3.5 h-3.5" />}
                </button>
                {!isCollapsed && (
                  <div className="p-3.5 space-y-3.5">
                    {(s.fields || []).map((f) => {
                      const st = getFieldState(f);
                      if (st.isHidden) return null;
                      const missing =
                        showValidation && st.isRequired && getFieldKind(f) !== 'group' && isEmptyVal(values[f.id]);
                      return (
                        <div key={f.id} className="space-y-1">
                          <label className="text-xs font-medium flex flex-wrap items-center gap-1.5">
                            <span>{f.label}</span>
                            {st.isRequired && <span className="text-rose-500 font-bold">*</span>}
                            {st.isDisabled && <Badge variant="neutral">Read-Only</Badge>}
                          </label>
                          {renderControl(f, st)}
                          {missing && <div className="text-[11px] text-rose-600">This field is required.</div>}
                          {st.ruleErr && (
                            <div className="text-[11px] text-rose-600 flex items-center gap-1">
                              <AlertTriangle className="w-3 h-3" /> {st.ruleErr}
                            </div>
                          )}
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      </div>
    ) : (
      <div className="p-3.5 space-y-3 bg-white dark:bg-slate-950">
        {(model?.pages || []).flatMap((p) => p.sections || []).map((s) => {
          const isRepSec = Boolean(s.behaviors?.allowAddMore);
          const secCount = isRepSec ? Math.max(1, repeatCounts[s.id] || 1) : 1;
          return (
            <div key={s.id} className="border border-slate-200 dark:border-slate-800 rounded-md overflow-hidden">
              <div className="px-3 py-1.5 bg-slate-200/75 dark:bg-slate-800 text-xs font-bold flex items-center justify-between">
                <span>{s.label}</span>
                {isRepSec && (
                  <button
                    type="button"
                    onClick={() => setRepeatCounts((p) => ({ ...p, [s.id]: secCount + 1 }))}
                    className="text-[10px] px-2 py-0.5 rounded bg-white dark:bg-slate-900 border border-slate-300 dark:border-slate-700 hover:bg-slate-50"
                  >
                    + Add More
                  </button>
                )}
              </div>
              {Array.from({ length: secCount }).map((_, ri) => {
                const rowEval = isRepSec ? getBahmniRowEval(`__s${ri}`) : bahmniEval;
                return (
                <div key={ri} className="divide-y divide-slate-100 dark:divide-slate-800 border-t first:border-t-0 border-slate-200 dark:border-slate-700">
                  {(s.fields || []).map((f) => {
                    const st = getFieldState(f, rowEval);
                    if (st.isHidden) return null;
                    const fk = isRepSec ? `${f.id}__s${ri}` : f.id;
                    const missing =
                      showValidation && st.isRequired && getFieldKind(f) !== 'group' && isEmptyVal(values[fk]);
                    return (
                      <div key={fk} className="px-3 py-2 space-y-1">
                        <div className="grid grid-cols-1 sm:grid-cols-12 gap-2 items-center text-xs">
                          <div className="sm:col-span-4 font-medium text-slate-700 dark:text-slate-200">
                            {f.label}
                            {st.isRequired && <span className="text-rose-500 ml-0.5">*</span>}
                          </div>
                          <div className="sm:col-span-7">{renderControl(f, st, fk)}</div>
                          <div className="sm:col-span-1 flex justify-end">
                            {!f.behaviors?.disableAddNotes && getFieldKind(f) !== 'group' && (
                              <button
                                type="button"
                                onClick={() => setNotesOpen((prev) => ({ ...prev, [fk]: !prev[fk] }))}
                                className="p-1 text-slate-400 hover:text-slate-700"
                                title="Add notes"
                              >
                                <MessageSquare className="w-3.5 h-3.5" />
                              </button>
                            )}
                          </div>
                        </div>
                        {notesOpen[fk] && (
                          <input
                            value={notesVal[fk] || ''}
                            onChange={(e) => setNotesVal((prev) => ({ ...prev, [fk]: e.target.value }))}
                            placeholder="Optional clinical note…"
                            className="w-full h-8 px-2.5 text-xs rounded border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-900"
                          />
                        )}
                        {missing && <div className="text-[11px] text-rose-600 sm:ml-[33.3%]">Mandatory field is empty.</div>}
                        {st.ruleErr && (
                          <div className="text-[11px] text-rose-600 sm:ml-[33.3%] flex items-center gap-1">
                            <AlertTriangle className="w-3 h-3" /> {st.ruleErr}
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
                );
              })}
            </div>
          );
        })}
      </div>
    );

  const shell = (
    <div
      className={`rounded-xl border overflow-hidden shadow-sm ${
        platform === 'bahmni'
          ? 'border-amber-200 dark:border-amber-800'
          : 'border-violet-200 dark:border-violet-800'
      }`}
    >
      {toolbar}
      {body}
    </div>
  );

  if (expanded) {
    return (
      <div className="fixed inset-0 z-50 bg-black/60 p-4 md:p-8 overflow-y-auto">
        <div className="max-w-5xl mx-auto">{shell}</div>
      </div>
    );
  }
  return shell;
};

export default InteractiveFormPreview;
