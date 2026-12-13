import React from 'react';
import { Radio, FieldLabel } from '../../ui';

export const LEARNING_SITE_CODES_UPPER = new Set([
  // Phase 1 Learning Site EMR (10)
  'DUB',
  'MKP',
  'ADMT',
  'BT',
  'OLC',
  'TUL',
  'ADR',
  'KRM',
  'JJU',
  'HWS',
  // Phase 1 Learning site DHIS2 (10)
  'APH',
  'HSPH',
  'MKG',
  'ARH',
  'DOR',
  'DNG',
  'FLG',
  'IJB',
  'MRW',
  'ASYT',
]);

export const LEARNING_SITE_NAME_ALIASES = new Set([
  'dubti primary hospital',
  'dubti general hospital',
  'meki primary hospital',
  'adama hospital medical college',
  'adama teaching hospital',
  'batu general hospital',
  'batu primary hospital',
  'olenciti hospital',
  'olenchity primary hospital',
  'tula primary hospital',
  'adare general hospital',
  'adare gh',
  'karamara',
  'karamara primary hospital',
  'karamara general hospital',
  'jijiga referral hospital',
  'jigjiga university sultana shake hassen yebere comprehensive specialized hospital',
  'hawassa university comprehensive specialized hospital',
  'hawassa u/csh',
  'adigudom primary hospital',
  'hagereselam primary hospital',
  'mekelle general hospital',
  'ayder referral hospital',
  'dore bafano primary hospital',
  'dangela ph',
  'felegehiwot referral',
  'injibara general hospital',
  'merawi ph',
  'ayssaita primary hospital',
]);

const normalizeName = (val) => String(val || '').trim().toLowerCase().replace(/\s+/g, ' ');

export const normalizeVisitTypeList = (visitTypeName, visitTypeNames) => {
  const out = [];
  const seen = new Set();
  const push = (raw) => {
    if (!raw) return;
    if (Array.isArray(raw)) {
      raw.forEach(push);
      return;
    }
    String(raw)
      .split(/[,;]+/)
      .map((s) => s.trim())
      .filter(Boolean)
      .forEach((item) => {
        const key = item.toLowerCase();
        if (!seen.has(key)) {
          seen.add(key);
          out.push(item);
        }
      });
  };
  if (Array.isArray(visitTypeNames) && visitTypeNames.length > 0) {
    push(visitTypeNames);
  } else {
    push(visitTypeName);
  }
  return out;
};

export const classifyVisitTypesProgram = (visitTypeName, visitTypeNames) => {
  const list = normalizeVisitTypeList(visitTypeName, visitTypeNames);
  let hasNeo = false;
  let hasMat = false;
  list.forEach((item) => {
    const low = item.toLowerCase();
    if (/(nicu|neonatal|ncu|newborn)/i.test(low)) {
      hasNeo = true;
    } else if (
      /(delivery|labour|labor|obs|obstetric|gyn|gynecology|gynaecology|maternity|mch|anc|pnc|postnatal|postpartum)/i.test(
        low
      )
    ) {
      hasMat = true;
    }
  });
  if (hasNeo && hasMat) return 'mixed';
  if (hasNeo) return 'neonatal';
  if (hasMat) return 'maternal';
  return '';
};

export const isNeonatalVisitType = (visitTypeName, visitTypeNames) =>
  classifyVisitTypesProgram(visitTypeName, visitTypeNames) === 'neonatal';

export const isLearningSiteFacility = ({ facilities = [], facilityCode = '', facilityName = '' }) => {
  const normCode = String(facilityCode || '').trim().toUpperCase();
  const normName = normalizeName(facilityName);
  const matched = (facilities || []).find((f) => {
    const fCode = String(f?.code || '').trim().toUpperCase();
    const fName = normalizeName(f?.name);
    return (normCode && fCode === normCode) || (normName && fName === normName);
  });

  if (matched && typeof matched.is_learning_site === 'boolean') {
    return matched.is_learning_site;
  }

  const candidateCode = normCode || String(matched?.code || '').trim().toUpperCase();
  if (candidateCode && LEARNING_SITE_CODES_UPPER.has(candidateCode)) {
    return true;
  }
  const candidateName = normName || normalizeName(matched?.name);
  return Boolean(candidateName && LEARNING_SITE_NAME_ALIASES.has(candidateName));
};

export const canUseNeonatalNidTarget = ({
  facilities = [],
  facilityCode = '',
  facilityName = '',
  visitTypeName = '',
  visitTypeNames = null,
}) =>
  isLearningSiteFacility({ facilities, facilityCode, facilityName }) &&
  isNeonatalVisitType(visitTypeName, visitTypeNames);

