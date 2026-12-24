import React from 'react';
import { describe, it, expect, vi, afterEach } from 'vitest';
import { render, screen, fireEvent, cleanup, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import Modal from '../ui/Modal';
import JobPanel from '../ui/JobPanel';
import LogViewer from '../ui/LogViewer';
import { ToastProvider } from '../ui/ToastProvider';
import { TextInput, Select, Checkbox, FileDropzone, DirectoryPicker, FieldLabel } from '../ui';
import { TrendBarAreaChart, DonutMetricChart, HorizontalBreakdownChart } from '../ui/Charts';
import SearchableFacilitySelect from '../pages/interop/SearchableFacilitySelect';
import { I18nProvider, useI18n } from '../context/I18nContext';
import Sidebar from '../components/Sidebar';
import { SessionExpiryModal } from '../components/SessionGuardModals';
import KeyboardShortcutsModal from '../components/KeyboardShortcutsModal';
import ActiveJobsTray from '../components/ActiveJobsTray';
import UserManagementPanel from '../pages/UserManagementPanel';
import ValueMappingsPage from '../pages/interop/ValueMappingsPage';
import BahmniPage from '../pages/interop/BahmniPage';
import Openmrs3Page from '../pages/interop/Openmrs3Page';
import SchedulerPage from '../pages/interop/SchedulerPage';
import Legacy21ToolsPage from '../pages/concepts/Legacy21ToolsPage';
import Openmrs3xToolsPage from '../pages/concepts/Openmrs3xToolsPage';
import Dhis2SyncSchedulerPage from '../pages/data-management/Dhis2SyncSchedulerPage';
import RedcapImportPage from '../pages/data-management/RedcapImportPage';
import HmisPreviewExportCard from '../pages/hmis/HmisPreviewExportCard';
import DeliveryRegisterPage from '../pages/hmis/DeliveryRegisterPage';
import NicuRegisterPage from '../pages/hmis/NicuRegisterPage';
import HmisRmhReportPage from '../pages/hmis/HmisRmhReportPage';
import HmisNchReportPage from '../pages/hmis/HmisNchReportPage';
import { gregorianToEthiopian } from '../pages/hmis/useHmisJob';
import AnalysisExportPage from '../pages/data-management/AnalysisExportPage';
import Login from '../pages/Login';
import Topbar from '../components/Topbar';
import Dashboard from '../pages/Dashboard';
import ConceptsIndex from '../pages/concepts/ConceptsIndex';
import DataManagementIndex from '../pages/data-management/DataManagementIndex';
import ThemeProvider from '../context/ThemeContext';
import ActiveJobsContext from '../context/ActiveJobsContext';
import { NavigationGuardProvider } from '../context/NavigationGuardContext';
import useUnsavedChangesGuard from '../hooks/useUnsavedChangesGuard';
import CommandPalette from '../components/CommandPalette';
import { useToast } from '../ui/ToastProvider';
import { clearQueryCache } from '../utils/queryCache';

vi.mock('../context/ConnectionContext', () => ({
  useConnections: () => ({
    summary: { connectedCount: 0, totalCount: 0, list: [], overallHealth: 'operational', offlineSystems: [] },
    loading: false,
    secondsAgo: 5,
    fetchStatus: vi.fn(),
    testSingle: vi.fn(),
    testAll: vi.fn(),
    testingAll: false,
  }),
}));

const { STABLE_AUTH_CONTEXT } = vi.hoisted(() => {
  const stableAuthHeader = () => ({ Authorization: 'Bearer test-token' });
  return {
    STABLE_AUTH_CONTEXT: {
      user: { id: 1, username: 'admin', role: 'admin' },
      token: 'test-token',
      isViewer: false,
      isOperator: true,
      authHeader: stableAuthHeader,
      login: vi.fn(async () => ({ ok: true })),
      changePassword: vi.fn(async () => ({ ok: true })),
      logout: vi.fn(),
    },
  };
});

vi.mock('../context/AuthContext', () => ({
  useAuth: () => STABLE_AUTH_CONTEXT,
}));

afterEach(() => {
  cleanup();
  localStorage.clear();
  clearQueryCache();
});

describe('Enterprise SVG Charts', () => {
  it('renders TrendBarAreaChart with data and empty state', () => {
    const { rerender } = render(
      <TrendBarAreaChart
        title="14-Day Trend"
        primaryLabel="Newborns"
        middleLabel="Maternal"
        secondaryLabel="Rejected"
        data={[
          { date: '2026-12-05', label: 'Dec 05', primary: 8, middle: 4, secondary: 1 },
          { date: '2026-12-06', label: 'Dec 06', primary: 12, middle: 2, secondary: 0 },
        ]}
        renderPointDetail={(pt) => (
          <div data-testid="pinned-detail">
            {pt.date}: {pt.primary} nb / {pt.secondary} rej
          </div>
        )}
      />
    );
    expect(screen.getByText('14-Day Trend')).toBeInTheDocument();
    expect(screen.getByRole('img', { name: '14-Day Trend' })).toBeInTheDocument();
    fireEvent.click(screen.getByText('Dec 05'));
    expect(screen.getByTestId('pinned-detail')).toHaveTextContent('2026-12-05: 8 nb / 1 rej');

    rerender(<TrendBarAreaChart title="Empty Trend" data={[]} emptyText="Nothing yet" />);
    expect(screen.getByText('Nothing yet')).toBeInTheDocument();
  });

  it('renders DonutMetricChart and HorizontalBreakdownChart', () => {
    render(
      <>
        <DonutMetricChart
          title="Outcomes"
          centerValue="95%"
          centerLabel="Success"
          segments={[
            { label: 'Completed', value: 19, color: '#059669' },
            { label: 'Failed', value: 1, color: '#e11d48' },
          ]}
        />
        <HorizontalBreakdownChart
          title="Facilities"
          primaryLegend="Newborns"
          secondaryLegend="Maternal"
          headerAction={<button type="button">Toggle Cohort</button>}
          items={[
            {
              label: 'Adama Teaching Hospital',
              value: 80,
              secondaryValue: 40,
              displayTotal: 120,
              detailText: '80 nb · 40 mat',
              errors: 2,
              sublabel: '3 runs',
            },
          ]}
        />
      </>
    );
    expect(screen.getByText('95%')).toBeInTheDocument();
    expect(screen.getByText('Adama Teaching Hospital')).toBeInTheDocument();
    expect(screen.getByText('(80 nb · 40 mat)')).toBeInTheDocument();
    expect(screen.getByText('(2 err)')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Toggle Cohort' })).toBeInTheDocument();
  });
});

describe('SearchableFacilitySelect (WAI-ARIA Combobox)', () => {
  const facilities = [
    { name: 'Adama Teaching Hospital', code: 'ADMT' },
    { name: 'Meki Primary Hospital', code: 'MKP' },
    { name: 'Bishoftu General Hospital', code: 'BSH' },
  ];

  it('filters by facility code and selects via Enter key', () => {
    const onSelect = vi.fn();
    render(
      <SearchableFacilitySelect
        label="Target Facility"
        value="Adama Teaching Hospital"
        facilities={facilities}
        onSelect={onSelect}
      />
    );

    const trigger = screen.getByRole('combobox');
    fireEvent.click(trigger);

    const searchInput = screen.getByPlaceholderText(/Search facility/i);
    fireEvent.change(searchInput, { target: { value: 'MKP' } });
    expect(screen.getByText(/Meki Primary Hospital/)).toBeInTheDocument();
    expect(screen.queryByText(/Bishoftu General Hospital/)).not.toBeInTheDocument();

    fireEvent.keyDown(searchInput, { key: 'Enter' });
    expect(onSelect).toHaveBeenCalledWith({ name: 'Meki Primary Hospital', code: 'MKP' });
  });
});

describe('Modal WAI-ARIA Accessibility & Focus Trap', () => {
  it('sets dialog ARIA attributes and closes on Escape', () => {
    const onClose = vi.fn();
    render(
      <Modal isOpen={true} onClose={onClose} title="Confirm Sync" description="Review before running">
        <button type="button">First Action</button>
        <button type="button">Second Action</button>
      </Modal>
    );

    const dialog = screen.getByRole('dialog');
    expect(dialog).toHaveAttribute('aria-modal', 'true');
    expect(screen.getByText('Confirm Sync')).toBeInTheDocument();

    fireEvent.keyDown(document, { key: 'Escape' });
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it('preserves input focus across re-renders when typing multiple characters with an inline onClose handler', async () => {
    const FormInModal = () => {
      const [val, setVal] = React.useState('');
      const [open, setOpen] = React.useState(true);
      return (
        <Modal isOpen={open} onClose={() => setOpen(false)} title="Create New User">
          <input
            aria-label="Username"
            value={val}
            onChange={(e) => setVal(e.target.value)}
          />
          <input aria-label="Password" type="password" />
        </Modal>
      );
    };

    render(<FormInModal />);
    const pwInput = screen.getByLabelText('Password');
    pwInput.focus();
    expect(document.activeElement).toBe(pwInput);

    const userInput = screen.getByLabelText('Username');
    userInput.focus();
    fireEvent.change(userInput, { target: { value: 'a' } });
    await new Promise((r) => setTimeout(r, 35));
    expect(document.activeElement).toBe(userInput);

    fireEvent.change(userInput, { target: { value: 'adama_clerk' } });
    await new Promise((r) => setTimeout(r, 35));
    expect(document.activeElement).toBe(userInput);
    expect(userInput).toHaveValue('adama_clerk');
  });
});

describe('I18nContext (English / Amharic)', () => {
  const Harness = () => {
    const { locale, toggleLocale, t } = useI18n();
    return (
      <div>
        <span data-testid="locale">{locale}</span>
        <span data-testid="dash-title">{t('dashboard.title')}</span>
        <button type="button" onClick={toggleLocale}>
          Switch
        </button>
      </div>
    );
  };

  it('switches cleanly between English and Amharic and persists to localStorage', () => {
    render(
      <I18nProvider>
        <Harness />
      </I18nProvider>
    );

    expect(screen.getByTestId('locale')).toHaveTextContent('en');
    expect(screen.getByTestId('dash-title')).toHaveTextContent('Dashboard');

    fireEvent.click(screen.getByRole('button', { name: 'Switch' }));
    expect(screen.getByTestId('locale')).toHaveTextContent('am');
    expect(screen.getByTestId('dash-title')).toHaveTextContent('ዳሽቦርድ');
    expect(localStorage.getItem('imnid_locale')).toBe('am');
  });
});

describe('JobPanel Universal Resume from Checkpoint', () => {
  it('displays saved checkpoint item count and calls POST /api/jobs/:id/resume', async () => {
    const onResume = vi.fn();
    const resumedEvents = [];
    const onEvent = (ev) => resumedEvents.push(ev.detail);
    window.addEventListener('imnid:job-resumed', onEvent);

    const fetchMock = vi.fn(async (url) => {
      if (String(url).includes('/resume')) {
        return {
          ok: true,
          json: async () => ({ status: 'resumed', job_id: 'job-resumed-2', resumed_from_job_id: 'job-fail-1' }),
        };
      }
      return { ok: true, text: async () => '' };
    });
    const origFetch = globalThis.fetch;
    globalThis.fetch = fetchMock;

    try {
      render(
        <ToastProvider>
          <JobPanel
            jobId="job-fail-1"
            jobState={{
              status: 'failed',
              progress: 80,
              message: 'Network timeout at concept 20000',
              can_resume: true,
              checkpoint_summary: { items_done: 20000, stage: 'export_all_concepts' },
            }}
            isStreaming={false}
            onResume={onResume}
          />
        </ToastProvider>
      );

      const resumeBtn = screen.getByRole('button', { name: /Resume from 20,000 items/i });
      expect(resumeBtn).toBeInTheDocument();

      fireEvent.click(resumeBtn);

      await vi.waitFor(() => {
        expect(onResume).toHaveBeenCalledWith(
          'job-resumed-2',
          expect.objectContaining({ status: 'resumed', job_id: 'job-resumed-2' })
        );
      });
      expect(fetchMock).toHaveBeenCalledWith(
        '/api/jobs/job-fail-1/resume',
        expect.objectContaining({ method: 'POST' })
      );
      expect(resumedEvents).toEqual([
        expect.objectContaining({ oldJobId: 'job-fail-1', newJobId: 'job-resumed-2' }),
      ]);
    } finally {
      window.removeEventListener('imnid:job-resumed', onEvent);
      globalThis.fetch = origFetch;
    }
  });
});

describe('Draggable Resizable Sidebar', () => {
  it('expands, snaps to collapsed when dragged narrow, and resets on double-click', () => {
    const setIsCollapsed = vi.fn();
    const onSidebarWidthChange = vi.fn();

    render(
      <MemoryRouter>
        <I18nProvider>
          <Sidebar
            isMobileOpen={false}
            setIsMobileOpen={vi.fn()}
            isCollapsed={false}
            setIsCollapsed={setIsCollapsed}
            sidebarWidth={280}
            onSidebarWidthChange={onSidebarWidthChange}
          />
        </I18nProvider>
      </MemoryRouter>
    );

    const handle = screen.getByRole('separator', { name: /Resize navigation sidebar/i });
    expect(handle).toHaveAttribute('aria-valuenow', '280');

    // Drag right to expand to 360px
    fireEvent.mouseDown(handle, { button: 0, clientX: 280 });
    fireEvent.mouseMove(window, { clientX: 360 });
    expect(setIsCollapsed).toHaveBeenCalledWith(false);
    expect(onSidebarWidthChange).toHaveBeenCalledWith(360);

    // Drag far left below 140px threshold -> snaps collapsed
    fireEvent.mouseMove(window, { clientX: 110 });
    expect(setIsCollapsed).toHaveBeenCalledWith(true);

    // Drag back right past 140px -> expands again
    fireEvent.mouseMove(window, { clientX: 240 });
    expect(setIsCollapsed).toHaveBeenLastCalledWith(false);
    expect(onSidebarWidthChange).toHaveBeenLastCalledWith(240);

    fireEvent.mouseUp(window);

    // Double-click resets cleanly to default 280px
    fireEvent.doubleClick(handle);
    expect(onSidebarWidthChange).toHaveBeenLastCalledWith(280);
  });
});

describe('Enterprise LogViewer (Search, Level Filters & Windowed Rendering)', () => {
  it('filters by severity, highlights search hits, and windows 1,200+ lines for performance', () => {
    const bulkLogs = Array.from({ length: 1200 }, (_, i) => {
      if (i === 1190) return '[ERROR] Network timeout syncing patient ADMT-999';
      if (i === 1191) return '[WARN] Retrying batch 42 after backoff';
      return `[INFO] Synced record #${i + 1} with 0 errors`;
    });

    render(<LogViewer logs={bulkLogs} title="Bulk Sync Stream" />);

    // Windowed tail banner renders when > 500 lines
    expect(screen.getByText(/Showing latest 500 of 1,200 lines/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Load 500 earlier/i })).toBeInTheDocument();

    // Zero-error INFO lines must NOT be misclassified as ERROR
    expect(screen.getByRole('button', { name: 'Errors (1)' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Warnings (1)' })).toBeInTheDocument();

    // Filter to Errors only
    fireEvent.click(screen.getByRole('button', { name: 'Errors (1)' }));
    expect(screen.getByText(/Network timeout syncing patient ADMT-999/i)).toBeInTheDocument();
    expect(screen.queryByText(/Retrying batch 42/i)).not.toBeInTheDocument();

    // Reset to All and search
    fireEvent.click(screen.getByRole('button', { name: /All \(1200\)/i }));
    const searchBox = screen.getByLabelText('Search log lines');
    fireEvent.change(searchBox, { target: { value: 'batch 42' } });
    expect(screen.getByText('batch 42')).toBeInTheDocument();
    expect(screen.getByText('1 / 1200 lines')).toBeInTheDocument();
  });
});

describe('SessionExpiryModal & KeyboardShortcutsModal', () => {
  it('shows 60s countdown warning and triggers Stay Signed In / Sign Out callbacks', () => {
    const onExtend = vi.fn();
    const onLogout = vi.fn();
    render(
      <I18nProvider>
        <SessionExpiryModal secondsRemaining={45} onExtend={onExtend} onLogout={onLogout} />
      </I18nProvider>
    );

    expect(screen.getByText('45s')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /Stay Signed In/i }));
    expect(onExtend).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByRole('button', { name: /Sign Out/i }));
    expect(onLogout).toHaveBeenCalledTimes(1);
  });

  it('opens KeyboardShortcutsModal on ? keypress outside inputs and closes on Escape', () => {
    render(
      <I18nProvider>
        <input aria-label="Regular field" />
        <KeyboardShortcutsModal />
      </I18nProvider>
    );

    // Pressing ? while focused inside an input must NOT open shortcuts
    const input = screen.getByLabelText('Regular field');
    input.focus();
    fireEvent.keyDown(input, { key: '?' });
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();

    // Pressing ? on window opens shortcuts modal
    input.blur();
    fireEvent.keyDown(window, { key: '?' });
    expect(screen.getByRole('dialog')).toBeInTheDocument();
    expect(screen.getByText(/Open Command Palette/i)).toBeInTheDocument();

    // Escape closes modal
    fireEvent.keyDown(document, { key: 'Escape' });
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });
});

describe('ActiveJobsTray (Global Floating Operations Dock)', () => {
  it('renders running jobs and resumable checkpoints and invokes resumeJob', async () => {
    const resumeJob = vi.fn(async () => 'job-new-99');
    const cancelJob = vi.fn();
    render(
      <MemoryRouter>
        <I18nProvider>
          <ActiveJobsContext.Provider
            value={{
              jobs: [],
              runningJobs: [
                { id: 'run-11112222', action: 'o3_full_sync', module: 'interop', status: 'running', progress: 64, message: 'Syncing newborns' },
              ],
              recentResumableJobs: [
                {
                  id: 'fail-33334444',
                  action: 'export_all_concepts',
                  module: 'concepts',
                  status: 'failed',
                  can_resume: true,
                  checkpoint_summary: { items_done: 20000 },
                },
              ],
              isTrayOpen: true,
              setIsTrayOpen: vi.fn(),
              toggleTray: vi.fn(),
              refreshJobs: vi.fn(),
              cancelJob,
              resumeJob,
            }}
          >
            <ActiveJobsTray />
          </ActiveJobsContext.Provider>
        </I18nProvider>
      </MemoryRouter>
    );

    expect(screen.getByText('o3_full_sync')).toBeInTheDocument();
    expect(screen.getByText('64%')).toBeInTheDocument();
    expect(screen.getByText(/20,000 items saved/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /Resume/i }));
    await vi.waitFor(() => {
      expect(resumeJob).toHaveBeenCalledWith(expect.objectContaining({ id: 'fail-33334444' }));
    });
  });
});

describe('UserManagementPanel (Inline Validation & Searchable Facility Multi-Select)', () => {
  it('validates duplicate usernames/short passwords and lets admins pick facilities', async () => {
    const origFetch = globalThis.fetch;
    globalThis.fetch = vi.fn(async (url) => {
      if (String(url).includes('/api/auth/users')) {
        return {
          ok: true,
          json: async () => ({
            users: [
              { id: 1, username: 'admin', role: 'admin', allowed_facilities: ['*'], must_change_password: false, created_at: '2026-01-01' },
            ],
          }),
        };
      }
      if (String(url).includes('/api/v1/interop/facilities')) {
        return {
          ok: true,
          json: async () => ({
            facilities: [
              { code: 'ADMT', name: 'Adama Teaching Hospital', region: 'Oromia' },
              { code: 'MKP', name: 'Meki Primary Hospital', region: 'Oromia' },
            ],
          }),
        };
      }
      return { ok: true, json: async () => ({}) };
    });

    try {
      render(
        <I18nProvider>
          <ToastProvider>
            <UserManagementPanel />
          </ToastProvider>
        </I18nProvider>
      );

      await vi.waitFor(() => {
        expect(screen.getAllByText('admin').length).toBeGreaterThanOrEqual(1);
      });

      fireEvent.click(screen.getByRole('button', { name: /New User/i }));

      const usernameInput = screen.getByLabelText(/Username/i);
      const passwordInput = screen.getByLabelText(/Initial Password/i);
      const submitBtn = screen.getByRole('button', { name: /Create Account/i });

      // Duplicate username shows inline validation & keeps submit disabled
      fireEvent.change(usernameInput, { target: { value: 'admin' } });
      expect(screen.getByText(/Username "admin" already exists/i)).toBeInTheDocument();
      expect(submitBtn).toBeDisabled();

      // Valid username + short password still invalid
      fireEvent.change(usernameInput, { target: { value: 'meki_operator' } });
      fireEvent.change(passwordInput, { target: { value: 'short' } });
      expect(screen.getByText(/Password must be at least 8 characters/i)).toBeInTheDocument();
      expect(submitBtn).toBeDisabled();

      // Strong password enables Create Account
      fireEvent.change(passwordInput, { target: { value: 'StrongPass#2026' } });
      expect(screen.getByText('Strong')).toBeInTheDocument();
      expect(submitBtn).not.toBeDisabled();

      // Uncheck All Facilities (*) to reveal searchable facility multi-select
      const allFacCheckbox = screen.getByRole('checkbox', { name: /All Facilities/i });
      fireEvent.click(allFacCheckbox);
      const facSearch = screen.getByLabelText('Search facilities');
      fireEvent.change(facSearch, { target: { value: 'Meki' } });
      expect(screen.getByText('Meki Primary Hospital')).toBeInTheDocument();
      expect(screen.queryByText('Adama Teaching Hospital')).not.toBeInTheDocument();
    } finally {
      globalThis.fetch = origFetch;
    }
  });
});

describe('ValueMappingsPage Filtered Edit & Delete Index Integrity', () => {
  it('edits and deletes the exact filtered row by original index without corrupting row 0', async () => {
    const mockRows = [
      { program: 'MID', target_header: 'Vitals :: BP', source_value: 'Normal', dhis2_value: 'NORM' },
      { program: 'MID', target_header: 'Lab :: VDRL', source_value: 'Reactive', dhis2_value: 'REACT' },
      { program: 'MID', target_header: 'Delivery :: Mode', source_value: 'SVD', dhis2_value: 'SVD_CODE' },
    ];
    let lastSavedPayload = null;
    const origFetch = globalThis.fetch;
    globalThis.fetch = vi.fn(async (url, opts = {}) => {
      if (String(url).includes('/mappings/values/files')) {
        return { ok: true, json: async () => ({ files: [] }) };
      }
      if (String(url).includes('/mappings/values') && opts.method === 'PUT') {
        lastSavedPayload = JSON.parse(opts.body);
        return {
          ok: true,
          json: async () => ({ saved_count: lastSavedPayload.mappings.length, file_path: '/data/mappings/test.csv' }),
        };
      }
      if (String(url).includes('/mappings/values')) {
        return {
          ok: true,
          json: async () => ({
            filename: 'EMR-DHIS2 Tracker Maternal Value Mappings.csv',
            fieldnames: ['program', 'target_header', 'source_value', 'dhis2_value'],
            mappings: mockRows,
            is_custom_saved: true,
            is_placeholder: false,
          }),
        };
      }
      return { ok: true, json: async () => ({}) };
    });

    try {
      render(
        <MemoryRouter>
          <ToastProvider>
            <ValueMappingsPage />
          </ToastProvider>
        </MemoryRouter>
      );

      await vi.waitFor(() => {
        expect(screen.getByDisplayValue('SVD_CODE')).toBeInTheDocument();
      });

      // Filter to row 3 ("SVD") only
      const search = screen.getByLabelText('Search across all columns');
      fireEvent.change(search, { target: { value: 'SVD' } });
      expect(screen.queryByDisplayValue('NORM')).not.toBeInTheDocument();

      // Edit row 3's dhis2_value while filtered
      const svdCodeInput = screen.getByDisplayValue('SVD_CODE');
      fireEvent.change(svdCodeInput, { target: { value: 'SVD_UPDATED' } });

      // Clear filter and verify Row 1 (NORM) is untouched while Row 3 is SVD_UPDATED!
      fireEvent.change(search, { target: { value: '' } });
      expect(screen.getByDisplayValue('NORM')).toBeInTheDocument();
      expect(screen.getByDisplayValue('REACT')).toBeInTheDocument();
      expect(screen.getByDisplayValue('SVD_UPDATED')).toBeInTheDocument();

      // Now filter to "VDRL" (row 2) and delete it
      fireEvent.change(search, { target: { value: 'VDRL' } });
      fireEvent.click(screen.getByLabelText('Delete row 2'));

      // Clear filter and verify Row 1 (NORM) and Row 3 (SVD_UPDATED) remain intact
      fireEvent.change(search, { target: { value: '' } });
      expect(screen.getByDisplayValue('NORM')).toBeInTheDocument();
      expect(screen.queryByDisplayValue('REACT')).not.toBeInTheDocument();
      expect(screen.getByDisplayValue('SVD_UPDATED')).toBeInTheDocument();
    } finally {
      globalThis.fetch = origFetch;
    }
  });
});

describe('BahmniPage Date Range Validation', () => {
  it('displays error banner and disables Export button when start date is after end date', async () => {
    const origFetch = globalThis.fetch;
    globalThis.fetch = vi.fn(async (url) => {
      if (String(url).includes('/facilities')) {
        return { ok: true, json: async () => ({ facilities: [{ name: 'Adama Teaching Hospital', code: 'ADMT' }] }) };
      }
      if (String(url).includes('/visit-types')) {
        return { ok: true, json: async () => ({ source: 'live', visit_types: [{ name: 'Delivery', uuid: 'd1' }] }) };
      }
      return { ok: true, json: async () => [] };
    });

    try {
      render(
        <MemoryRouter>
          <ToastProvider>
            <BahmniPage />
          </ToastProvider>
        </MemoryRouter>
      );

      const startInput = screen.getByLabelText('Start Date');
      const endInput = screen.getByLabelText('End Date');
      fireEvent.change(startInput, { target: { value: '2026-12-10' } });
      fireEvent.change(endInput, { target: { value: '2026-12-01' } });

      expect(screen.getByText(/End date must be the same as or later than the start date/i)).toBeInTheDocument();
      expect(screen.getByRole('button', { name: /Export Bahmni Encounters/i })).toBeDisabled();
    } finally {
      globalThis.fetch = origFetch;
    }
  });
});

describe('Interoperability Navigation & Dedicated Sync Scheduler', () => {
  it('shows Sync Scheduler in Sidebar and keeps Value Mappings removed', () => {
    render(
      <MemoryRouter initialEntries={['/interop/scheduler']}>
        <I18nProvider>
          <Sidebar
            isMobileOpen={false}
            setIsMobileOpen={vi.fn()}
            isCollapsed={false}
            setIsCollapsed={vi.fn()}
            sidebarWidth={280}
            onSidebarWidthChange={vi.fn()}
          />
        </I18nProvider>
      </MemoryRouter>
    );

    expect(screen.getByText('Sync Scheduler')).toBeInTheDocument();
    expect(screen.queryByText('Value Mappings')).not.toBeInTheDocument();
  });

  it('renders SchedulerPage, lists schedules, and submits a new cron schedule', async () => {
    const origFetch = globalThis.fetch;
    const schedulesStore = [
      {
        id: 'sched_1',
        name: 'Boru Nightly Sync',
        system: 'bahmni',
        facility_name: 'Boru Meda General Hospital',
        visit_type_name: 'Delivery',
        cron_expr: '0 2 * * *',
        lookback_days: 1,
        dhis2_target: 'online',
        incremental: true,
        enabled: true,
      },
    ];

    globalThis.fetch = vi.fn(async (url, opts = {}) => {
      const u = String(url);
      if (u.includes('/facilities')) {
        return {
          ok: true,
          json: async () => ({
            facilities: [
              { name: 'Boru Meda General Hospital', code: 'BMH' },
              { name: 'Adama Teaching Hospital', code: 'ADMT' },
            ],
          }),
        };
      }
      if (u.includes('/visit-types')) {
        return { ok: true, json: async () => ({ source: 'live', visit_types: [{ name: 'Delivery', uuid: 'd1' }] }) };
      }
      if (u.endsWith('/api/v1/interop/schedules') && opts.method === 'POST') {
        const body = JSON.parse(opts.body);
        const created = { id: 'sched_2', ...body };
        schedulesStore.unshift(created);
        return { ok: true, json: async () => ({ status: 'created', schedule: created }) };
      }
      if (u.endsWith('/api/v1/interop/schedules')) {
        return { ok: true, json: async () => ({ schedules: [...schedulesStore] }) };
      }
      return { ok: true, json: async () => [] };
    });

    try {
      render(
        <MemoryRouter initialEntries={['/interop/scheduler?system=bahmni']}>
          <ToastProvider>
            <SchedulerPage />
          </ToastProvider>
        </MemoryRouter>
      );

      expect(await screen.findByText('Boru Nightly Sync')).toBeInTheDocument();

      const nameInput = screen.getByLabelText('Schedule Name');
      fireEvent.change(nameInput, { target: { value: 'Every 6h Bahmni Sync' } });
      fireEvent.click(screen.getByRole('button', { name: /Add Schedule/i }));

      expect(await screen.findByText('Every 6h Bahmni Sync')).toBeInTheDocument();
    } finally {
      globalThis.fetch = origFetch;
    }
  });

  it('submits Data Elements & Options mode (label/code) in Analytical Data Export', async () => {
    const origFetch = globalThis.fetch;
    const submittedPayloads = [];
    globalThis.fetch = vi.fn(async (url, opts = {}) => {
      const u = String(url);
      if (u.includes('/analysis-export/run') && opts.method === 'POST') {
        submittedPayloads.push(JSON.parse(opts.body));
        return { ok: true, json: async () => ({ status: 'submitted', job_id: 'job_an_1' }) };
      }
      if (u.includes('/dhis2/programs')) {
        return { ok: true, json: async () => ({ ok: true, programs: [{ id: 'aLoraiFNkng', name: 'Maternal Inpatient Data' }] }) };
      }
      if (u.includes('/dhis2/org-units')) {
        return { ok: true, json: async () => ({ ok: true, org_units: [] }) };
      }
      return { ok: true, json: async () => ({}) };
    });

    const jobCtxValue = {
      activeJobs: [],
      subscribeToJob: vi.fn(),
      unsubscribeFromJob: vi.fn(),
      cancelJob: vi.fn(),
    };

    try {
      render(
        <MemoryRouter initialEntries={['/data-management/analysis-export']}>
          <ActiveJobsContext.Provider value={jobCtxValue}>
            <ToastProvider>
              <AnalysisExportPage />
            </ToastProvider>
          </ActiveJobsContext.Provider>
        </MemoryRouter>
      );

      fireEvent.click(screen.getByText('Offline DHIS2').closest('button'));

      const modeSelect = await screen.findByLabelText('Data Elements & Options');
      expect(modeSelect.value).toBe('label');

      const submitBtn = screen.getByRole('button', { name: /Start Analytical Export/i });
      await vi.waitFor(() => expect(submitBtn).not.toBeDisabled());
      fireEvent.click(submitBtn);
      await vi.waitFor(() => expect(submittedPayloads.length).toBe(1));
      expect(submittedPayloads[0].display_mode).toBe('label');

      fireEvent.change(modeSelect, { target: { value: 'code' } });
      expect(modeSelect.value).toBe('code');
      await vi.waitFor(() => expect(submitBtn).not.toBeDisabled());
      fireEvent.click(submitBtn);
      await vi.waitFor(() => expect(submittedPayloads.length).toBe(2));
      expect(submittedPayloads[1].display_mode).toBe('code');
    } finally {
      globalThis.fetch = origFetch;
    }
  });

  it('renders Dhis2SyncSchedulerPage, lists schedules, and creates a DHIS2 sync cron schedule', async () => {
    const origFetch = globalThis.fetch;
    const dhis2Schedules = [
      {
        id: 'dsched_1',
        name: 'Existing Nightly Push',
        direction: 'offline_to_online',
        program_ids: ['pLk3Ht2XMKl'],
        org_unit_id: 'ALL',
        org_unit_name: 'All Accessible Units',
        cron_expr: '0 2 * * *',
        date_window_mode: 'lookback',
        lookback_days: 7,
        dry_run: false,
        enabled: true,
      },
    ];

    globalThis.fetch = vi.fn(async (url, opts = {}) => {
      const u = String(url);
      if (u.endsWith('/api/data-management/dhis2-sync/schedules') && opts.method === 'POST') {
        const body = JSON.parse(opts.body);
        const created = { id: 'dsched_2', ...body };
        dhis2Schedules.unshift(created);
        return { ok: true, json: async () => ({ status: 'created', schedule: created }) };
      }
      if (u.endsWith('/api/data-management/dhis2-sync/schedules')) {
        return { ok: true, json: async () => ({ schedules: [...dhis2Schedules] }) };
      }
      if (u.includes('/api/data-management/dhis2/programs')) {
        return {
          ok: true,
          json: async () => ({
            ok: true,
            programs: [
              { id: 'pLk3Ht2XMKl', name: 'Newborn Inpatient Data' },
              { id: 'aLoraiFNkng', name: 'Maternal Inpatient Data' },
            ],
          }),
        };
      }
      if (u.includes('/api/data-management/dhis2/org-units')) {
        return { ok: true, json: async () => ({ ok: true, org_units: [] }) };
      }
      if (u.includes('/api/settings/connections')) {
        return { ok: true, json: async () => [] };
      }
      return { ok: true, json: async () => ({}) };
    });

    const jobCtxValue = {
      activeJobs: [],
      subscribeToJob: vi.fn(),
      unsubscribeFromJob: vi.fn(),
      cancelJob: vi.fn(),
    };

    try {
      render(
        <MemoryRouter initialEntries={['/data-management/dhis2-sync-scheduler']}>
          <ActiveJobsContext.Provider value={jobCtxValue}>
            <ToastProvider>
              <Dhis2SyncSchedulerPage />
            </ToastProvider>
          </ActiveJobsContext.Provider>
        </MemoryRouter>
      );

      expect(await screen.findByText('Existing Nightly Push')).toBeInTheDocument();

      const nameInput = screen.getByLabelText('Schedule Name');
      fireEvent.change(nameInput, { target: { value: 'Every 6h DHIS2 Push' } });
      fireEvent.click(screen.getByRole('button', { name: /Add DHIS2 Schedule/i }));

      expect(await screen.findByText('Every 6h DHIS2 Push')).toBeInTheDocument();
    } finally {
      globalThis.fetch = origFetch;
    }

    cleanup();
    render(
      <MemoryRouter initialEntries={['/data-management/dhis2-sync-scheduler']}>
        <I18nProvider>
          <Sidebar
            isMobileOpen={false}
            setIsMobileOpen={vi.fn()}
            isCollapsed={false}
            setIsCollapsed={vi.fn()}
            sidebarWidth={280}
            onSidebarWidthChange={vi.fn()}
          />
        </I18nProvider>
      </MemoryRouter>
    );
    expect(screen.getByText('DHIS2 Sync Scheduler')).toBeInTheDocument();
  });

  it('shows EMR to NID option only for Learning Sites + NICU across Bahmni, O3, and Scheduler and submits neonatal_target=nid', async () => {
    const origFetch = globalThis.fetch;
    const submittedPayloads = [];
    const facilitiesList = [
      { name: 'Adama Teaching Hospital', code: 'ADMT', is_learning_site: true },
      { name: 'Mekelle General Hospital', code: 'MKG', is_learning_site: true },
      { name: 'Boru Meda GH', code: 'BRM', is_learning_site: false },
    ];
    const visitTypesList = [
      { name: 'Delivery', uuid: 'vt-del' },
      { name: 'NICU', uuid: 'vt-nicu' },
    ];
    const schedulesStore = [];

    globalThis.fetch = vi.fn(async (url, opts = {}) => {
      const u = String(url);
      if (u.includes('/facilities')) {
        return { ok: true, json: async () => ({ facilities: facilitiesList }) };
      }
      if (u.includes('/visit-types')) {
        return { ok: true, json: async () => ({ source: 'live', visit_types: visitTypesList }) };
      }
      if (u.includes('/connections')) {
        return {
          ok: true,
          json: async () => ({
            connections: {
              online: { base_url: 'https://dhis2.example.org', username: 'admin' },
              offline: { base_url: 'http://localhost:8080', username: 'admin' },
            },
          }),
        };
      }
      if ((u.endsWith('/api/v1/interop/bahmni/sync') || u.endsWith('/api/v1/interop/o3/sync')) && opts.method === 'POST') {
        submittedPayloads.push({ endpoint: u, body: JSON.parse(opts.body) });
        return { ok: true, json: async () => ({ job_id: 'job_test_nid', status: 'submitted' }) };
      }
      if (u.endsWith('/api/v1/interop/schedules') && opts.method === 'POST') {
        const body = JSON.parse(opts.body);
        submittedPayloads.push({ endpoint: u, body });
        const created = { id: 'sched_nid_1', ...body };
        schedulesStore.unshift(created);
        return { ok: true, json: async () => ({ status: 'created', schedule: created }) };
      }
      if (u.endsWith('/api/v1/interop/schedules')) {
        return { ok: true, json: async () => ({ schedules: [...schedulesStore] }) };
      }
      return { ok: true, json: async () => ({}) };
    });

    const jobCtxValue = {
      activeJobs: [],
      subscribeToJob: vi.fn(),
      unsubscribeFromJob: vi.fn(),
      cancelJob: vi.fn(),
    };

    try {
      // 1. BahmniPage Full Sync Pipeline
      render(
        <MemoryRouter>
          <ActiveJobsContext.Provider value={jobCtxValue}>
            <ToastProvider>
              <BahmniPage />
            </ToastProvider>
          </ActiveJobsContext.Provider>
        </MemoryRouter>
      );

      fireEvent.click(screen.getByRole('button', { name: /4\. Full Sync Pipeline/i }));
      await screen.findByLabelText(/DHIS2 Destination Instance/i);

      // Helper to replace visit type selection inside MultiVisitTypeSelect combobox
      const selectVisitTypesInMulti = (targets) => {
        const trigger = screen.getByRole('combobox', { name: /Visit Type/i });
        fireEvent.click(trigger);
        const clearBtn = screen.queryByRole('button', { name: /^Clear$/i });
        if (clearBtn) fireEvent.click(clearBtn);
        targets.forEach((vt) => {
          fireEvent.click(screen.getByRole('option', { name: new RegExp(`^${vt}`, 'i') }));
        });
        fireEvent.keyDown(document, { key: 'Escape' });
      };

      // Default facility ADMT + Delivery -> selector hidden
      expect(screen.queryByText(/Neonatal Sync Destination/i)).not.toBeInTheDocument();

      // Switch Visit Type to NICU -> selector appears for Learning Site ADMT
      selectVisitTypesInMulti(['NICU']);
      expect(await screen.findByText(/Neonatal Sync Destination/i)).toBeInTheDocument();

      // Switch to non-learning site Boru Meda GH while Visit Type stays NICU -> selector disappears
      const facTrigger = screen.getByRole('combobox', { name: /Target Facility/i });
      fireEvent.click(facTrigger);
      const searchBox = screen.getByPlaceholderText(/Search facility/i);
      fireEvent.change(searchBox, { target: { value: 'BRM' } });
      fireEvent.keyDown(searchBox, { key: 'Enter' });
      expect(screen.queryByText(/Neonatal Sync Destination/i)).not.toBeInTheDocument();

      // Switch back to Adama Teaching Hospital -> selector reappears, pick To NID, trigger Dry-Run
      fireEvent.click(screen.getByRole('combobox', { name: /Target Facility/i }));
      const searchBox2 = screen.getByPlaceholderText(/Search facility/i);
      fireEvent.change(searchBox2, { target: { value: 'ADMT' } });
      fireEvent.keyDown(searchBox2, { key: 'Enter' });
      expect(await screen.findByText(/Neonatal Sync Destination/i)).toBeInTheDocument();

      fireEvent.click(screen.getByText(/EMR to NID \(To NID\)/i));
      fireEvent.click(screen.getByText(/Online DHIS2 \(Central\)/i));
      fireEvent.click(screen.getByRole('button', { name: /Validate \(Dry-Run\)/i }));

      await vi.waitFor(() => expect(submittedPayloads.length).toBe(1));
      expect(submittedPayloads[0].body.neonatal_target).toBe('nid');
      expect(submittedPayloads[0].body.visit_type_names).toEqual(['NICU']);

      // Switch back to Delivery -> resets to 'ncf'
      selectVisitTypesInMulti(['Delivery']);
      expect(screen.queryByText(/Neonatal Sync Destination/i)).not.toBeInTheDocument();
      fireEvent.click(screen.getByRole('button', { name: /Validate \(Dry-Run\)/i }));
      await vi.waitFor(() => expect(submittedPayloads.length).toBe(2));
      expect(submittedPayloads[1].body.neonatal_target).toBe('ncf');
      expect(submittedPayloads[1].body.visit_type_names).toEqual(['Delivery']);

      // 2. Openmrs3Page Full Sync Pipeline
      cleanup();
      render(
        <MemoryRouter>
          <ActiveJobsContext.Provider value={jobCtxValue}>
            <ToastProvider>
              <Openmrs3Page />
            </ToastProvider>
          </ActiveJobsContext.Provider>
        </MemoryRouter>
      );

      fireEvent.click(screen.getByRole('button', { name: /4\. Full Sync Pipeline/i }));
      await screen.findByLabelText(/DHIS2 Destination Instance/i);
      expect(screen.queryByText(/Neonatal Sync Destination/i)).not.toBeInTheDocument();

      fireEvent.change(screen.getByLabelText('Visit Type'), { target: { value: 'NICU' } });
      expect(await screen.findByText(/Neonatal Sync Destination/i)).toBeInTheDocument();

      fireEvent.click(screen.getByText(/EMR to NID \(To NID\)/i));
      fireEvent.click(screen.getByText(/Online DHIS2 \(Central\)/i));
      fireEvent.click(screen.getByRole('button', { name: /Validate \(Dry-Run\)/i }));
      await vi.waitFor(() => expect(submittedPayloads.length).toBe(3));
      expect(submittedPayloads[2].body.neonatal_target).toBe('nid');

      // 3. SchedulerPage (defaults to Bahmni multi-select Visit Type picker)
      cleanup();
      render(
        <MemoryRouter>
          <ActiveJobsContext.Provider value={jobCtxValue}>
            <ToastProvider>
              <SchedulerPage />
            </ToastProvider>
          </ActiveJobsContext.Provider>
        </MemoryRouter>
      );

      await screen.findByRole('combobox', { name: /Visit Type/i });
      expect(screen.queryByText(/Neonatal Sync Destination/i)).not.toBeInTheDocument();
      selectVisitTypesInMulti(['NICU']);
      expect(await screen.findByText(/Neonatal Sync Destination/i)).toBeInTheDocument();
      fireEvent.click(screen.getByText(/EMR to NID \(To NID\)/i));
      fireEvent.click(screen.getByRole('button', { name: /Add Schedule/i }));

      await vi.waitFor(() => expect(submittedPayloads.length).toBe(4));
      expect(submittedPayloads[3].body.neonatal_target).toBe('nid');
      expect(submittedPayloads[3].body.visit_type_names).toEqual(['NICU']);
      expect(await screen.findByText(/EMR → NID/)).toBeInTheDocument();
    } finally {
      globalThis.fetch = origFetch;
    }
  });

  it('displays visible AdvancedOptionsPanel summary chips, Modified/Reset state, RunSummaryBar, and concise OptionCards in Interop & Concept tools', async () => {
    const origFetch = globalThis.fetch;
    globalThis.fetch = vi.fn(async (url) => {
      const u = String(url);
      if (u.includes('/facilities')) {
        return { ok: true, json: async () => ({ facilities: [{ name: 'Adama Teaching Hospital', code: 'ADMT', is_learning_site: true }] }) };
      }
      if (u.includes('/visit-types')) {
        return { ok: true, json: async () => ({ source: 'live', visit_types: [{ name: 'Delivery', uuid: 'vt-1' }] }) };
      }
      if (u.includes('/connections')) {
        return { ok: true, json: async () => ({ connections: { online: { base_url: 'https://dhis2.org', username: 'admin' } } }) };
      }
      return { ok: true, json: async () => [] };
    });

    try {
      // 1. BahmniPage Sync Engine summary chips + Modified + Reset + nested External SHR OptionCard
      render(
        <MemoryRouter>
          <ToastProvider>
            <BahmniPage />
          </ToastProvider>
        </MemoryRouter>
      );

      fireEvent.click(screen.getByRole('button', { name: /4\. Full Sync Pipeline/i }));
      await screen.findByText(/Sync Engine & Batch Tuning/i);
      expect(screen.getByText('Standard Defaults')).toBeInTheDocument();
      expect(screen.getByText('Run Summary:')).toBeInTheDocument();
      expect(screen.getByLabelText(/Push to External FHIR SHR/i)).toBeInTheDocument();

      fireEvent.click(screen.getByRole('button', { name: /Customize/i }));
      const batchInput = await screen.findByLabelText(/Batch Size \(1–200\)/i);
      fireEvent.change(batchInput, { target: { value: '25' } });
      expect(screen.getByText('Modified')).toBeInTheDocument();

      fireEvent.click(screen.getByRole('button', { name: /Reset/i }));
      expect(screen.getByText('Standard Defaults')).toBeInTheDocument();
      expect(batchInput.value).toBe('50');

      // 2. Legacy21ToolsPage CM-13 OptionCards, throttling chips, preset & Reset
      cleanup();
      render(
        <MemoryRouter>
          <ToastProvider>
            <Legacy21ToolsPage />
          </ToastProvider>
        </MemoryRouter>
      );

      fireEvent.click(screen.getByText(/Bulk Concept Importer/i));
      expect(await screen.findByLabelText(/Add to Observation Templates/i)).toBeInTheDocument();
      expect(screen.getByLabelText(/Deploy Configs via SSH/i)).toBeInTheDocument();
      expect(screen.getByText(/Validation & API Throttling/i)).toBeInTheDocument();
      expect(screen.getByText('Run Summary:')).toBeInTheDocument();

      fireEvent.click(screen.getByRole('button', { name: /Gentle Server \(500ms\)/i }));
      expect(screen.getAllByText('Modified').length).toBeGreaterThanOrEqual(1);
      fireEvent.click(screen.getByRole('button', { name: /Reset/i }));
      expect(screen.queryByRole('button', { name: /Reset/i })).not.toBeInTheDocument();

      // 3. Openmrs3xToolsPage CM-06 exposes Output Directory directly + Schema Overrides panel
      cleanup();
      render(
        <MemoryRouter>
          <ToastProvider>
            <Openmrs3xToolsPage />
          </ToastProvider>
        </MemoryRouter>
      );

      fireEvent.click(screen.getByText(/DHIS2 to OpenMRS 3 Form Schema Generator/i));
      expect(await screen.findByText(/Schema Overrides/i)).toBeInTheDocument();
      expect(screen.getAllByText(/Output Directory/i).length).toBeGreaterThanOrEqual(1);
      expect(screen.getByText('Run Summary:')).toBeInTheDocument();
    } finally {
      globalThis.fetch = origFetch;
    }
  });

  it('hides cron expression input in scheduler forms, lets users pick frequency/hour/minute/days like Zoom, and displays Cron Expression column after saving', async () => {
    const origFetch = globalThis.fetch;
    const interopSchedules = [];
    const dhis2Schedules = [];

    globalThis.fetch = vi.fn(async (url, opts = {}) => {
      const u = String(url);
      if (u.includes('/facilities')) {
        return { ok: true, json: async () => ({ facilities: [{ name: 'Adama Teaching Hospital', code: 'ADMT', is_learning_site: true }] }) };
      }
      if (u.includes('/visit-types')) {
        return { ok: true, json: async () => ({ source: 'live', visit_types: [{ name: 'Delivery', uuid: 'd1' }] }) };
      }
      if (u.endsWith('/api/v1/interop/schedules') && opts.method === 'POST') {
        const created = { id: 'sched_zoom_1', ...JSON.parse(opts.body) };
        interopSchedules.unshift(created);
        return { ok: true, json: async () => ({ status: 'created', schedule: created }) };
      }
      if (u.endsWith('/api/v1/interop/schedules')) {
        return { ok: true, json: async () => ({ schedules: [...interopSchedules] }) };
      }
      if (u.endsWith('/api/data-management/dhis2-sync/schedules') && opts.method === 'POST') {
        const created = { id: 'dsched_zoom_1', ...JSON.parse(opts.body) };
        dhis2Schedules.unshift(created);
        return { ok: true, json: async () => ({ status: 'created', schedule: created }) };
      }
      if (u.endsWith('/api/data-management/dhis2-sync/schedules')) {
        return { ok: true, json: async () => ({ schedules: [...dhis2Schedules] }) };
      }
      if (u.includes('/api/data-management/dhis2/programs')) {
        return { ok: true, json: async () => ({ ok: true, programs: [{ id: 'pLk3Ht2XMKl', name: 'Newborn Inpatient Data' }] }) };
      }
      return { ok: true, json: async () => ({}) };
    });

    const jobCtxValue = {
      activeJobs: [],
      subscribeToJob: vi.fn(),
      unsubscribeFromJob: vi.fn(),
      cancelJob: vi.fn(),
    };

    try {
      // 1. Interop Scheduler: Weekly Mon & Fri at 14:37 -> 37 14 * * 1,5
      render(
        <MemoryRouter initialEntries={['/interop/scheduler']}>
          <ActiveJobsContext.Provider value={jobCtxValue}>
            <ToastProvider>
              <SchedulerPage />
            </ToastProvider>
          </ActiveJobsContext.Provider>
        </MemoryRouter>
      );

      expect(screen.queryByLabelText(/Cron Expression/i)).not.toBeInTheDocument();
      expect(await screen.findByText(/Local server time \(Africa\/Addis_Ababa\)/i)).toBeInTheDocument();
      fireEvent.change(await screen.findByLabelText(/Schedule Frequency/i), { target: { value: 'weekly' } });
      fireEvent.change(screen.getByLabelText(/^Hour$/i), { target: { value: '14' } });
      fireEvent.change(screen.getByLabelText(/^Minute$/i), { target: { value: '37' } });

      fireEvent.click(screen.getByRole('button', { name: 'Mon' }));
      fireEvent.click(screen.getByRole('button', { name: 'Fri' }));
      fireEvent.click(screen.getByRole('button', { name: 'Sun' }));

      expect(screen.getByText(/Runs weekly \(Mon, Fri\) at 02:37 PM/i)).toBeInTheDocument();
      fireEvent.click(screen.getByRole('button', { name: /Add Schedule/i }));

      expect(await screen.findByText('37 14 * * 1,5')).toBeInTheDocument();
      expect(screen.getByRole('columnheader', { name: /Cron Expression/i })).toBeInTheDocument();

      // 2. DHIS2 Sync Scheduler: Daily at 08:25 -> 25 8 * * *
      cleanup();
      render(
        <MemoryRouter initialEntries={['/data-management/dhis2-sync-scheduler']}>
          <ActiveJobsContext.Provider value={jobCtxValue}>
            <ToastProvider>
              <Dhis2SyncSchedulerPage />
            </ToastProvider>
          </ActiveJobsContext.Provider>
        </MemoryRouter>
      );

      expect(screen.queryByLabelText(/Cron Expression/i)).not.toBeInTheDocument();
      fireEvent.change(await screen.findByLabelText(/Schedule Frequency/i), { target: { value: 'daily' } });
      fireEvent.change(screen.getByLabelText(/^Hour$/i), { target: { value: '8' } });
      fireEvent.change(screen.getByLabelText(/^Minute$/i), { target: { value: '25' } });
      fireEvent.click(screen.getByRole('button', { name: /Add DHIS2 Schedule/i }));

      expect(await screen.findByText('25 8 * * *')).toBeInTheDocument();
      expect(screen.getByRole('columnheader', { name: /Cron Expression/i })).toBeInTheDocument();
    } finally {
      globalThis.fetch = origFetch;
    }
  });
});

describe('FieldLabel short labels and (i) description tooltips', () => {
  afterEach(() => {
    cleanup();
  });

  it('keeps accessible short labels intact and shows plain-language (i) tooltips on focus/hover', () => {
    render(
      <ToastProvider>
        <div>
          <TextInput
            id="t-url"
            label="Server URL"
            tooltip="Web address of the target server."
            value=""
            onChange={() => {}}
          />
          <Select
            id="t-fmt"
            label="Output Format"
            tooltip="Choose CSV or JSON format."
            value="csv"
            onChange={() => {}}
            options={[{ value: 'csv', label: 'CSV' }]}
          />
          <Checkbox
            id="t-split"
            label="Split by Facility"
            tooltip="Creates one sheet per facility."
            checked={false}
            onChange={() => {}}
          />
          <FileDropzone
            id="t-file"
            label="Mapping File"
            tooltip="Upload spreadsheet mapping items."
            onFileSelect={() => {}}
          />
          <DirectoryPicker
            label="Output Directory"
            tooltip="Folder where exports are saved."
            value="/data/exports"
            onChange={() => {}}
          />
          <FieldLabel label="Custom Field" tooltip="Extra plain description." />
        </div>
      </ToastProvider>
    );

    // Short labels resolve cleanly via accessible form queries
    expect(screen.getByLabelText('Server URL')).toBeInTheDocument();
    expect(screen.getByLabelText('Output Format')).toBeInTheDocument();
    expect(screen.getByLabelText('Split by Facility')).toBeInTheDocument();

    // Every field renders an info (i) button with its description accessible on hover/focus
    const infoButtons = screen.getAllByRole('button', { name: 'Field description' });
    expect(infoButtons).toHaveLength(6);

    fireEvent.focus(infoButtons[0]);
    expect(screen.getByRole('tooltip')).toHaveTextContent('Web address of the target server.');

    fireEvent.mouseEnter(infoButtons[4]);
    expect(screen.getAllByRole('tooltip').some((el) => el.textContent.includes('Folder where exports are saved.'))).toBe(true);
  });

  it('displays live Last Run outcome badges/counts and Sync Engine options in SchedulerPage', async () => {
    const origFetch = globalThis.fetch;
    const submittedSchedules = [];
    globalThis.fetch = vi.fn(async (url, opts = {}) => {
      const u = String(url);
      if (u.includes('/facilities')) {
        return {
          ok: true,
          json: async () => ({
            facilities: [{ name: 'Goro Primary Hospital', code: 'GRPH', is_learning_site: false }],
          }),
        };
      }
      if (u.includes('/visit-types')) {
        return { ok: true, json: async () => ({ source: 'live', visit_types: [{ name: 'Delivery', uuid: 'vt-del' }] }) };
      }
      if (u.endsWith('/api/v1/interop/schedules') && opts.method === 'POST') {
        const body = JSON.parse(opts.body);
        submittedSchedules.push(body);
        return { ok: true, json: async () => ({ status: 'created', schedule: { id: 'sched_eng_1', ...body } }) };
      }
      if (u.endsWith('/api/v1/interop/schedules')) {
        return {
          ok: true,
          json: async () => ({
            schedules: [
              {
                id: 'sched_existing',
                name: 'O3 Goro Delivery',
                system: 'o3',
                facility_name: 'Goro Primary Hospital',
                visit_type_name: 'Delivery',
                cron_expr: '25 6 * * *',
                lookback_days: 120,
                dhis2_target: 'offline',
                use_tracker_api: true,
                batch_size: 50,
                atomic_mode: 'OBJECT',
                incremental: true,
                enabled: true,
                last_run_at: '2026-12-11T09:21:00+03:00',
                last_job_id: '765f3256',
                last_status: 'completed_with_errors',
                last_success_count: 2,
                last_fail_count: 1,
                last_job_message: 'OpenMRS 3 Direct Sync Completed (2 processed, 1 errors).',
              },
            ],
          }),
        };
      }
      return { ok: true, json: async () => ({}) };
    });

    try {
      render(
        <MemoryRouter initialEntries={['/interop/scheduler?system=o3']}>
          <ToastProvider>
            <SchedulerPage />
          </ToastProvider>
        </MemoryRouter>
      );

      expect(await screen.findByText('With Errors')).toBeInTheDocument();
      expect(screen.getByText(/2 synced/i)).toBeInTheDocument();
      expect(screen.getByText(/1 err/i)).toBeInTheDocument();
      expect(screen.getByRole('link', { name: '#765f3256' })).toHaveAttribute('href', '/jobs');

      // Expand Sync Engine & Batch Tuning panel and verify Legacy 2.3x + custom batch_size/atomic_mode submit
      fireEvent.click(screen.getByRole('button', { name: 'Custom' }));
      fireEvent.click(screen.getByRole('checkbox', { name: /Batched Tracker API/i }));
      fireEvent.change(screen.getByLabelText(/Batch Size/i), { target: { value: '20' } });
      fireEvent.change(screen.getByLabelText(/Atomic Mode/i), { target: { value: 'ALL' } });
      fireEvent.click(screen.getByRole('button', { name: /Add Schedule/i }));

      await vi.waitFor(() => expect(submittedSchedules).toHaveLength(1));
      expect(submittedSchedules[0].use_tracker_api).toBe(false);
      expect(submittedSchedules[0].batch_size).toBe(20);
      expect(submittedSchedules[0].atomic_mode).toBe('ALL');
    } finally {
      globalThis.fetch = origFetch;
      cleanup();
    }
  });

  it('previews Delivery/NICU Registers and RMH/NCH Reports before explicit local export', async () => {
    const origFetch = globalThis.fetch;
    const origCreateObjectUrl = URL.createObjectURL;
    const origRevokeObjectUrl = URL.revokeObjectURL;
    URL.createObjectURL = vi.fn(() => 'blob:preview-test');
    URL.revokeObjectURL = vi.fn();

    let downloadTriggered = 0;
    const previewCalls = [];

    globalThis.fetch = vi.fn(async (url) => {
      const u = String(url);
      if (u.includes('/api/hmis/preview/')) {
        previewCalls.push(u);
        if (u.includes('rmh_report.xlsx')) {
          return {
            ok: true,
            json: async () => ({
              kind: 'aggregate_report',
              filename: 'rmh_report.xlsx',
              report: '01.2 RMH Monthly Report',
              facility: 'Adama Hospital',
              period: '201807',
              sheets: ['RMH 01.2'],
              selected_sheet: '__report__',
              rows: [
                { sno: '', activity: 'Deliveries', value: null, status: 'HEADER' },
                { sno: 'L&D_SBA.1.', activity: 'Total deliveries attended by SBA', value: 42, status: 'COMPUTED' },
              ],
            }),
          };
        }
        return {
          ok: true,
          json: async () => ({
            kind: 'register_sheet',
            filename: 'delivery_register.xlsx',
            title: 'DELIVERY REGISTER',
            subtitle: 'Adama Hospital',
            sheets: ['Delivery Register', 'Tally Summary'],
            selected_sheet: 'Delivery Register',
            columns: [
              { index: 0, label: 'S.N', number: '(1)', group: 'Identification' },
              { index: 1, label: 'MRN', number: '(2)', group: 'Identification' },
            ],
            rows: [['1', '000101']],
            tally_row: ['TALLY:', 'Deliveries: 1'],
            total_rows: 1,
            page: 1,
            page_size: 50,
            total_pages: 1,
          }),
        };
      }
      if (u.includes('/api/hmis/download/')) {
        downloadTriggered += 1;
        return { ok: true, blob: async () => new Blob(['xlsx-bytes']) };
      }
      return { ok: true, json: async () => ({}) };
    });

    try {
      // 1. Register preview loads BEFORE any download occurs
      render(
        <MemoryRouter>
          <ToastProvider>
            <HmisPreviewExportCard
              jobState={{ status: 'completed', artifacts: { filename: 'delivery_register.xlsx' } }}
              mode="register"
              title="Delivery Register Preview & Export"
            />
          </ToastProvider>
        </MemoryRouter>
      );

      expect(await screen.findByText('000101')).toBeInTheDocument();
      expect(screen.getByText('Deliveries: 1')).toBeInTheDocument();
      expect(downloadTriggered).toBe(0);

      fireEvent.click(screen.getByRole('button', { name: /Download \/ Save Excel/i }));
      const saveDialog = await screen.findByRole('dialog', { name: /Save Workbook to Local Computer/i });
      fireEvent.click(within(saveDialog).getByRole('button', { name: /Download Excel|Choose Folder & Save/i }));
      await vi.waitFor(() => expect(downloadTriggered).toBe(1));
      await new Promise((r) => setTimeout(r, 120));

      cleanup();
      render(
        <MemoryRouter>
          <ToastProvider>
            <HmisPreviewExportCard
              jobState={{ status: 'completed', artifacts: { filename: 'rmh_report.xlsx' } }}
              mode="report"
              title="MoH 01.2 RMH Report Preview & Export"
            />
          </ToastProvider>
        </MemoryRouter>
      );

      expect(await screen.findByText('Total deliveries attended by SBA')).toBeInTheDocument();
      expect(screen.getByText('42')).toBeInTheDocument();
      expect(downloadTriggered).toBe(1);
    } finally {
      globalThis.fetch = origFetch;
      URL.createObjectURL = origCreateObjectUrl;
      URL.revokeObjectURL = origRevokeObjectUrl;
      cleanup();
    }
  });

  it('auto-opens styled Excel workbook in browser viewer with exact colors, merges, and Open in Browser Tab action', async () => {
    const origFetch = globalThis.fetch;
    const origOpen = window.open;
    const origCreateObjectUrl = URL.createObjectURL;
    const origRevokeObjectUrl = URL.revokeObjectURL;
    let openedTabUrl = '';

    URL.createObjectURL = vi.fn(() => 'blob:hmis-html-tab');
    URL.revokeObjectURL = vi.fn();
    window.open = vi.fn((url) => {
      openedTabUrl = String(url);
      return { closed: false };
    });

    globalThis.fetch = vi.fn(async (url) => {
      const u = String(url);
      if (u.includes('/api/hmis/preview/styled_reg.xlsx')) {
        return {
          ok: true,
          json: async () => ({
            kind: 'register_sheet',
            filename: 'styled_reg.xlsx',
            title: 'MATERNITY DELIVERY REGISTER',
            subtitle: 'Adama Hospital · 2018-07',
            sheets: ['Delivery Register', 'Tally Summary'],
            selected_sheet: 'Delivery Register',
            columns: [
              { index: 0, label: 'S.N', number: '(1)' },
              { index: 1, label: 'MRN', number: '(2)' },
            ],
            rows: [['1', 'MRN-889']],
            tally_row: ['TALLY:', '1'],
            total_rows: 1,
            page: 1,
            page_size: 50,
            total_pages: 1,
            styled_sheet: {
              sheet_name: 'Delivery Register',
              max_col: 2,
              freeze_rows: 2,
              col_widths: [80, 140],
              styles: [
                { bg: '#1F4E79', fg: '#FFFFFF', bold: true, align: 'center', size: 12 },
                { bg: '#2E75B6', fg: '#FFFFFF', bold: true, align: 'center', wrap: true },
                { bg: '#FFFFFF', fg: '#111827', align: 'left' },
                { bg: '#FFD700', fg: '#000000', bold: true, align: 'center' },
              ],
              header_rows: [
                {
                  row: 1,
                  cells: [{ col: 1, colSpan: 2, value: 'MATERNITY DELIVERY REGISTER', styleIndex: 0 }],
                },
                {
                  row: 2,
                  cells: [
                    { col: 1, value: 'S.N', styleIndex: 1 },
                    { col: 2, value: 'MRN', styleIndex: 1 },
                  ],
                },
              ],
              rows: [
                {
                  row: 8,
                  cells: [
                    { col: 1, value: 1, styleIndex: 2 },
                    { col: 2, value: 'MRN-889', styleIndex: 2 },
                  ],
                },
              ],
              tally_row: {
                row: 9,
                cells: [
                  { col: 1, value: 'TALLY:', styleIndex: 3 },
                  { col: 2, value: 1, styleIndex: 3 },
                ],
              },
            },
          }),
        };
      }
      if (u.includes('/api/hmis/view/styled_reg.xlsx')) {
        return {
          ok: true,
          text: async () => '<!DOCTYPE html><html><body><div>Delivery Register</div></body></html>',
        };
      }
      return { ok: true, json: async () => ({}) };
    });

    try {
      render(
        <MemoryRouter>
          <ToastProvider>
            <HmisPreviewExportCard
              jobState={{ status: 'completed', artifacts: { filename: 'styled_reg.xlsx' } }}
              mode="register"
              title="Delivery Register Preview & Export"
            />
          </ToastProvider>
        </MemoryRouter>
      );

      // Automatically opens full-screen dialog with styled Excel grid
      const dialog = await screen.findByRole('dialog');
      expect(dialog).toBeInTheDocument();

      const grid = await screen.findByTestId('styled-excel-grid');
      const titleCell = within(grid).getByText('MATERNITY DELIVERY REGISTER').closest('td');
      expect(titleCell).toHaveAttribute('colspan', '2');
      expect(titleCell).toHaveStyle({ backgroundColor: 'rgb(31, 78, 121)', color: 'rgb(255, 255, 255)' });

      const tallyCell = within(grid).getByText('TALLY:').closest('td');
      expect(tallyCell).toHaveStyle({ backgroundColor: 'rgb(255, 215, 0)' });
      expect(grid).toHaveTextContent('MRN-889');

      // Open in dedicated browser tab button creates styled HTML blob and opens it
      const openTabButtons = screen.getAllByRole('button', { name: /Open in Browser Tab/i });
      fireEvent.click(openTabButtons[openTabButtons.length - 1]);
      await vi.waitFor(() => expect(openedTabUrl).toBe('blob:hmis-html-tab'));

      // Close modal drops cleanly back to inline full viewer + Full Screen button
      fireEvent.click(screen.getByRole('button', { name: /Close spreadsheet viewer/i }));
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
      expect(screen.getByRole('button', { name: /Full Screen Viewer/i })).toBeInTheDocument();
    } finally {
      globalThis.fetch = origFetch;
      window.open = origOpen;
      URL.createObjectURL = origCreateObjectUrl;
      URL.revokeObjectURL = origRevokeObjectUrl;
      cleanup();
    }
  });

  it('supports NCF to NID and DHIS2 to REDCap in Data Management Scheduler and fixes RedcapImportPage payload', async () => {
    const origFetch = globalThis.fetch;
    const submittedSchedules = [];
    const submittedRedcap = [];

    globalThis.fetch = vi.fn(async (url, opts = {}) => {
      const u = String(url);
      if (u.includes('/api/data-management/dhis2-sync/schedules') && (!opts.method || opts.method === 'GET')) {
        return {
          ok: true,
          json: async () => ({
            schedules: [
              {
                id: 'dsched_rc_1',
                name: 'REDCap Weekly',
                task_type: 'dhis2_to_redcap',
                source_system: 'dhis2_online',
                direction: 'offline_to_online',
                program_ids: ['pLk3Ht2XMKl'],
                org_unit_id: 'ALL',
                org_unit_name: 'All Accessible Units',
                cron_expr: '0 4 * * 1',
                date_window_mode: 'lookback',
                lookback_days: 30,
                enabled: true,
                last_run_at: '2026-12-12T06:00:00+03:00',
                last_job_id: 'rc_job_99',
                last_status: 'completed_with_errors',
                last_success_count: 5,
                last_fail_count: 1,
              },
            ],
          }),
        };
      }
      if (u.includes('/api/data-management/dhis2-sync/schedules') && opts.method === 'POST') {
        const body = JSON.parse(opts.body);
        submittedSchedules.push(body);
        return { ok: true, json: async () => ({ schedule: { id: 'dsched_new', ...body } }) };
      }
      if (u.includes('/api/data-management/dhis2/programs')) {
        return { ok: true, json: async () => ({ ok: true, programs: [{ id: 'pLk3Ht2XMKl', name: 'Newborn Inpatient Data' }] }) };
      }
      if (u.includes('/api/data-management/dhis2/org-units')) {
        return { ok: true, json: async () => ({ ok: true, org_units: [{ id: 'ou_1', name: 'Adama Hospital' }] }) };
      }
      if (u.includes('/api/data-management/redcap-import/dry-run') && opts.method === 'POST') {
        submittedRedcap.push(JSON.parse(opts.body));
        return { ok: true, json: async () => ({ status: 'submitted', job_id: 'rc_dry_1' }) };
      }
      return { ok: true, json: async () => ({}) };
    });

    const jobCtxValue = {
      activeJobs: [],
      subscribeToJob: vi.fn(),
      unsubscribeFromJob: vi.fn(),
      cancelJob: vi.fn(),
    };

    try {
      render(
        <MemoryRouter initialEntries={['/data-management/dhis2-sync-scheduler?task_type=ncf_to_nid']}>
          <ActiveJobsContext.Provider value={jobCtxValue}>
            <ToastProvider>
              <Dhis2SyncSchedulerPage />
            </ToastProvider>
          </ActiveJobsContext.Provider>
        </MemoryRouter>
      );

      expect(await screen.findByText('REDCap Weekly')).toBeInTheDocument();
      expect(screen.getByText('With Errors')).toBeInTheDocument();
      expect(screen.getByText(/5 synced/i)).toBeInTheDocument();
      expect(screen.getByRole('link', { name: '#rc_job_99' })).toHaveAttribute('href', '/jobs');

      fireEvent.click(screen.getByRole('button', { name: /Add DHIS2 Schedule/i }));
      await vi.waitFor(() => expect(submittedSchedules).toHaveLength(1));
      expect(submittedSchedules[0].task_type).toBe('ncf_to_nid');

      await vi.waitFor(() =>
        expect(screen.getByRole('button', { name: /Add DHIS2 Schedule/i })).not.toBeDisabled()
      );
      fireEvent.click(screen.getByRole('button', { name: /DHIS2 Tracker → REDCap/i }));
      fireEvent.click(screen.getByRole('button', { name: /Add DHIS2 Schedule/i }));
      await vi.waitFor(() => expect(submittedSchedules).toHaveLength(2));
      expect(submittedSchedules[1].task_type).toBe('dhis2_to_redcap');

      cleanup();
      render(
        <MemoryRouter initialEntries={['/data-management/redcap-import']}>
          <ActiveJobsContext.Provider value={jobCtxValue}>
            <ToastProvider>
              <RedcapImportPage />
            </ToastProvider>
          </ActiveJobsContext.Provider>
        </MemoryRouter>
      );

      expect(await screen.findByRole('link', { name: /Schedule Sync/i })).toHaveAttribute(
        'href',
        '/data-management/dhis2-sync-scheduler?task_type=dhis2_to_redcap'
      );
      fireEvent.click(screen.getByRole('button', { name: /Validate & Preview \(Dry-Run\)/i }));
      await vi.waitFor(() => expect(submittedRedcap).toHaveLength(1));
      expect(submittedRedcap[0].org_unit).toBe('ALL');
      expect(submittedRedcap[0].org_unit_id).toBeUndefined();
    } finally {
      globalThis.fetch = origFetch;
      cleanup();
    }
  });
});

describe('Modern UI/UX Enhancements (Login, Shell, Hubs, Dashboard)', () => {
  afterEach(() => {
    cleanup();
    vi.clearAllMocks();
  });

  it('modernizes Login with password peek toggle, autocomplete, theme switch, and translated rotation rules', async () => {
    STABLE_AUTH_CONTEXT.login.mockResolvedValueOnce({ must_change_password: true });
    render(
      <ThemeProvider>
        <I18nProvider>
          <MemoryRouter>
            <Login />
          </MemoryRouter>
        </I18nProvider>
      </ThemeProvider>
    );

    const userField = screen.getByLabelText('Username');
    const passField = screen.getByLabelText('Password');
    expect(userField).toHaveAttribute('autocomplete', 'username');
    expect(passField).toHaveAttribute('autocomplete', 'current-password');
    expect(passField).toHaveAttribute('type', 'password');

    // Toggle password visibility via built-in TextInput peek
    fireEvent.click(screen.getByRole('button', { name: 'Show password' }));
    expect(passField).toHaveAttribute('type', 'text');
    fireEvent.click(screen.getByRole('button', { name: 'Hide password' }));
    expect(passField).toHaveAttribute('type', 'password');

    // Switch to forced password rotation -> shows live password rule checklist
    fireEvent.change(userField, { target: { value: 'admin' } });
    fireEvent.change(passField, { target: { value: 'temp1234' } });
    fireEvent.click(screen.getByRole('button', { name: /Sign In/i }));

    expect(await screen.findByText(/Password Change Required/i)).toBeInTheDocument();
    expect(screen.getByText(/At least 8 characters/i)).toBeInTheDocument();
    expect(screen.getByText(/Passwords match/i)).toBeInTheDocument();
  });

  it('de-clutters Topbar with Escape dismissal and persistent multi-group Sidebar with Data Management sections', () => {
    const jobCtxValue = {
      jobs: [{ id: 'j_1', action: 'O3 Sync', module: 'interop', status: 'running', progress: 42 }],
      runningJobs: [{ id: 'j_1', action: 'O3 Sync', module: 'interop', status: 'running', progress: 42 }],
      recentResumableJobs: [],
      isTrayOpen: false,
      toggleTray: vi.fn(),
    };

    render(
      <ThemeProvider>
        <I18nProvider>
          <ActiveJobsContext.Provider value={jobCtxValue}>
            <MemoryRouter initialEntries={['/data-management/cleaning']}>
              <Topbar onMenuClick={vi.fn()} isCollapsed={false} onToggleCollapse={vi.fn()} />
              <Sidebar
                isMobileOpen={false}
                setIsMobileOpen={vi.fn()}
                isCollapsed={false}
                setIsCollapsed={vi.fn()}
                sidebarWidth={280}
                onSidebarWidthChange={vi.fn()}
              />
            </MemoryRouter>
          </ActiveJobsContext.Provider>
        </I18nProvider>
      </ThemeProvider>
    );

    // Topbar activity bell opens popover and dismisses cleanly with Escape
    const bellBtn = screen.getByRole('button', { name: /Activity Notifications/i });
    expect(bellBtn).toHaveAttribute('aria-expanded', 'false');
    fireEvent.click(bellBtn);
    expect(bellBtn).toHaveAttribute('aria-expanded', 'true');
    expect(screen.getByText('Recent Activity')).toBeInTheDocument();
    fireEvent.keyDown(window, { key: 'Escape' });
    expect(bellBtn).toHaveAttribute('aria-expanded', 'false');

    // Data Management submenu renders sectioned organization cleanly
    expect(screen.getByText('Prepare')).toBeInTheDocument();
    expect(screen.getByText('Export & Import')).toBeInTheDocument();
    expect(screen.getByText('Sync & Link')).toBeInTheDocument();

    // User can expand another section simultaneously without auto-closing Data Management
    fireEvent.click(screen.getByRole('button', { name: /Toggle HMIS Reporting submenu/i }));
    expect(screen.getByText('HMIS RMH Report (01.2)')).toBeInTheDocument();
    expect(screen.getByText('Data Transformation')).toBeInTheDocument();
  });

  it('adds Hub module descriptions, authHeader in ConceptsIndex, and Quick Actions + collapsible ledger on Dashboard', async () => {
    const origFetch = globalThis.fetch;
    const seenAuthHeaders = [];
    globalThis.fetch = vi.fn(async (url, opts = {}) => {
      const u = String(url);
      if (u.includes('/api/jobs')) {
        seenAuthHeaders.push(opts?.headers?.Authorization || null);
        return { ok: true, json: async () => [] };
      }
      if (u.includes('/api/dashboard/stats')) {
        return {
          ok: true,
          json: async () => ({
            job_stats: { total: 4, completed: 4 },
            analytics: {
              totals: { newborns_synced: 10, mothers_synced: 6, successful_records: 16, rejected_records: 0, success_rate_pct: 100 },
              by_source: [],
              daily: [{ date: '2026-12-12', newborns_synced: 10, mothers_synced: 6, successful: 16, rejected: 0, by_source: {} }],
              pathways: [],
              methods: [],
            },
          }),
        };
      }
      return { ok: true, json: async () => ({}) };
    });

    try {
      render(
        <I18nProvider>
          <MemoryRouter>
            <ConceptsIndex />
          </MemoryRouter>
        </I18nProvider>
      );
      await vi.waitFor(() => expect(seenAuthHeaders.length).toBeGreaterThanOrEqual(1));
      expect(seenAuthHeaders[0]).toBe('Bearer test-token');
      expect(screen.getByText(/Bulk concept importer, Bahmni Forms 1\.0\/2\.0/i)).toBeInTheDocument();

      cleanup();
      render(
        <I18nProvider>
          <MemoryRouter>
            <DataManagementIndex />
          </MemoryRouter>
        </I18nProvider>
      );
      // Search matches description text too
      fireEvent.change(screen.getByPlaceholderText(/Search data management tools/i), {
        target: { value: 'One-Row-Per-TEI' },
      });
      expect(screen.getByText('Data Transformation')).toBeInTheDocument();
      expect(screen.queryByText('NCF to NID Sync')).not.toBeInTheDocument();

      cleanup();
      render(
        <I18nProvider>
          <MemoryRouter>
            <Dashboard />
          </MemoryRouter>
        </I18nProvider>
      );
      expect(await screen.findByText(/Quick Actions/i)).toBeInTheDocument();
      // Daily ledger starts collapsed to reduce scroll, and expands on click
      const ledgerBtn = screen.getByRole('button', { name: /Daily Sync Breakdown Ledger/i });
      expect(ledgerBtn).toHaveAttribute('aria-expanded', 'false');
      fireEvent.click(ledgerBtn);
      expect(ledgerBtn).toHaveAttribute('aria-expanded', 'true');
      expect(localStorage.getItem('imnid_show_daily_ledger')).toBe('true');
    } finally {
      globalThis.fetch = origFetch;
      cleanup();
    }
  });

  it('supports SPA unsaved-changes confirmation modal, Command Palette quick actions & recent jobs, JobPanel stages, and top-right actionable Toasts', async () => {
    // 1. SPA Unsaved Changes Guard intercepts Sidebar navigation with confirmation dialog
    const DirtySettingsStub = () => {
      useUnsavedChangesGuard(true, 'Unsaved DHIS2 password changes will be lost.');
      return <div>Dirty Page</div>;
    };

    render(
      <ThemeProvider>
        <I18nProvider>
          <MemoryRouter initialEntries={['/settings']}>
            <NavigationGuardProvider>
              <Sidebar
                isMobileOpen={false}
                setIsMobileOpen={vi.fn()}
                isCollapsed={false}
                setIsCollapsed={vi.fn()}
                sidebarWidth={280}
                onSidebarWidthChange={vi.fn()}
              />
              <DirtySettingsStub />
            </NavigationGuardProvider>
          </MemoryRouter>
        </I18nProvider>
      </ThemeProvider>
    );

    fireEvent.click(screen.getByRole('link', { name: /Dashboard/i }));
    expect(await screen.findByText(/Unsaved Changes/i)).toBeInTheDocument();
    expect(screen.getByText(/Unsaved DHIS2 password changes will be lost/i)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /Stay & Keep Editing/i }));
    expect(screen.queryByText(/Unsaved Changes/i)).not.toBeInTheDocument();

    // 2. Command Palette executes Quick Actions (Switch Dark Mode) & matches Recent Jobs
    cleanup();
    const jobCtxValue = {
      jobs: [{ id: 'job_9988', action: 'Bahmni Sync', module: 'interop_bahmni', status: 'completed' }],
      runningJobs: [],
      recentResumableJobs: [],
      isTrayOpen: false,
      toggleTray: vi.fn(),
    };
    const onClosePalette = vi.fn();
    render(
      <ThemeProvider>
        <I18nProvider>
          <ActiveJobsContext.Provider value={jobCtxValue}>
            <MemoryRouter>
              <CommandPalette isOpen onClose={onClosePalette} />
            </MemoryRouter>
          </ActiveJobsContext.Provider>
        </I18nProvider>
      </ThemeProvider>
    );

    const paletteInput = screen.getByPlaceholderText(/Search tools, jobs, or run quick actions/i);
    expect(screen.getByText('Quick Actions')).toBeInTheDocument();
    fireEvent.change(paletteInput, { target: { value: 'Dark Mode' } });
    fireEvent.click(screen.getByText(/Switch to Dark Mode/i));
    expect(onClosePalette).toHaveBeenCalledTimes(1);
    expect(document.documentElement.classList.contains('dark')).toBe(true);

    // Search matches recent job ID cleanly
    fireEvent.change(paletteInput, { target: { value: 'job_9988' } });
    expect(screen.getByText(/Bahmni Sync \(#job_9988\)/i)).toBeInTheDocument();

    // 3. JobPanel renders 3-stage pipeline timeline & Top-Right Toast supports inline action without colliding with bottom-right tray
    cleanup();
    const ActionToastTrigger = () => {
      const toast = useToast();
      return (
        <button
          type="button"
          onClick={() =>
            toast.info('Sync finished cleanly.', 'Pipeline Complete', {
              label: 'Inspect Result',
              onClick: vi.fn(),
            })
          }
        >
          Fire Toast
        </button>
      );
    };

    render(
      <ToastProvider>
        <MemoryRouter>
          <ActionToastTrigger />
          <JobPanel
            jobId="job_stage_1"
            isStreaming
            jobState={{ status: 'running', progress: 55, message: 'Transforming records...' }}
            logs={['[INFO] Extracted 42 patients', '[INFO] Transforming rows']}
            title="OpenMRS 3 Sync"
          />
        </MemoryRouter>
      </ToastProvider>
    );

    expect(screen.getByText('Extract EMR')).toBeInTheDocument();
    expect(screen.getByText('Transform & Map')).toBeInTheDocument();
    expect(screen.getByText('Push to DHIS2')).toBeInTheDocument();

    // Export-only, transform-only, and import-only interop jobs show accurate step labels
    cleanup();
    render(
      <ToastProvider>
        <MemoryRouter>
          <JobPanel
            jobId="exp_1"
            jobState={{ status: 'completed', progress: 100, message: 'Export complete (1 patient, Delivery, csv).' }}
            logs={['[05:34:24] [INFO] Started job exp_1 (interop_o3_export: general)']}
            title="Interoperability Job Execution"
          />
        </MemoryRouter>
      </ToastProvider>
    );
    expect(screen.getByText('Connect EMR')).toBeInTheDocument();
    expect(screen.getByText('Extract Visits')).toBeInTheDocument();
    expect(screen.getByText('Write Output')).toBeInTheDocument();
    expect(screen.queryByText('Push to DHIS2')).not.toBeInTheDocument();

    cleanup();
    render(
      <ToastProvider>
        <MemoryRouter>
          <JobPanel
            jobId="tr_1"
            jobState={{ status: 'running', progress: 50, module: 'interop_bahmni_transform', message: 'Transforming...' }}
            logs={[]}
            title="Interoperability Job Execution"
          />
        </MemoryRouter>
      </ToastProvider>
    );
    expect(screen.getByText('Read Export')).toBeInTheDocument();
    expect(screen.getByText('Transform & Map')).toBeInTheDocument();
    expect(screen.getByText('Write Output')).toBeInTheDocument();
    expect(screen.queryByText('Push to DHIS2')).not.toBeInTheDocument();

    cleanup();
    render(
      <ToastProvider>
        <MemoryRouter>
          <JobPanel
            jobId="imp_1"
            jobState={{ status: 'running', progress: 65, module: 'interop_o3_import', message: 'Importing...' }}
            logs={[]}
            title="Interoperability Job Execution"
          />
        </MemoryRouter>
      </ToastProvider>
    );
    expect(screen.getByText('Connect DHIS2')).toBeInTheDocument();
    expect(screen.getByText('Validate Payloads')).toBeInTheDocument();
    expect(screen.getByText('Push to DHIS2')).toBeInTheDocument();

    cleanup();
    render(
      <ToastProvider>
        <MemoryRouter>
          <ActionToastTrigger />
        </MemoryRouter>
      </ToastProvider>
    );

    fireEvent.click(screen.getByRole('button', { name: 'Fire Toast' }));
    const toastMsg = await screen.findByText('Sync finished cleanly.');
    const toastViewport = toastMsg.closest('[aria-live="polite"]');
    expect(toastViewport.className).toContain('top-20');
    expect(toastViewport.className).not.toContain('bottom-4');
    expect(screen.getByRole('button', { name: 'Inspect Result' })).toBeInTheDocument();

    // 4. Fresh-install Dashboard (0 jobs) renders dismissible Quick Setup Guide
    cleanup();
    const origFetch = globalThis.fetch;
    globalThis.fetch = vi.fn(async (url) => {
      if (String(url).includes('/api/dashboard/stats')) {
        return {
          ok: true,
          json: async () => ({
            job_stats: { total: 0, completed: 0 },
            analytics: { totals: {}, by_source: [], daily: [], pathways: [], methods: [] },
          }),
        };
      }
      return { ok: true, json: async () => [] };
    });

    try {
      render(
        <I18nProvider>
          <MemoryRouter>
            <Dashboard />
          </MemoryRouter>
        </I18nProvider>
      );
      expect(await screen.findByText(/Welcome to IMNID Hub — Quick Setup Guide/i)).toBeInTheDocument();
      fireEvent.click(screen.getByRole('button', { name: 'Dismiss' }));
      expect(screen.queryByText(/Welcome to IMNID Hub — Quick Setup Guide/i)).not.toBeInTheDocument();
      expect(localStorage.getItem('imnid_setup_dismissed')).toBe('true');
    } finally {
      globalThis.fetch = origFetch;
      cleanup();
    }
  });

  it('displays full untruncated CM-11..CM-17 tool names in Legacy21ToolsPage, distinctive non-split Login, and per-module View/Edit User Management matrix', async () => {
    const origFetch = globalThis.fetch;
    const submittedUsers = [];

    globalThis.fetch = vi.fn(async (url, opts = {}) => {
      const u = String(url);
      if (u.includes('/api/auth/users') && opts.method === 'POST') {
        const body = JSON.parse(opts.body);
        submittedUsers.push(body);
        return { ok: true, json: async () => ({ ok: true, user: { id: 9, ...body } }) };
      }
      if (u.includes('/api/auth/users')) {
        return {
          ok: true,
          json: async () => ({
            users: [
              {
                id: 1,
                username: 'admin',
                role: 'admin',
                allowed_facilities: ['*'],
                must_change_password: false,
                created_at: '2026-01-01',
              },
              {
                id: 2,
                username: 'sync_officer',
                role: 'custom',
                allowed_facilities: ['ADMT'],
                module_permissions: {
                  dashboard: 'view',
                  jobs: 'view',
                  data_management: 'edit',
                  interop: 'none',
                  concepts: 'none',
                  hmis: 'none',
                  smartcare: 'none',
                  settings: 'none',
                },
                must_change_password: false,
                created_at: '2026-02-01',
              },
            ],
          }),
        };
      }
      if (u.includes('/api/v1/interop/facilities')) {
        return { ok: true, json: async () => ({ facilities: [{ code: 'ADMT', name: 'Adama Hospital', region: 'Oromia' }] }) };
      }
      return { ok: true, json: async () => [] };
    });

    try {
      // 1. Legacy 2.1 Tools displays full tool names without single-line truncation
      render(
        <I18nProvider>
          <ToastProvider>
            <MemoryRouter>
              <Legacy21ToolsPage />
            </MemoryRouter>
          </ToastProvider>
        </I18nProvider>
      );

      for (const fullName of [
        'Legacy 2.1 Concept Exporter',
        'Legacy 2.1 DHIS2 Concept Converter',
        'Legacy 2.1 Bulk Concept Importer',
        'Legacy 2.1 DD Differences Converter',
        'Bahmni Config Merger & SSH Deployer',
        'Tabular Form & Dashboard Importer',
      ]) {
        const matches = screen.getAllByText(fullName);
        expect(matches.length).toBeGreaterThanOrEqual(1);
        expect(matches[0].className).not.toContain('truncate');
      }

      // 2. Distinctive non-split Login displays floating glass card + bottom horizontal telemetry dock
      cleanup();
      render(
        <ThemeProvider>
          <I18nProvider>
            <MemoryRouter>
              <Login />
            </MemoryRouter>
          </I18nProvider>
        </ThemeProvider>
      );
      expect(screen.getByText(/IMNID Hub Engine/i)).toBeInTheDocument();
      expect(screen.getByText(/OpenMRS 3 · Bahmni · SmartCare/i)).toBeInTheDocument();
      expect(screen.getByText(/DHIS2 Tracker · MoH HMIS · REDCap/i)).toBeInTheDocument();

      // 3. UserManagementPanel allows per-module View/Edit permissions & one-click presets
      cleanup();
      render(
        <I18nProvider>
          <ToastProvider>
            <UserManagementPanel />
          </ToastProvider>
        </I18nProvider>
      );

      expect(await screen.findByText('sync_officer')).toBeInTheDocument();
      expect(screen.getByText('All Modules (Full Admin)')).toBeInTheDocument();
      expect(screen.getByText('Data Mgmt')).toBeInTheDocument();

      fireEvent.click(screen.getByRole('button', { name: /New User/i }));
      fireEvent.change(screen.getByLabelText(/Username/i), { target: { value: 'adama_clerk' } });
      fireEvent.change(screen.getByLabelText(/Initial Password/i), { target: { value: 'StrongPass#2026' } });

      // Apply Data Sync Officer template -> Dashboard=view, Data Management=edit, Concepts=none
      fireEvent.click(screen.getByRole('button', { name: 'Data Sync Officer' }));

      // Also customize HMIS to Edit / Sync individually
      const hmisGroup = screen.getByRole('group', { name: /HMIS Reporting & Registers access/i });
      fireEvent.click(within(hmisGroup).getByRole('button', { name: /Edit \/ Sync/i }));

      fireEvent.click(screen.getByRole('button', { name: /Create Account/i }));
      await vi.waitFor(() => expect(submittedUsers).toHaveLength(1));
      expect(submittedUsers[0].role).toBe('custom');
      expect(submittedUsers[0].module_permissions.dashboard).toBe('view');
      expect(submittedUsers[0].module_permissions.data_management).toBe('edit');
      expect(submittedUsers[0].module_permissions.hmis).toBe('edit');
      expect(submittedUsers[0].module_permissions.concepts).toBe('none');
      expect(submittedUsers[0].module_permissions.settings).toBe('none');
    } finally {
      globalThis.fetch = origFetch;
      cleanup();
    }
  });

  it('omits upfront Output Directory/Filename on all 4 HMIS pages and allows choosing directory + filename at download time', async () => {
    const origFetch = globalThis.fetch;
    const origSavePicker = window.showSaveFilePicker;
    const origDirPicker = window.showDirectoryPicker;
    const origCreateObjectUrl = URL.createObjectURL;
    const origRevokeObjectUrl = URL.revokeObjectURL;

    URL.createObjectURL = vi.fn(() => 'blob:mock-xlsx');
    URL.revokeObjectURL = vi.fn();

    globalThis.fetch = vi.fn(async (url) => {
      const u = String(url);
      if (u.includes('/api/hmis/ethiopian-calendar')) {
        return {
          ok: true,
          json: async () => ({
            period_code: '201807',
            gregorian_start: '2026-03-10',
            gregorian_end: '2026-04-08',
            available_years: ['2017', '2018', '2019'],
          }),
        };
      }
      if (u.includes('/api/hmis/preview/delivery_register_201807.xlsx')) {
        return {
          ok: true,
          json: async () => ({
            kind: 'register_sheet',
            filename: 'delivery_register_201807.xlsx',
            title: 'MATERNITY DELIVERY REGISTER',
            sheets: ['Delivery Register'],
            selected_sheet: 'Delivery Register',
            columns: [{ index: 0, label: 'MRN', number: '(2)' }],
            rows: [['MRN-777']],
            total_rows: 1,
            page: 1,
            page_size: 50,
            total_pages: 1,
          }),
        };
      }
      if (u.includes('/api/hmis/download/')) {
        return { ok: true, blob: async () => new Blob(['xlsx-data']) };
      }
      return { ok: true, json: async () => ({ programs: [], org_units: [], connections: [] }) };
    });

    try {
      // 1. None of the 4 HMIS pages should render upfront Output Directory or Output Filename fields
      for (const PageComp of [
        DeliveryRegisterPage,
        NicuRegisterPage,
        HmisRmhReportPage,
        HmisNchReportPage,
      ]) {
        render(
          <MemoryRouter>
            <ToastProvider>
              <PageComp />
            </ToastProvider>
          </MemoryRouter>
        );
        expect(screen.queryByText(/Output Directory/i)).not.toBeInTheDocument();
        expect(screen.queryByLabelText(/Output File ?name/i)).not.toBeInTheDocument();
        cleanup();
      }

      // 2. Inside the browser spreadsheet viewer, Save dialog lets user edit filename AND pick directory via OS Save As picker
      const pickedOptions = [];
      const writtenBlobs = [];
      window.showSaveFilePicker = vi.fn(async (opts) => {
        pickedOptions.push(opts);
        return {
          name: opts.suggestedName,
          createWritable: async () => ({
            write: async (b) => writtenBlobs.push(b),
            close: async () => {},
          }),
        };
      });

      const dirSavedFiles = [];
      window.showDirectoryPicker = vi.fn(async () => ({
        name: 'Adama_HMIS_Archive',
        queryPermission: async () => 'granted',
        getFileHandle: async (fname) => ({
          name: fname,
          createWritable: async () => ({
            write: async (b) => dirSavedFiles.push({ fname, size: b.size }),
            close: async () => {},
          }),
        }),
      }));

      render(
        <MemoryRouter>
          <ToastProvider>
            <HmisPreviewExportCard
              jobState={{
                job_id: 'hmis-save-test-1',
                status: 'completed',
                artifacts: { filename: 'delivery_register_201807.xlsx' },
              }}
              mode="register"
              title="Delivery Register Preview & Export"
            />
          </ToastProvider>
        </MemoryRouter>
      );

      expect(await screen.findByText('MRN-777')).toBeInTheDocument();

      // Open Save dialog and customize filename -> OS Save As picker receives custom .xlsx filename
      fireEvent.click(screen.getByRole('button', { name: /Download \/ Save Excel/i }));
      const saveDialog = await screen.findByRole('dialog', { name: /Save Workbook to Local Computer/i });
      const nameInput = within(saveDialog).getByLabelText(/File Name/i);
      fireEvent.change(nameInput, { target: { value: 'Adama_Megabit_Delivery' } });
      fireEvent.click(within(saveDialog).getByRole('button', { name: /Choose Folder & Save/i }));

      await vi.waitFor(() => expect(writtenBlobs).toHaveLength(1));
      await vi.waitFor(() =>
        expect(screen.queryByRole('dialog', { name: /Save Workbook to Local Computer/i })).not.toBeInTheDocument()
      );
      expect(pickedOptions).toHaveLength(1);
      expect(pickedOptions[0].suggestedName).toBe('Adama_Megabit_Delivery.xlsx');

      // Re-open Save dialog, browse explicit local directory, rename, and save straight to that folder
      fireEvent.click(screen.getByRole('button', { name: /Download \/ Save Excel/i }));
      const saveDialog2 = await screen.findByRole('dialog', { name: /Save Workbook to Local Computer/i });
      fireEvent.click(within(saveDialog2).getByRole('button', { name: /Browse Folder/i }));
      expect(await within(saveDialog2).findByText('Adama_HMIS_Archive')).toBeInTheDocument();
      fireEvent.change(within(saveDialog2).getByLabelText(/File Name/i), {
        target: { value: 'Final_Delivery_Register' },
      });
      fireEvent.click(within(saveDialog2).getByRole('button', { name: /Save to Adama_HMIS_Archive/i }));

      await vi.waitFor(() => expect(dirSavedFiles).toHaveLength(1));
      expect(dirSavedFiles[0].fname).toBe('Final_Delivery_Register.xlsx');
    } finally {
      globalThis.fetch = origFetch;
      window.showSaveFilePicker = origSavePicker;
      window.showDirectoryPicker = origDirPicker;
      URL.createObjectURL = origCreateObjectUrl;
      URL.revokeObjectURL = origRevokeObjectUrl;
      cleanup();
    }
  });

  it('auto-opens generated workbook in a new browser tab and uses Ethiopian HMIS 21st-to-20th reporting periods', async () => {
    // 1. Verify Ethiopian HMIS 21st–20th active reporting period calculation
    expect(gregorianToEthiopian(new Date(2025, 9, 30))).toEqual({ year: 2018, month: 2 }); // Tikimt 20 -> Tikimt
    expect(gregorianToEthiopian(new Date(2025, 9, 31))).toEqual({ year: 2018, month: 3 }); // Tikimt 21 -> Hidar
    expect(gregorianToEthiopian(new Date(2026, 7, 27))).toEqual({ year: 2019, month: 1 }); // Nehase 21 -> Meskerem 2019
    expect(gregorianToEthiopian(new Date(2026, 8, 8))).toEqual({ year: 2019, month: 1 });  // Pagume 3 -> Meskerem 2019

    const origFetch = globalThis.fetch;
    const origOpen = window.open;
    const origEventSource = globalThis.EventSource;
    const origCreateObjectUrl = URL.createObjectURL;
    const origRevokeObjectUrl = URL.revokeObjectURL;

    let esListeners = {};
    class MockEventSource {
      addEventListener(name, cb) {
        esListeners[name] = cb;
      }
      close() {}
    }
    globalThis.EventSource = MockEventSource;

    const replacedUrls = [];
    const writtenDocs = [];
    let focusCalls = 0;
    const fakeTab = {
      closed: false,
      document: {
        open: vi.fn(),
        write: vi.fn((html) => writtenDocs.push(String(html))),
        close: vi.fn(),
      },
      location: {
        replace: vi.fn((url) => replacedUrls.push(String(url))),
      },
      focus: vi.fn(() => {
        focusCalls += 1;
      }),
      close: vi.fn(),
    };

    window.open = vi.fn(() => fakeTab);
    URL.createObjectURL = vi.fn(() => 'blob:hmis-auto-tab');
    URL.revokeObjectURL = vi.fn();

    globalThis.fetch = vi.fn(async (url, opts = {}) => {
      const u = String(url);
      if (u.includes('/api/hmis/ethiopian-calendar')) {
        return {
          ok: true,
          json: async () => ({
            year: 2018,
            month: 3,
            month_name: 'Hidar',
            ethiopian_window: 'Tikimt 21 – Hidar 20',
            period_code: '201803',
            gregorian_start: '2025-10-31',
            gregorian_end: '2025-11-29',
            available_years: ['2017', '2018', '2019'],
          }),
        };
      }
      if (u.includes('/api/hmis/rmh/delivery-register-dhis2') && opts.method === 'POST') {
        return { ok: true, json: async () => ({ job_id: 'job-auto-tab-1', status: 'submitted' }) };
      }
      if (u.includes('/api/jobs/job-auto-tab-1')) {
        return {
          ok: true,
          json: async () => ({
            id: 'job-auto-tab-1',
            status: 'completed',
            result_file: 'delivery_register_201803.xlsx',
            artifacts: { filename: 'delivery_register_201803.xlsx', output_file: '/data/exports/delivery_register_201803.xlsx' },
          }),
        };
      }
      if (u.includes('/api/hmis/view/delivery_register_201803.xlsx')) {
        return {
          ok: true,
          text: async () => '<!DOCTYPE html><html><body><table><tr><td>Delivery Register</td></tr></table></body></html>',
        };
      }
      if (u.includes('/api/hmis/preview/delivery_register_201803.xlsx')) {
        return {
          ok: true,
          json: async () => ({
            kind: 'register_sheet',
            filename: 'delivery_register_201803.xlsx',
            sheets: ['Delivery Register'],
            selected_sheet: 'Delivery Register',
            columns: [{ index: 0, label: 'MRN', number: '(2)' }],
            rows: [['MRN-555']],
            total_rows: 1,
            page: 1,
            page_size: 50,
            total_pages: 1,
          }),
        };
      }
      return { ok: true, json: async () => ({ programs: [], org_units: [], connections: [] }) };
    });

    try {
      render(
        <MemoryRouter>
          <ToastProvider>
            <DeliveryRegisterPage />
          </ToastProvider>
        </MemoryRouter>
      );

      // Verify corrected Ethiopian HMIS 21st–20th dropdown labels and Gregorian window display
      expect(await screen.findByText(/2025-10-31 → 2025-11-29/)).toBeInTheDocument();
      expect(screen.getByText(/Tikimt 21 – Hidar 20 ·/)).toBeInTheDocument();
      expect(screen.getByRole('option', { name: 'Hidar (Tikimt 21 – Hidar 20)' })).toBeInTheDocument();
      expect(screen.getByRole('option', { name: 'Meskerem (Nehase 21 – Meskerem 20)' })).toBeInTheDocument();
      expect(screen.queryByRole('option', { name: /Pagumen/i })).not.toBeInTheDocument();

      // Clicking Generate opens the new browser tab synchronously with a loading screen
      fireEvent.click(screen.getByRole('button', { name: /Generate Register/i }));
      expect(window.open).toHaveBeenCalledWith('', '_blank');
      expect(writtenDocs.some((d) => d.includes('Generating Delivery Register'))).toBe(true);

      // Once SSE emits completed, the pre-opened tab automatically loads the styled workbook HTML
      await vi.waitFor(() => expect(typeof esListeners.status).toBe('function'));
      esListeners.status({
        data: JSON.stringify({
          id: 'job-auto-tab-1',
          status: 'completed',
          result_file: 'delivery_register_201803.xlsx',
          artifacts: { filename: 'delivery_register_201803.xlsx' },
        }),
      });

      await vi.waitFor(() => expect(replacedUrls).toEqual(['blob:hmis-auto-tab']));
      expect(focusCalls).toBeGreaterThanOrEqual(1);
    } finally {
      globalThis.fetch = origFetch;
      window.open = origOpen;
      globalThis.EventSource = origEventSource;
      URL.createObjectURL = origCreateObjectUrl;
      URL.revokeObjectURL = origRevokeObjectUrl;
      cleanup();
    }
  });
});
