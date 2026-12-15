import React, { useId } from 'react';
import { Calendar, Clock } from 'lucide-react';
import Select from './Select';
import TextInput from './TextInput';

const CRON_MACROS = {
  '@hourly': '0 * * * *',
  '@daily': '0 0 * * *',
  '@midnight': '0 0 * * *',
  '@weekly': '0 0 * * 0',
  '@monthly': '0 0 1 * *',
};

const DOW_MAP = {
  sun: 0,
  mon: 1,
  tue: 2,
  wed: 3,
  thu: 4,
  fri: 5,
  sat: 6,
};

export const WEEKDAY_OPTIONS = [
  { value: 0, short: 'Sun', label: 'Sunday' },
  { value: 1, short: 'Mon', label: 'Monday' },
  { value: 2, short: 'Tue', label: 'Tuesday' },
  { value: 3, short: 'Wed', label: 'Wednesday' },
  { value: 4, short: 'Thu', label: 'Thursday' },
  { value: 5, short: 'Fri', label: 'Friday' },
  { value: 6, short: 'Sat', label: 'Saturday' },
];

const INTERVAL_HOUR_OPTIONS = [2, 3, 4, 6, 8, 12];

const formatHour12Label = (h) => {
  const hh = String(h).padStart(2, '0');
  const period = h < 12 ? 'AM' : 'PM';
  const h12 = h % 12 === 0 ? 12 : h % 12;
  return `${hh} (${h12}:00 ${period})`;
};

const formatTime12 = (h, m) => {
  const period = h < 12 ? 'AM' : 'PM';
  const h12 = h % 12 === 0 ? 12 : h % 12;
  return `${String(h12).padStart(2, '0')}:${String(m).padStart(2, '0')} ${period}`;
};

const HOUR_OPTIONS = Array.from({ length: 24 }, (_, h) => ({
  value: String(h),
  label: formatHour12Label(h),
}));

const MINUTE_OPTIONS = Array.from({ length: 60 }, (_, m) => ({
  value: String(m),
  label: String(m).padStart(2, '0'),
}));

const DAY_OF_MONTH_OPTIONS = Array.from({ length: 31 }, (_, i) => ({
  value: String(i + 1),
  label: `Day ${i + 1}`,
}));

const parseDowField = (rawDow) => {
  const selected = new Set();
  for (const part of String(rawDow || '').split(',')) {
    const clean = part.trim().toLowerCase();
    if (!clean || clean.includes('/')) return null;
    if (clean.includes('-')) {
      const [sRaw, eRaw] = clean.split('-', 2);
      const s = DOW_MAP[sRaw] ?? Number(sRaw);
      const e = DOW_MAP[eRaw] ?? Number(eRaw);
      if (!Number.isInteger(s) || !Number.isInteger(e) || s < 0 || e > 7 || s > e) return null;
      for (let d = s; d <= e; d += 1) selected.add(d === 7 ? 0 : d);
    } else {
      const val = DOW_MAP[clean] ?? Number(clean);
      if (!Number.isInteger(val) || val < 0 || val > 7) return null;
      selected.add(val === 7 ? 0 : val);
    }
  }
  return selected.size > 0 ? Array.from(selected).sort((a, b) => a - b) : null;
};

export const parseCronToScheduleState = (expr) => {
  const cleaned = String(expr || '0 2 * * *').trim();
  const expanded = CRON_MACROS[cleaned.toLowerCase()] || cleaned;
  const parts = expanded.split(/\s+/);
  const fallback = {
    frequency: 'custom',
    hour: 2,
    minute: 0,
    intervalHours: 6,
    weekdays: [0],
    dayOfMonth: 1,
    rawCron: cleaned,
  };
  if (parts.length !== 5) return fallback;

  const [minStr, hourStr, domStr, monStr, dowStr] = parts;
  const minute = Number(minStr);
  if (!/^\d+$/.test(minStr) || minute < 0 || minute > 59 || monStr !== '*') {
    return fallback;
  }

  // Hourly: "<m> * * * *"
  if (hourStr === '*' && domStr === '*' && dowStr === '*') {
    return { ...fallback, frequency: 'hourly', minute };
  }

  // Every N hours: "<m> */N * * *"
  if (/^\*\/\d+$/.test(hourStr) && domStr === '*' && dowStr === '*') {
    const step = Number(hourStr.slice(2));
    if (INTERVAL_HOUR_OPTIONS.includes(step)) {
      return { ...fallback, frequency: 'interval_hours', intervalHours: step, minute };
    }
    return fallback;
  }

  const hour = Number(hourStr);
  if (!/^\d+$/.test(hourStr) || hour < 0 || hour > 23) {
    return fallback;
  }

  // Daily: "<m> <h> * * *"
  if (domStr === '*' && dowStr === '*') {
    return { ...fallback, frequency: 'daily', hour, minute };
  }

  // Weekly: "<m> <h> * * <dows>"
  if (domStr === '*' && dowStr !== '*') {
    const weekdays = parseDowField(dowStr);
    if (weekdays) {
      return { ...fallback, frequency: 'weekly', hour, minute, weekdays };
    }
  }

  // Monthly: "<m> <h> <dom> * *"
  const dom = Number(domStr);
  if (/^\d+$/.test(domStr) && dom >= 1 && dom <= 31 && dowStr === '*') {
    return { ...fallback, frequency: 'monthly', hour, minute, dayOfMonth: dom };
  }

  return fallback;
};

