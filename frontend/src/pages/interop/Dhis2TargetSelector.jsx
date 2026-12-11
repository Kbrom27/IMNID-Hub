import React from 'react';
import { Radio, FieldLabel } from '../../ui';

/**
 * Dhis2TargetSelector Component
 * Allows selecting Online (Central) or Offline (Local) DHIS2 target using credentials from Connection Vault.
 */
export const Dhis2TargetSelector = ({ target, setTarget, vaultConns = {} }) => {
  const online = vaultConns.online;
  const offline = vaultConns.offline;
  const onlineUrl = online?.effective_url || online?.configured_url || online?.base_url || '';
  const offlineUrl = offline?.effective_url || offline?.configured_url || offline?.base_url || '';

  const handleCardKeyDown = (e, val) => {
    if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault();
      setTarget(val);
    }
  };

  return (
    <div className="p-4 bg-slate-50 dark:bg-slate-850 border border-slate-200 dark:border-slate-800 rounded-xl space-y-3">
      <div className="flex items-center justify-between">
        <FieldLabel
          label="DHIS2 Destination Instance"
          tooltip="Select whether to send synced records to the Online central DHIS2 server or your local Offline DHIS2 instance."
          className="[&_label]:uppercase [&_label]:tracking-wider [&_label]:font-bold"
        />
        <span className="text-[11px] text-slate-500">Using Vault Credentials</span>
      </div>
      <div role="radiogroup" aria-label="DHIS2 Destination Instance" className="grid grid-cols-1 sm:grid-cols-2 gap-3">
        <div
          role="radio"
          aria-checked={target === 'online'}
          tabIndex={0}
          onClick={() => setTarget('online')}
          onKeyDown={(e) => handleCardKeyDown(e, 'online')}
          className={`p-3 rounded-xl border cursor-pointer transition flex items-start gap-3 focus:outline-none focus-visible:ring-2 focus-visible:ring-teal-500 ${
            target === 'online'
              ? 'bg-teal-50/80 dark:bg-teal-950/20 border-teal-500 ring-1 ring-teal-500'
              : 'bg-white dark:bg-slate-800 border-slate-200 dark:border-slate-700 hover:bg-slate-50 dark:hover:bg-slate-750'
          }`}
        >
          <Radio
            name="dhis2_dest"
            checked={target === 'online'}
            onChange={() => setTarget('online')}
          />
          <div className="min-w-0">
            <span className="font-bold text-xs text-slate-900 dark:text-slate-100 block">
              Online DHIS2 (Central)
            </span>
            <span className="text-[11px] text-slate-500 font-mono block truncate max-w-[240px] mt-0.5">
              {onlineUrl || 'Not configured in Settings'}
            </span>
            {onlineUrl ? (
              <span className="inline-block mt-1.5 px-2 py-0.5 bg-emerald-50 dark:bg-emerald-950 text-emerald-700 dark:text-emerald-300 border border-emerald-200 dark:border-emerald-800 rounded text-[10px] font-semibold">
                {online?.source === 'env' ? 'From Environment' : 'Saved in Vault'} ({online?.username || 'admin'})
              </span>
            ) : (
              <span className="inline-block mt-1.5 px-2 py-0.5 bg-amber-50 dark:bg-amber-950 text-amber-700 dark:text-amber-300 border border-amber-200 dark:border-amber-800 rounded text-[10px] font-semibold">
                Not Configured — Open Settings
              </span>
            )}
          </div>
        </div>

        <div
          role="radio"
          aria-checked={target === 'offline'}
          tabIndex={0}
          onClick={() => setTarget('offline')}
          onKeyDown={(e) => handleCardKeyDown(e, 'offline')}
          className={`p-3 rounded-xl border cursor-pointer transition flex items-start gap-3 focus:outline-none focus-visible:ring-2 focus-visible:ring-teal-500 ${
            target === 'offline'
              ? 'bg-teal-50/80 dark:bg-teal-950/20 border-teal-500 ring-1 ring-teal-500'
              : 'bg-white dark:bg-slate-800 border-slate-200 dark:border-slate-700 hover:bg-slate-50 dark:hover:bg-slate-750'
          }`}
        >
          <Radio
            name="dhis2_dest"
            checked={target === 'offline'}
            onChange={() => setTarget('offline')}
          />
          <div className="min-w-0">
            <span className="font-bold text-xs text-slate-900 dark:text-slate-100 block">
              Offline DHIS2 (Local)
            </span>
            <span className="text-[11px] text-slate-500 font-mono block truncate max-w-[240px] mt-0.5">
              {offlineUrl || 'Not configured in Settings'}
            </span>
            {offlineUrl ? (
              <span className="inline-block mt-1.5 px-2 py-0.5 bg-sky-50 dark:bg-sky-950/60 text-sky-700 dark:text-sky-300 border border-sky-200 dark:border-sky-800 rounded text-[10px] font-semibold">
                {offline?.source === 'env' ? 'From Environment' : 'Saved in Vault'} ({offline?.username || 'admin'})
              </span>
            ) : (
              <span className="inline-block mt-1.5 px-2 py-0.5 bg-amber-50 dark:bg-amber-950 text-amber-700 dark:text-amber-300 border border-amber-200 dark:border-amber-800 rounded text-[10px] font-semibold">
                Not Configured — Open Settings
              </span>
            )}
          </div>
        </div>
      </div>
    </div>
  );
};

export default Dhis2TargetSelector;
