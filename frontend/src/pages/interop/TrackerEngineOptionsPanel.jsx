import React from 'react';
import { AdvancedOptionsPanel, OptionCard, Select, TextInput } from '../../ui';

/**
 * Shared DHIS2 Tracker Engine & Batch Tuning panel for Bahmni and OpenMRS 3 pages.
 */
export const TrackerEngineOptionsPanel = ({
  form,
  setForm,
  isOpen,
  onToggle,
  idPrefix = 'interop',
}) => {
  const isModified =
    form.use_tracker_api === false ||
    Number(form.batch_size) !== 50 ||
    form.atomic_mode !== 'OBJECT';

  const resetDefaults = () => {
    setForm({
      ...form,
      use_tracker_api: true,
      batch_size: 50,
      atomic_mode: 'OBJECT',
    });
  };

  return (
    <AdvancedOptionsPanel
      title="Sync Engine & Batch Tuning"
      hint="DHIS2 Tracker endpoint version, batch size, and rollback behavior"
      isOpen={isOpen}
      onToggle={onToggle}
      isModified={isModified}
      summaryChips={[
        {
          label: 'API',
          value: form.use_tracker_api ? 'Tracker 2.41' : 'Legacy 2.3x',
          modified: !form.use_tracker_api,
        },
        {
          label: 'Batch',
          value: form.batch_size,
          modified: Number(form.batch_size) !== 50,
        },
        {
          label: 'Atomic',
          value: form.atomic_mode,
          modified: form.atomic_mode !== 'OBJECT',
        },
      ]}
      presets={[
        {
          label: 'Standard',
          active: !isModified,
          onClick: () => {
            resetDefaults();
            if (isOpen && onToggle) onToggle();
          },
        },
        {
          label: 'Custom',
          active: Boolean(isOpen),
          onClick: () => {
            if (!isOpen && onToggle) onToggle();
          },
        },
      ]}
      onReset={resetDefaults}
    >
      <div className="grid grid-cols-1 md:grid-cols-3 gap-3 items-start">
        <OptionCard
          id={`${idPrefix}-tracker-api`}
          title="Batched Tracker API"
          description="Uses DHIS2 2.41+ POST /api/tracker endpoint"
          tooltip="Recommended for DHIS2 2.41+. Uncheck only for legacy DHIS2 2.3x instances."
          checked={Boolean(form.use_tracker_api)}
          onChange={(e) => setForm({ ...form, use_tracker_api: e.target.checked })}
        />
        <TextInput
          id={`${idPrefix}-batch-size`}
          label="Batch Size (1–200)"
          tooltip="Number of tracker records sent in each batch request to DHIS2 (between 1 and 200)."
          type="number"
          min={1}
          max={200}
          value={String(form.batch_size)}
          onChange={(e) =>
            setForm({
              ...form,
              batch_size: Math.min(200, Math.max(1, Number(e.target.value) || 50)),
            })
          }
        />
        <Select
          id={`${idPrefix}-atomic-mode`}
          label="Atomic Mode"
          tooltip="OBJECT imports valid records in a batch and logs bad ones; ALL rolls back the entire batch on any error."
          value={form.atomic_mode}
          onChange={(e) => setForm({ ...form, atomic_mode: e.target.value })}
          options={[
            { value: 'OBJECT', label: 'OBJECT (Partial batch + self-heal)' },
            { value: 'ALL', label: 'ALL (All-or-nothing batch)' },
          ]}
        />
      </div>
    </AdvancedOptionsPanel>
  );
};

export default TrackerEngineOptionsPanel;