export const buildCronFromScheduleState = (state) => {
  const minute = Math.min(59, Math.max(0, Number(state.minute) || 0));
  const hour = Math.min(23, Math.max(0, Number(state.hour) || 0));
  const intervalHours = INTERVAL_HOUR_OPTIONS.includes(Number(state.intervalHours))
    ? Number(state.intervalHours)
    : 6;
  const weekdays =
    Array.isArray(state.weekdays) && state.weekdays.length > 0
      ? Array.from(new Set(state.weekdays.map((d) => Number(d) % 7))).sort((a, b) => a - b)
      : [0];
  const dayOfMonth = Math.min(31, Math.max(1, Number(state.dayOfMonth) || 1));

  switch (state.frequency) {
    case 'hourly':
      return `${minute} * * * *`;
    case 'interval_hours':
      return `${minute} */${intervalHours} * * *`;
    case 'weekly':
      return `${minute} ${hour} * * ${weekdays.join(',')}`;
    case 'monthly':
      return `${minute} ${hour} ${dayOfMonth} * *`;
    case 'daily':
    default:
      return `${minute} ${hour} * * *`;
  }
};

export const describeCronExpression = (expr) => {
  const state = parseCronToScheduleState(expr);
  const mm = String(state.minute).padStart(2, '0');
  if (state.frequency === 'hourly') {
    return `Runs every hour at minute :${mm}`;
  }
  if (state.frequency === 'interval_hours') {
    return `Runs every ${state.intervalHours} hours at minute :${mm}`;
  }
  if (state.frequency === 'daily') {
    return `Runs daily at ${formatTime12(state.hour, state.minute)}`;
  }
  if (state.frequency === 'weekly') {
    const names = state.weekdays
      .map((d) => WEEKDAY_OPTIONS.find((w) => w.value === d)?.short)
      .filter(Boolean);
    return `Runs weekly (${names.join(', ')}) at ${formatTime12(state.hour, state.minute)}`;
  }
  if (state.frequency === 'monthly') {
    return `Runs monthly on day ${state.dayOfMonth} at ${formatTime12(state.hour, state.minute)}`;
  }
  return `Custom schedule (${state.rawCron})`;
};

export const formatScheduleTimestamp = (iso) => {
  if (!iso) return 'Never';
  const raw = String(iso).trim();
  const parsed = new Date(raw);
  if (Number.isNaN(parsed.getTime())) {
    return raw.slice(0, 19).replace('T', ' ');
  }
  const yyyy = parsed.getFullYear();
  const mm = String(parsed.getMonth() + 1).padStart(2, '0');
  const dd = String(parsed.getDate()).padStart(2, '0');
  const hh = String(parsed.getHours()).padStart(2, '0');
  const mi = String(parsed.getMinutes()).padStart(2, '0');
  const ss = String(parsed.getSeconds()).padStart(2, '0');
  return `${yyyy}-${mm}-${dd} ${hh}:${mi}:${ss}`;
};

/**
 * Zoom-style Recurrence Builder
 * Replaces technical 5-field cron inputs with plain Frequency, Hour, Minute, and Weekday/Day selectors
 * while emitting valid 5-field cron expressions cleanly.
 */