/**
 * Conditional Neonatal Destination Selector (To NCF vs To NID)
 * Rendered ONLY when selected facility is one of the 20 Phase 1 Learning Sites
 * AND Visit Type maps to Neonatal Care Form (NICU / Neonatal / NCU).
 */
export const NeonatalTargetSelector = ({
  value = 'ncf',
  onChange,
  facilities = [],
  facilityCode = '',
  facilityName = '',
  visitTypeName = '',
  visitTypeNames = null,
  namePrefix = 'neonatal_dest',
}) => {
  const eligible = canUseNeonatalNidTarget({
    facilities,
    facilityCode,
    facilityName,
    visitTypeName,
    visitTypeNames,
  });

  if (!eligible) {
    return null;
  }

  const current = String(value || 'ncf').toLowerCase() === 'nid' ? 'nid' : 'ncf';

  const handleCardKeyDown = (e, targetVal) => {
    if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault();
      onChange?.(targetVal);
    }
  };

  return (
    <div className="p-4 bg-teal-50/40 dark:bg-teal-950/20 border border-teal-200 dark:border-teal-800/80 rounded-xl space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <FieldLabel
          label="Neonatal Sync Destination"
          tooltip="Choose whether NICU records from this learning site go to Neonatal Care Form (NCF) or are merged into Neonatal Intensive Data (NID)."
          className="[&_label]:uppercase [&_label]:tracking-wider [&_label]:font-bold"
        />
        <span className="inline-flex items-center px-2 py-0.5 rounded bg-teal-100 dark:bg-teal-900/60 text-teal-800 dark:text-teal-200 text-[10px] font-semibold">
          Phase 1 Learning Site · NICU
        </span>
      </div>

      <div
        role="radiogroup"
        aria-label="Neonatal Sync Destination"
        className="grid grid-cols-1 sm:grid-cols-2 gap-3"
      >
        <div
          role="radio"
          aria-checked={current === 'ncf'}
          tabIndex={0}
          onClick={() => onChange?.('ncf')}
          onKeyDown={(e) => handleCardKeyDown(e, 'ncf')}
          className={`p-3 rounded-xl border cursor-pointer transition flex items-start gap-3 focus:outline-none focus-visible:ring-2 focus-visible:ring-teal-500 ${
            current === 'ncf'
              ? 'bg-white dark:bg-slate-900 border-teal-500 ring-1 ring-teal-500 shadow-xs'
              : 'bg-white/70 dark:bg-slate-800/70 border-slate-200 dark:border-slate-700 hover:bg-white dark:hover:bg-slate-800'
          }`}
        >
          <Radio
            name={`${namePrefix}_neonatal_target`}
            checked={current === 'ncf'}
            onChange={() => onChange?.('ncf')}
          />
          <div className="min-w-0">
            <span className="font-bold text-xs text-slate-900 dark:text-slate-100 block">
              To NCF
            </span>
            <span className="text-[11px] text-slate-500 dark:text-slate-400 block mt-0.5">
              Sync EMR neonatal records into DHIS2 Neonatal Care Form (NCF) only.
            </span>
          </div>
        </div>

        <div
          role="radio"
          aria-checked={current === 'nid'}
          tabIndex={0}
          onClick={() => onChange?.('nid')}
          onKeyDown={(e) => handleCardKeyDown(e, 'nid')}
          className={`p-3 rounded-xl border cursor-pointer transition flex items-start gap-3 focus:outline-none focus-visible:ring-2 focus-visible:ring-teal-500 ${
            current === 'nid'
              ? 'bg-white dark:bg-slate-900 border-teal-500 ring-1 ring-teal-500 shadow-xs'
              : 'bg-white/70 dark:bg-slate-800/70 border-slate-200 dark:border-slate-700 hover:bg-white dark:hover:bg-slate-800'
          }`}
        >
          <Radio
            name={`${namePrefix}_neonatal_target`}
            checked={current === 'nid'}
            onChange={() => onChange?.('nid')}
          />
          <div className="min-w-0">
            <span className="font-bold text-xs text-slate-900 dark:text-slate-100 block">
              EMR to NID (To NID)
            </span>
            <span className="text-[11px] text-slate-500 dark:text-slate-400 block mt-0.5">
              Merged 2-stage pipeline: EMR → NCF, then automatically NCF → NID for this facility.
            </span>
          </div>
        </div>
      </div>
    </div>
  );
};

export default NeonatalTargetSelector;
