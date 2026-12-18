import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import DbBackupPage from '../pages/server-management/DbBackupPage';
import DbRestorePage from '../pages/server-management/DbRestorePage';
import ServerManagementIndex from '../pages/server-management/ServerManagementIndex';
import { validateHostDirectoryPath } from '../pages/server-management/HostFolderBrowserModal';
import SchedulerPage from '../pages/interop/SchedulerPage';
import ConfirmDialog from '../ui/ConfirmDialog';
import { Checkbox, OptionCard, Switch, FormField, DirectoryPicker, JobPanel } from '../ui';
import { MODULE_DEFINITIONS, getModuleForPath } from '../utils/permissions';

const STABLE_AUTH_HEADER = () => ({ Authorization: 'Bearer test-token' });
const STABLE_SHOW_TOAST = vi.fn();
const STABLE_T = (_k, fallback) => fallback || _k;

vi.mock('../context/AuthContext', () => ({
  useAuth: () => ({
    user: { username: 'admin', role: 'admin' },
    isAdmin: true,
    isViewer: false,
    authHeader: STABLE_AUTH_HEADER,
    canView: () => true,
    canEdit: () => true,
  }),
}));

vi.mock('../ui/ToastProvider', () => ({
  useToast: () => ({
    showToast: STABLE_SHOW_TOAST,
  }),
}));

vi.mock('../context/I18nContext', () => ({
  useI18n: () => ({
    t: STABLE_T,
    locale: 'en',
  }),
}));

const MOCK_STATUS = {
  target_mode: 'local',
  docker_available: true,
  docker_error: '',
  db_container: {
    name: 'openmrs-production-db-1',
    image: 'mariadb:10.11.7',
    status: 'Up 2 hours (healthy)',
    running: true,
    healthy: true,
    project: 'openmrs-production',
    service: 'db',
    working_dir: '/home/kbrom/openmrs-production',
  },
  stack_containers: [
    {
      name: 'openmrs-production-db-1',
      image: 'mariadb:10.11.7',
      status: 'Up 2 hours (healthy)',
      running: true,
      healthy: true,
      service: 'db',
    },
  ],
  detected_db_name: 'openmrs',
  detected_db_user: 'openmrs',
  has_container_password: true,
  project_dir: '/home/kbrom/openmrs-production',
  backup_directory: {
    path: '/home/backup',
    exists: true,
    writable: true,
    free_human: '98.66 GB',
  },
};

const MOCK_FILES = {
  output_dir: '/home/backup',
  directory: { path: '/home/backup', exists: true, writable: true, free_human: '98.66 GB' },
  count: 1,
  total_size_human: '3.79 MB',
  files: [
    {
      filename: 'openmrs-backup-20261214-020000.sql.gz',
      path: '/home/backup/openmrs-backup-20261214-020000.sql.gz',
      size_bytes: 3976870,
      size_human: '3.79 MB',
      file_format: 'sql.gz',
      modified_at: '2026-12-14T02:00:00Z',
    },
  ],
};

const MOCK_BACKUP_SCHEDULES = [
  {
    id: 'bkp_sched_1',
    name: 'Nightly OpenMRS 3 Backup',
    emr_system: 'openmrs3',
    deployment_type: 'docker',
    target_mode: 'local',
    output_dir: '/home/backup',
    filename_prefix: 'openmrs-backup',
    file_format: 'sql.gz',
    retention_count: 30,
    catch_up_missed: true,
    cron_expr: '0 2 * * *',
    enabled: true,
  },
];

const MOCK_INTEROP_SCHEDULES = [
  {
    id: 'sync_sched_1',
    name: 'Daily NICU Sync',
    system: 'o3',
    facility_code: 'ADMT',
    facility_name: 'Adama Teaching Hospital',
    visit_type_name: 'NICU',
    visit_type_names: ['NICU'],
    neonatal_target: 'nid',
    dhis2_target: 'offline',
    lookback_days: 7,
    cron_expr: '0 2 * * *',
    incremental: true,
    dry_run: false,
    enabled: true,
  },
];