const ScheduleBuilder = ({
  value,
  onChange,
  timezoneLabel = '',
  idPrefix,
  className = '',
}) => {
  const autoId = useId();
  const prefix = idPrefix || autoId;
  const state = parseCronToScheduleState(value);

  const updateSchedule = (patch) => {
    const next = { ...state, ...patch };
    if (next.frequency === 'custom') return;
    onChange?.(buildCronFromScheduleState(next));
  };

  const toggleWeekday = (dayVal) => {
    const exists = state.weekdays.includes(dayVal);
    if (exists && state.weekdays.length <= 1) {
      return;
    }
    const nextDays = exists
      ? state.weekdays.filter((d) => d !== dayVal)
      : [...state.weekdays, dayVal].sort((a, b) => a - b);
    updateSchedule({ weekdays: nextDays });
  };

  const showHourPicker = state.frequency === 'daily' || state.frequency === 'weekly' || state.frequency === 'monthly';

  const freqOptions = [
    { value: 'daily', label: 'Daily' },
    { value: 'weekly', label: 'Weekly' },
    { value: 'interval_hours', label: 'Every N Hours' },
    { value: 'hourly', label: 'Hourly' },
    { value: 'monthly', label: 'Monthly' },
    ...(state.frequency === 'custom' ? [{ value: 'custom', label: 'Custom (Existing Rule)' }] : []),
  ];

  const gridColsClass =
    state.frequency === 'hourly' || state.frequency === 'monthly'
      ? 'grid-cols-1 sm:grid-cols-2'
      : 'grid-cols-1 sm:grid-cols-3';

  return (
    <div className={`p-3.5 rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-850/60 space-y-3 ${className}`}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <span className="inline-flex items-center gap-1.5 text-xs font-bold uppercase tracking-wider text-slate-700 dark:text-slate-300">
            <Calendar className="w-3.5 h-3.5 text-teal-600 dark:text-teal-400" />
            Recurrence &amp; Run Time
          </span>
          <span className="inline-flex items-center text-[11px] font-medium text-teal-800 dark:text-teal-300 bg-teal-50/80 dark:bg-teal-950/40 border border-teal-200/70 dark:border-teal-800/60 rounded-md px-2 py-0.5">
            {describeCronExpression(value)}
          </span>
        </div>
        {timezoneLabel && (
          <span className="inline-flex items-center gap-1 text-[11px] text-slate-500 dark:text-slate-400">
            <Clock className="w-3 h-3" />
            {timezoneLabel}
          </span>
        )}
      </div>

      <div className={`grid ${gridColsClass} gap-3 items-start`}>
        <Select
          id={`${prefix}-frequency`}
          label="Schedule Frequency"
          value={state.frequency}
          onChange={(e) => {
            const nextFreq = e.target.value;
            if (nextFreq === 'custom') return;
            updateSchedule({ frequency: nextFreq });
          }}
          options={freqOptions}
        />

        {state.frequency === 'interval_hours' && (
          <Select
            id={`${prefix}-interval-hours`}
            label="Repeat Every"
            value={String(state.intervalHours)}
            onChange={(e) => updateSchedule({ intervalHours: Number(e.target.value) })}
            options={INTERVAL_HOUR_OPTIONS.map((h) => ({
              value: String(h),
              label: `Every ${h} Hours`,
            }))}
          />
        )}

        {state.frequency === 'monthly' && (
          <Select
            id={`${prefix}-day-of-month`}
            label="Day of Month"
            value={String(state.dayOfMonth)}
            onChange={(e) => updateSchedule({ dayOfMonth: Number(e.target.value) })}
            options={DAY_OF_MONTH_OPTIONS}
          />
        )}

        {showHourPicker && (
          <Select
            id={`${prefix}-hour`}
            label="Hour"
            value={String(state.hour)}
            onChange={(e) => updateSchedule({ hour: Number(e.target.value) })}
            options={HOUR_OPTIONS}
          />
        )}

        {state.frequency !== 'custom' ? (
          <Select
            id={`${prefix}-minute`}
            label="Minute"
            value={String(state.minute)}
            onChange={(e) => updateSchedule({ minute: Number(e.target.value) })}
            options={MINUTE_OPTIONS}
          />
        ) : (
          <div className="sm:col-span-2">
            <TextInput
              id={`${prefix}-custom-cron`}
              label="Existing Custom Expression"
              value={value || ''}
              onChange={(e) => onChange?.(e.target.value)}
              placeholder="0 2 * * *"
            />
          </div>
        )}
      </div>

      {state.frequency === 'weekly' && (
        <div className="space-y-1.5">
          <span className="block text-xs font-semibold text-slate-700 dark:text-slate-300">
            Repeat On
          </span>
          <div className="flex flex-wrap gap-1.5" role="group" aria-label="Repeat On Days">
            {WEEKDAY_OPTIONS.map((day) => {
              const active = state.weekdays.includes(day.value);
              return (
                <button
                  key={day.value}
                  type="button"
                  aria-pressed={active}
                  onClick={() => toggleWeekday(day.value)}
                  className={`px-3 py-1.5 rounded-lg text-xs font-semibold border transition-colors cursor-pointer ${
                    active
                      ? 'bg-teal-600 text-white border-teal-600 shadow-2xs'
                      : 'bg-white dark:bg-slate-900 text-slate-600 dark:text-slate-300 border-slate-200 dark:border-slate-700 hover:border-teal-400'
                  }`}
                >
                  {day.short}
                </button>
              );
            })}
          </div>
        </div>
      )}
    </div>
  );
};

export default ScheduleBuilder;
