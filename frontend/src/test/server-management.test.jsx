import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import DbBackupPage from '../pages/server-management/DbBackupPage';
import ServerManagementIndex from '../pages/server-management/ServerManagementIndex';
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

describe('Server Management 6th Module & OpenMRS 3 DB Backup UI', () => {
  let postedBodies;

  beforeEach(() => {
    postedBodies = [];
    global.fetch = vi.fn(async (url, opts = {}) => {
      const u = String(url);
      if (u.includes('/api/server-management/openmrs/status')) {
        return { ok: true, json: async () => MOCK_STATUS };
      }
      if (u.includes('/api/server-management/backups/files')) {
        return { ok: true, json: async () => MOCK_FILES };
      }
      if (u.includes('/api/server-management/backups/schedules') && (!opts.method || opts.method === 'GET')) {
        return { ok: true, json: async () => ({ schedules: [] }) };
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
      if (u.includes('/api/settings/connections')) {
        return { ok: true, json: async () => [] };
      }
      if (u.includes('/api/jobs')) {
        return { ok: true, json: async () => ({ jobs: [] }) };
      }
      return { ok: true, json: async () => ({}) };
    });
  });

  it('registers server_management in RBAC module catalog and path resolver', () => {
    const mod = MODULE_DEFINITIONS.find((m) => m.key === 'server_management');
    expect(mod).toBeTruthy();
    expect(mod.path).toBe('/server-management');
    expect(getModuleForPath('/server-management')).toBe('server_management');
    expect(getModuleForPath('/server-management/db-backup')).toBe('server_management');
  });

  it('renders ServerManagementIndex with OpenMRS 3 container health and DB Backup tool card', async () => {
    render(
      <MemoryRouter initialEntries={['/server-management']}>
        <ServerManagementIndex />
      </MemoryRouter>
    );

    expect(screen.getByRole('heading', { name: 'Server Management' })).toBeInTheDocument();
    expect(screen.getByText('OpenMRS 3 Database Backup')).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.getByText(/DB Online: openmrs-production-db-1/i)).toBeInTheDocument();
    });
  });

  it('allows choosing .sql.gz or .sql file format and saving an automatic backup schedule', async () => {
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
});