describe('Server Management Separate Backup & Restore Menus + Schedule Delete Fixes', () => {
  let postedBodies;
  let deletedUrls;
  let mockStatusOverride;
  let mockBackupFilesOverride;
  let mockBackupSchedulesOverride;
  let mockInteropSchedulesOverride;
  let mockMkdirBodies;

  beforeEach(() => {
    postedBodies = [];
    deletedUrls = [];
    mockStatusOverride = null;
    mockBackupFilesOverride = null;
    mockBackupSchedulesOverride = null;
    mockInteropSchedulesOverride = null;
    mockMkdirBodies = [];
    globalThis.fetch = vi.fn(async (url, opts = {}) => {
      const u = String(url);
      if (u.includes('/api/server-management/openmrs/status')) {
        return { ok: true, json: async () => mockStatusOverride || MOCK_STATUS };
      }
      if (u.includes('/api/server-management/filesystem/list')) {
        return {
          ok: true,
          json: async () => ({
            current_path: '/mnt/usb',
            display_path: '/mnt/usb',
            parent_path: '/mnt',
            is_virtual_root: false,
            writable: true,
            directories: [{ name: 'hospital_dumps', path: '/mnt/usb/hospital_dumps', writable: true }],
            shortcuts: [
              { label: 'Root (/)', path: '/' },
              { label: 'Default (/home/backup)', path: '/home/backup' },
            ],
            requested_path: '/mnt/usb',
            requested_exists: true,
            host_info: (mockStatusOverride || MOCK_STATUS).host_info || {
              os: 'linux',
              os_label: 'Linux',
              is_windows: false,
              hostname: 'hospital-server',
              default_backup_dir: '/home/backup',
            },
            error: '',
          }),
        };
      }
      if (u.includes('/api/server-management/filesystem/mkdir') && opts.method === 'POST') {
        const body = JSON.parse(opts.body);
        mockMkdirBodies.push(body);
        return { ok: true, json: async () => ({ created: true, path: body.path, writable: true }) };
      }
      if (u.includes('/api/server-management/filesystem/pick-native') && opts.method === 'POST') {
        return { ok: true, json: async () => ({ available: false, path: '', canceled: false }) };
      }
      if (u.includes('/api/server-management/backups/files')) {
        return { ok: true, json: async () => mockBackupFilesOverride || MOCK_FILES };
      }
      if (u.includes('/api/server-management/backups/schedules/') && opts.method === 'DELETE') {
        deletedUrls.push(u);
        return { ok: true, json: async () => ({ deleted: true }) };
      }
      if (u.includes('/api/server-management/backups/schedules') && (!opts.method || opts.method === 'GET')) {
        return { ok: true, json: async () => ({ schedules: mockBackupSchedulesOverride || [] }) };
      }
      if (u.includes('/api/server-management/backups/schedules') && opts.method === 'POST') {
        const body = JSON.parse(opts.body);
        postedBodies.push(body);
        return {
          ok: true,
          json: async () => ({
            schedule: { id: 'sched_1', ...body },
          }),
        };
      }
      if (u.includes('/api/server-management/vault/bahmni-ssh')) {
        return {
          ok: true,
          json: async () => ({ configured: true, host: '172.16.75.128', port: 22, username: 'root' }),
        };
      }
      if (u.includes('/api/server-management/backups/restore') && opts.method === 'POST') {
        const body = JSON.parse(opts.body);
        postedBodies.push({ _endpoint: 'restore', ...body });
        return { ok: true, json: async () => ({ job_id: 'restore_job_1', source_file: body.filename }) };
      }
      if (u.includes('/api/v1/interop/facilities')) {
        return {
          ok: true,
          json: async () => ({
            facilities: [
              { code: 'ADMT', name: 'Adama Teaching Hospital', is_learning_site: true },
              { code: 'BRM', name: 'Boru Meda GH', is_learning_site: false },
            ],
          }),
        };
      }
      if (u.includes('/api/v1/interop/visit-types')) {
        return { ok: true, json: async () => ({ visit_types: [{ name: 'Delivery' }, { name: 'NICU' }] }) };
      }
      if (u.includes('/api/v1/interop/schedules/') && opts.method === 'DELETE') {
        deletedUrls.push(u);
        return { ok: true, json: async () => ({ deleted: true }) };
      }
      if (u.includes('/api/v1/interop/schedules') && (!opts.method || opts.method === 'GET')) {
        return { ok: true, json: async () => ({ schedules: mockInteropSchedulesOverride || [] }) };
      }
      if (u.includes('/api/v1/interop/schedules') && opts.method === 'POST') {
        const body = JSON.parse(opts.body);
        postedBodies.push({ _endpoint: 'interop_schedule', ...body });
        return { ok: true, json: async () => ({ status: 'created', schedule: { id: 'isched_1', ...body } }) };
      }
      if (u.includes('/api/connections/status')) {
        return {
          ok: true,
          json: async () => ({
            dhis2_online: { name: 'DHIS2 Online', configured: false, status: 'not_configured', effective_url: '' },
          }),
        };
      }
      if (u.includes('/api/settings/connections')) {
        return { ok: true, json: async () => [] };
      }
      if (u.includes('/api/jobs')) {
        return { ok: true, json: async () => ({ jobs: [] }) };
      }
      return { ok: true, json: async () => ({}) };
    });
  });

  it('registers server_management in RBAC module catalog and resolves both backup and restore paths', () => {
    const mod = MODULE_DEFINITIONS.find((m) => m.key === 'server_management');
    expect(mod).toBeTruthy();
    expect(mod.path).toBe('/server-management');
    expect(getModuleForPath('/server-management')).toBe('server_management');
    expect(getModuleForPath('/server-management/db-backup')).toBe('server_management');
    expect(getModuleForPath('/server-management/db-restore')).toBe('server_management');
  });

  it('renders ServerManagementIndex with TWO separate cards: Database Backup and Database Restore', async () => {
    render(
      <MemoryRouter initialEntries={['/server-management']}>
        <ServerManagementIndex />
      </MemoryRouter>
    );

    expect(screen.getByRole('heading', { name: 'Server Management' })).toBeInTheDocument();
    expect(screen.getByText('Database Backup')).toBeInTheDocument();
    expect(screen.getByText('Database Restore')).toBeInTheDocument();
    expect(screen.queryByText('Database Backup & Restore')).not.toBeInTheDocument();
    await waitFor(() => {
      expect(screen.getByText(/DB Online: openmrs-production-db-1/i)).toBeInTheDocument();
    });
  });

  it('allows choosing .sql.gz or .sql format and saving an automatic backup schedule on DbBackupPage', async () => {
    render(
      <MemoryRouter initialEntries={['/server-management/db-backup']}>
        <DbBackupPage />
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getByText('openmrs-backup-20261214-020000.sql.gz')).toBeInTheDocument();
    });

    // Switch format from .sql.gz to plain .sql
    const formatSelect = screen.getByLabelText(/Backup File Format/i);
    expect(formatSelect.value).toBe('sql.gz');
    fireEvent.change(formatSelect, { target: { value: 'sql' } });
    expect(formatSelect.value).toBe('sql');

    // Submit automatic backup schedule
    fireEvent.click(screen.getByRole('button', { name: /Save Automatic Schedule/i }));

    await waitFor(() => {
      expect(postedBodies.length).toBe(1);
    });
    expect(postedBodies[0].file_format).toBe('sql');
    expect(postedBodies[0].output_dir).toBe('/home/backup');
    expect(postedBodies[0].catch_up_missed).toBe(true);
    expect(postedBodies[0].retention_count).toBe(30);
    expect(postedBodies[0].target_mode).toBe('local');
  });

  it('allows deleting a DB backup schedule even when backup files on disk are deleted and no external system is configured', async () => {
    mockBackupFilesOverride = {
      output_dir: '/home/backup',
      directory: { path: '/home/backup', exists: false, writable: false, free_human: '' },
      count: 0,
      total_size_human: '0 B',
      files: [],
    };
    mockBackupSchedulesOverride = MOCK_BACKUP_SCHEDULES;

    render(
      <MemoryRouter initialEntries={['/server-management/db-backup']}>
        <DbBackupPage />
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getByText('Nightly OpenMRS 3 Backup')).toBeInTheDocument();
    });

    fireEvent.click(screen.getByTitle('Delete Schedule'));

    const dialog = await screen.findByRole('dialog');
    const confirmBtn = within(dialog).getByRole('button', { name: /^Delete Schedule$/i });
    expect(confirmBtn).not.toBeDisabled();
    expect(within(dialog).queryByText(/Write Action Blocked/i)).not.toBeInTheDocument();

    fireEvent.click(confirmBtn);
    await waitFor(() => {
      expect(deletedUrls.some((u) => u.includes('/api/server-management/backups/schedules/bkp_sched_1'))).toBe(true);
    });
  });

  it('supports standalone DbRestorePage for Bahmni & OpenMRS 3 with RESTORE confirmation', async () => {
    render(
      <MemoryRouter initialEntries={['/server-management/db-restore']}>
        <DbRestorePage />
      </MemoryRouter>
    );

    expect(screen.getByRole('heading', { name: 'Database Restore' })).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.getAllByText('openmrs-backup-20261214-020000.sql.gz').length).toBeGreaterThan(0);
    });

    // Switch Target EMR System to Bahmni -> Bahmni Deployment selector appears
    const emrSelect = screen.getByLabelText(/Target EMR System/i);
    fireEvent.change(emrSelect, { target: { value: 'bahmni' } });
    expect(screen.getByLabelText(/Bahmni Deployment Type/i)).toBeInTheDocument();

    const submitRestoreBtn = screen.getByRole('button', { name: /Restore Database Now/i });
    expect(submitRestoreBtn).toBeDisabled();

    const confirmInput = screen.getByLabelText(/Type "RESTORE" to unlock/i);
    fireEvent.change(confirmInput, { target: { value: 'RESTORE' } });
    expect(submitRestoreBtn).not.toBeDisabled();
    fireEvent.click(submitRestoreBtn);

    await waitFor(() => {
      expect(postedBodies.some((p) => p._endpoint === 'restore')).toBe(true);
    });
    const restoreReq = postedBodies.find((p) => p._endpoint === 'restore');
    expect(restoreReq.emr_system).toBe('bahmni');
    expect(restoreReq.filename).toBe('openmrs-backup-20261214-020000.sql.gz');
    expect(restoreReq.create_safety_backup).toBe(true);
    expect(restoreReq.confirm_text).toBe('RESTORE');
  });

  it('shows NCF vs NID destination in Interop Sync Scheduler and allows deleting sync schedules cleanly', async () => {
    mockInteropSchedulesOverride = MOCK_INTEROP_SCHEDULES;

    render(
      <MemoryRouter initialEntries={['/interop/scheduler?system=o3']}>
        <SchedulerPage />
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getByLabelText(/Visit Type/i)).toBeInTheDocument();
      expect(screen.getByText('Daily NICU Sync')).toBeInTheDocument();
    });

    // 1) Delete existing sync schedule — ConfirmDialog must NOT block with "Write Action Blocked"
    fireEvent.click(screen.getByRole('button', { name: /Delete schedule Daily NICU Sync/i }));
    const dialog = await screen.findByRole('dialog');
    const deleteConfirmBtn = within(dialog).getByRole('button', { name: /^Delete Schedule$/i });
    expect(deleteConfirmBtn).not.toBeDisabled();
    expect(within(dialog).queryByText(/Write Action Blocked/i)).not.toBeInTheDocument();

    fireEvent.click(deleteConfirmBtn);
    await waitFor(() => {
      expect(deletedUrls.some((u) => u.includes('/api/v1/interop/schedules/sync_sched_1'))).toBe(true);
    });

    // 2) Select NICU visit type on Learning Site (Adama Teaching Hospital) -> EMR to NID option appears
    const vtSelect = screen.getByLabelText(/Visit Type/i);
    fireEvent.change(vtSelect, { target: { value: 'NICU' } });

    await waitFor(() => {
      expect(screen.getByText(/EMR to NID \(To NID\)/i)).toBeInTheDocument();
    });
    expect(screen.getByText(/To NCF/i)).toBeInTheDocument();

    fireEvent.click(screen.getByText(/EMR to NID \(To NID\)/i));
    fireEvent.click(screen.getByRole('button', { name: /Add Schedule/i }));

    await waitFor(() => {
      expect(postedBodies.some((p) => p._endpoint === 'interop_schedule')).toBe(true);
    });
    const schedReq = postedBodies.find((p) => p._endpoint === 'interop_schedule');
    expect(schedReq.system).toBe('o3');
    expect(schedReq.visit_type_name).toBe('NICU');
    expect(schedReq.facility_code).toBe('ADMT');
    expect(schedReq.neonatal_target).toBe('nid');
  });

  it('ConfirmDialog allows local confirmations without targetSystem while still blocking unconfigured external targets', async () => {
    const onConfirmLocal = vi.fn();
    const { rerender } = render(
      <ConfirmDialog
        isOpen
        onClose={() => {}}
        onConfirm={onConfirmLocal}
        title="Delete Local Schedule"
        message="Remove this schedule?"
        confirmLabel="Delete"
        variant="danger"
      />
    );

    const localBtn = screen.getByRole('button', { name: 'Delete' });
    expect(localBtn).not.toBeDisabled();
    expect(screen.queryByText(/Write Action Blocked/i)).not.toBeInTheDocument();
    fireEvent.click(localBtn);
    expect(onConfirmLocal).toHaveBeenCalledTimes(1);

    // When targetSystem IS provided and unconfigured, ConfirmDialog must still guard real external writes
    rerender(
      <ConfirmDialog
        isOpen
        onClose={() => {}}
        onConfirm={() => {}}
        targetSystem="dhis2_online"
        title="Push Live Data"
        message="Write to DHIS2?"
        confirmLabel="Push"
      />
    );

    await waitFor(() => {
      expect(screen.getByText(/Write Action Blocked/i)).toBeInTheDocument();
    });
    expect(screen.getByRole('button', { name: 'Push' })).toBeDisabled();
  });

  it('tucks field descriptions into clickable/hoverable (i) icons across FormField, Checkbox, OptionCard, Switch, and DirectoryPicker', () => {
    render(
      <div>
        <FormField id="ff-1" label="Program" hint="Hidden until (i) is clicked or hovered">
          <input id="ff-1" />
        </FormField>
        <Checkbox
          id="cb-1"
          label="Auto Retry"
          description="Retries transient network timeouts"
          checked={false}
          onChange={() => {}}
        />
        <OptionCard
          id="oc-1"
          title="Emit FHIR Bundle"
          description="Builds HL7 FHIR R4 bundle"
          checked={false}
          onChange={() => {}}
        />
        <Switch
          id="sw-1"
          label="Verbose Logs"
          helperText="Streams detailed trace lines"
          checked={false}
          onChange={() => {}}
        />
        <DirectoryPicker
          label="Output Folder"
          value="/data/exports"
          onChange={() => {}}
          helperText="Folder where exports are saved"
        />
      </div>
    );

    // None of the long descriptions should clutter the page inline by default
    expect(screen.queryByText('Hidden until (i) is clicked or hovered')).not.toBeInTheDocument();
    expect(screen.queryByText('Retries transient network timeouts')).not.toBeInTheDocument();
    expect(screen.queryByText('Builds HL7 FHIR R4 bundle')).not.toBeInTheDocument();
    expect(screen.queryByText('Streams detailed trace lines')).not.toBeInTheDocument();
    expect(screen.queryByText('Folder where exports are saved')).not.toBeInTheDocument();

    // Every control has a clickable (i) info button that toggles its description popover
    const infoButtons = screen.getAllByRole('button', { name: 'Field description' });
    expect(infoButtons).toHaveLength(5);

    fireEvent.click(infoButtons[0]);
    expect(screen.getByRole('tooltip')).toHaveTextContent('Hidden until (i) is clicked or hovered');
    // Click again to close
    fireEvent.click(infoButtons[0]);
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument();

    // Click OptionCard (i) icon to inspect its description
    fireEvent.click(infoButtons[2]);
    expect(screen.getByRole('tooltip')).toHaveTextContent('Builds HL7 FHIR R4 bundle');
    // Escape closes pinned popover
    fireEvent.keyDown(document, { key: 'Escape' });
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument();
  });

  it('allows any directory on Linux server or remote Windows computer and supports creating new folders in Browse modal', async () => {
    // 1) Cross-platform path validator accepts Linux, macOS, Windows drives, UNC shares, ~/..., and quoted paths
    expect(validateHostDirectoryPath('/mnt/external_hdd/emr-backups', { os: 'linux' }).valid).toBe(true);
    expect(validateHostDirectoryPath('~/Desktop/emr-backups', { os: 'linux' }).valid).toBe(true);
    expect(validateHostDirectoryPath('D:\\Hospital_Backups\\OpenMRS', { os: 'windows' }).valid).toBe(true);
    expect(validateHostDirectoryPath('"C:\\Users\\DataManager\\Backups"', { os: 'windows' }).normalized).toBe(
      'C:\\Users\\DataManager\\Backups'
    );
    expect(validateHostDirectoryPath('\\\\NAS01\\HospitalBackups', { os: 'windows' }).valid).toBe(true);
    expect(validateHostDirectoryPath('[Local Folder] Leku', { os: 'linux' }).valid).toBe(false);

    // 2) When IMNID Hub runs on a remote Windows computer, DbBackupPage auto-uses Windows default and accepts D:\...
    mockStatusOverride = {
      ...MOCK_STATUS,
      host_info: {
        os: 'windows',
        os_label: 'Windows',
        is_windows: true,
        hostname: 'DATA-MGR-PC',
        default_backup_dir: 'C:\\Users\\DataMgr\\IMNID-Backups',
        presets: [
          { label: 'IMNID-Backups', path: 'C:\\Users\\DataMgr\\IMNID-Backups' },
          { label: 'Desktop', path: 'C:\\Users\\DataMgr\\Desktop' },
        ],
      },
    };

    const { unmount } = render(
      <MemoryRouter initialEntries={['/server-management/db-backup']}>
        <DbBackupPage />
      </MemoryRouter>
    );

    const dirInput = screen.getByLabelText(/Backup Folder/i);
    await waitFor(() => {
      expect(dirInput.value).toBe('C:\\Users\\DataMgr\\IMNID-Backups');
    });
    expect(screen.getByText(/Host: DATA-MGR-PC \(Windows\)/i)).toBeInTheDocument();

    fireEvent.change(dirInput, { target: { value: 'D:\\EMR_Backups\\OpenMRS' } });
    fireEvent.click(screen.getByRole('button', { name: /Save Automatic Schedule/i }));

    await waitFor(() => {
      expect(postedBodies.length).toBe(1);
    });
    expect(postedBodies[0].output_dir).toBe('D:\\EMR_Backups\\OpenMRS');
    unmount();

    // 3) On a headless Linux server, clicking "Browse Local..." falls back seamlessly to HostFolderBrowserModal with New Folder creation
    mockStatusOverride = null;
    render(
      <MemoryRouter initialEntries={['/server-management/db-backup']}>
        <DbBackupPage />
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getByRole('button', { name: /Browse Local/i })).toBeInTheDocument();
    });

    // Verify upgraded AdvancedOptionsPanel is unmistakable with visible Customize Options CTA
    const customizeBtn = screen.getByRole('button', { name: /Customize Options/i });
    expect(customizeBtn).toBeInTheDocument();
    fireEvent.click(customizeBtn);
    expect(screen.getByLabelText(/DB Container Name/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /Browse Local/i }));

    const dialog = await screen.findByRole('dialog');
    await waitFor(() => {
      expect(within(dialog).getByText('hospital_dumps')).toBeInTheDocument();
    });

    fireEvent.click(within(dialog).getByRole('button', { name: /New Folder/i }));
    const newFolderInput = within(dialog).getByLabelText(/New folder name/i);
    fireEvent.change(newFolderInput, { target: { value: 'nightly_sql' } });
    fireEvent.click(within(dialog).getByRole('button', { name: /^Create$/i }));

    await waitFor(() => {
      expect(mockMkdirBodies.length).toBe(1);
    });
    expect(mockMkdirBodies[0].path).toBe('/mnt/usb/nightly_sql');
  });

  it('displays live output JobPanel on uploaded Bahmni restore and hides checkpoint resume on failed DB restore jobs', async () => {
    const origEventSource = globalThis.EventSource;
    const listeners = {};
    const mockEsInstance = {
      addEventListener: vi.fn((ev, cb) => {
        listeners[ev] = cb;
      }),
      close: vi.fn(),
      onmessage: null,
      onerror: null,
    };
    globalThis.EventSource = vi.fn(function MockES() {
      return mockEsInstance;
    });

    const prevFetch = globalThis.fetch;
    globalThis.fetch = vi.fn(async (url, opts = {}) => {
      const u = String(url);
      if (u.includes('/api/server-management/backups/upload') && opts.method === 'POST') {
        return {
          ok: true,
          json: async () => ({
            filename: 'upload-abc12345-bahmni.sql.gz',
            original_filename: 'bahmni.sql.gz',
            size_bytes: 2048,
            size_human: '2.0 KB',
            file_format: 'sql.gz',
            detail: 'Verified valid SQL.GZ dump (2.0 KB).',
          }),
        };
      }
      if (u.includes('/api/jobs/restore_job_1') && !u.includes('/stream') && !u.includes('/logs')) {
        return {
          ok: true,
          json: async () => ({
            id: 'restore_job_1',
            module: 'server_management',
            action: 'bahmni_db_restore',
            status: 'failed',
            progress: 12,
            message: 'Bahmni database restore failed: SSH connection timed out',
            errors: ['Bahmni database restore failed: SSH connection timed out'],
            can_resume: false,
            checkpoint_summary: null,
          }),
        };
      }
      if (u.includes('/api/jobs/restore_job_1/logs')) {
        return {
          ok: true,
          text: async () => 'Started job restore_job_1 (server_management: bahmni_db_restore)\nStarting Bahmni Database RESTORE\n',
        };
      }
      return prevFetch(url, opts);
    });

    try {
      const { unmount } = render(
        <MemoryRouter initialEntries={['/server-management/db-restore']}>
          <DbRestorePage />
        </MemoryRouter>
      );

      fireEvent.change(screen.getByLabelText(/Target EMR System/i), { target: { value: 'bahmni' } });

      // Switch to Uploaded .sql / .sql.gz source mode & upload dump
      const sourceSelect = screen.getByLabelText(/Backup Source/i);
      fireEvent.change(sourceSelect, { target: { value: 'uploaded' } });

      const fileInput = document.querySelector('input[type="file"]');
      expect(fileInput).toBeTruthy();
      const testFile = new File(['-- MariaDB dump'], 'bahmni.sql.gz', { type: 'application/gzip' });
      fireEvent.change(fileInput, { target: { files: [testFile] } });

      await waitFor(() => {
        expect(screen.getByText(/Validated & Ready/i)).toBeInTheDocument();
        expect(screen.getAllByText('bahmni.sql.gz').length).toBeGreaterThan(0);
      });

      const confirmInput = screen.getByLabelText(/Type "RESTORE" to unlock/i);
      fireEvent.change(confirmInput, { target: { value: 'RESTORE' } });
      fireEvent.click(screen.getByRole('button', { name: /Restore Database Now/i }));

      await waitFor(() => {
        const restoreCall = postedBodies.find((p) => p._endpoint === 'restore');
        expect(restoreCall).toBeTruthy();
        expect(restoreCall.source_type).toBe('uploaded');
        expect(restoreCall.filename).toBe('upload-abc12345-bahmni.sql.gz');
      });

      // Live Output Stream JobPanel mounts below the restore form/button and subscribes via SSE
      await waitFor(() => {
        expect(screen.getByRole('heading', { name: 'Bahmni Database Restore' })).toBeInTheDocument();
        expect(screen.getByText('#restore_job_1')).toBeInTheDocument();
        expect(screen.getByText(/Live Output Stream/i)).toBeInTheDocument();
      });
      const restoreBtn = screen.getByRole('button', { name: /Restore Database Now/i });
      const liveHeading = screen.getByRole('heading', { name: 'Bahmni Database Restore' });
      expect(
        restoreBtn.compareDocumentPosition(liveHeading) & Node.DOCUMENT_POSITION_FOLLOWING
      ).toBeTruthy();

      // Emit a log & terminal failed status over SSE -> must show failure WITHOUT Resume from Checkpoint
      if (listeners.log) {
        listeners.log({ data: JSON.stringify({ line: 'Verifying live Bahmni database target...' }) });
      }
      if (listeners.status) {
        listeners.status({
          data: JSON.stringify({
            status: 'failed',
            progress: 12,
            message: 'Bahmni database restore failed: SSH connection timed out',
            can_resume: false,
          }),
        });
      }

      await waitFor(() => {
        expect(screen.getByText(/Job Execution Failed/i)).toBeInTheDocument();
      });
      expect(screen.queryByRole('button', { name: /Resume from Checkpoint/i })).not.toBeInTheDocument();
      expect(screen.queryByText(/Resume from checkpoint available/i)).not.toBeInTheDocument();
      unmount();

      // Standalone JobPanel with allowResume={false} must never expose Resume even if can_resume is omitted
      render(
        <JobPanel
          jobId="db00fa96"
          allowResume={false}
          jobState={{ status: 'failed', progress: 12, message: '' }}
          isStreaming={false}
        />
      );
      expect(screen.getByText(/Job Execution Failed/i)).toBeInTheDocument();
      expect(screen.getByText(/Review the live output logs below for details/i)).toBeInTheDocument();
      expect(screen.queryByRole('button', { name: /Resume from Checkpoint/i })).not.toBeInTheDocument();
    } finally {
      globalThis.EventSource = origEventSource;
      globalThis.fetch = prevFetch;
    }
  });
});
