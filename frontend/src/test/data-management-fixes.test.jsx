import React from 'react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, fireEvent, waitFor, act } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import AnalysisExportPage from '../pages/data-management/AnalysisExportPage';
import MotherNeonateLinkerPage from '../pages/data-management/MotherNeonateLinkerPage';
import NcfNidSyncPage from '../pages/data-management/NcfNidSyncPage';

const STABLE_AUTH_HEADER = () => ({ Authorization: 'Bearer test-token' });
const mockShowToast = vi.fn();
const STABLE_TOAST = {
  showToast: mockShowToast,
  error: mockShowToast,
  success: mockShowToast,
  warning: mockShowToast,
  info: mockShowToast,
};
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
  useToast: () => STABLE_TOAST,
}));

vi.mock('../context/I18nContext', () => ({
  useI18n: () => ({
    t: STABLE_T,
    locale: 'en',
  }),
}));

class MockEventSource {
  static last = null;
  constructor() {
    this.listeners = {};
    this.close = vi.fn();
    MockEventSource.last = this;
  }
  addEventListener(name, cb) {
    this.listeners[name] = cb;
  }
  emit(name, payload) {
    if (this.listeners[name]) {
      this.listeners[name]({ data: JSON.stringify(payload) });
    }
  }
}

describe('Data Management Bug Fixes (Analytics Export, Linker, NCF-NID Offline)', () => {
  const origES = globalThis.EventSource;
  const origFetch = globalThis.fetch;

  beforeEach(() => {
    mockShowToast.mockClear();
    MockEventSource.last = null;
    globalThis.EventSource = MockEventSource;
  });

  afterEach(() => {
    globalThis.EventSource = origES;
    globalThis.fetch = origFetch;
  });

  it('AnalysisExportPage does not auto-download to Downloads folder when a directory path is selected', async () => {
    const requestedUrls = [];
    globalThis.fetch = vi.fn(async (url, opts = {}) => {
      const u = String(url);
      requestedUrls.push(u);
      if (u.includes('/api/settings/connections')) {
        return {
          ok: true,
          json: async () => [
            { system: 'dhis2_offline', effective_url: 'http://localhost:8080', source: 'env' },
          ],
        };
      }
      if (u.includes('/api/data-management/dhis2/org-units')) {
        return { ok: true, json: async () => ({ ok: true, org_units: [{ id: 'ou1', name: 'Adama Hospital' }] }) };
      }
      if (u.includes('/api/data-management/dhis2/programs')) {
        return { ok: true, json: async () => ({ ok: true, programs: [{ id: 'pLk3Ht2XMKl', name: 'NID' }] }) };
      }
      if (u.includes('/api/data-management/analysis-export/run') && opts.method === 'POST') {
        return { ok: true, json: async () => ({ job_id: 'an_job_1' }) };
      }
      if (u.includes('/api/jobs/an_job_1') && !u.includes('/logs')) {
        return {
          ok: true,
          json: async () => ({
            id: 'an_job_1',
            status: 'completed',
            progress: 100,
            result_file: 'analysis_export.csv',
            artifacts: { output_file: 'analysis_export.csv' },
          }),
        };
      }
      return { ok: true, text: async () => '', json: async () => ({}) };
    });

    render(
      <MemoryRouter initialEntries={['/data-management/analysis-export']}>
        <AnalysisExportPage />
      </MemoryRouter>
    );

    fireEvent.click(screen.getByRole('button', { name: /Offline DHIS2/i }));
    await waitFor(() => {
      expect(screen.getByDisplayValue(/NID \(pLk3Ht2XMKl\)/i)).toBeInTheDocument();
    });

    const dirInput = screen.getByDisplayValue('/data/exports');
    fireEvent.change(dirInput, { target: { value: '/home/kbrom/Exports' } });
    fireEvent.click(screen.getByRole('button', { name: /Start Analytical Export/i }));

    await waitFor(() => {
      expect(MockEventSource.last).not.toBeNull();
    });
    act(() => {
      MockEventSource.last.emit('status', {
        status: 'completed',
        progress: 100,
        result_file: 'analysis_export.csv',
        artifacts: { output_file: 'analysis_export.csv' },
      });
    });

    await waitFor(() => {
      expect(requestedUrls.some((u) => u.includes('/api/jobs/an_job_1'))).toBe(true);
    });
    // Must NOT auto-fetch /download into browser Downloads folder!
    expect(requestedUrls.some((u) => u.includes('/api/data-management/download/'))).toBe(false);
  });

  it('MotherNeonateLinkerPage calls /mother-neonate-linker/meta, sends valid run payload, and ignores unreachable offline DHIS2 silently', async () => {
    const calls = [];
    globalThis.fetch = vi.fn(async (url, opts = {}) => {
      const u = String(url);
      calls.push({ u, body: opts.body ? JSON.parse(opts.body) : null });
      if (u.includes('/api/settings/connections')) {
        return {
          ok: true,
          json: async () => [
            { system: 'dhis2_offline', effective_url: 'http://localhost:8080', source: 'env' },
            { system: 'dhis2_online', effective_url: 'https://imnid.online/dhis', source: 'vault' },
          ],
        };
      }
      if (u.includes('/api/data-management/mother-neonate-linker/meta')) {
        const body = JSON.parse(opts.body);
        if (body.system === 'dhis2_offline') {
          return {
            ok: true,
            json: async () => ({
              status: 'unreachable',
              ok: false,
              unreachable: true,
              error: 'Offline DHIS2 is not reachable.',
              org_units: [],
              relationship_types: [],
            }),
          };
        }
        return {
          ok: true,
          json: async () => ({
            status: 'success',
            ok: true,
            user: 'admin',
            server: 'https://imnid.online/dhis',
            org_units: [{ id: 'ou_adama', name: 'Adama Hospital', display: 'Adama Hospital (Oromia)' }],
            relationship_types: [{ id: 'Mym9LgC6uWZ', name: 'Mother - Neonate' }],
          }),
        };
      }
      if (u.includes('/api/data-management/mother-neonate-linker/dry-run')) {
        return { ok: true, json: async () => ({ job_id: 'lnk_1' }) };
      }
      return { ok: true, text: async () => '', json: async () => ({}) };
    });

    render(
      <MemoryRouter initialEntries={['/data-management/mother-neonate-linker']}>
        <MotherNeonateLinkerPage />
      </MemoryRouter>
    );

    // 1. Offline DHIS2 not started -> NO toast error, NO red error banner, facilities stay empty
    fireEvent.click(screen.getByRole('button', { name: /Offline DHIS2/i }));
    await waitFor(() => {
      expect(calls.some((c) => c.u.includes('/api/data-management/mother-neonate-linker/meta'))).toBe(true);
    });
    expect(calls.some((c) => c.u.includes('/mother-neonate/metadata'))).toBe(false);
    expect(mockShowToast).not.toHaveBeenCalled();
    expect(screen.queryByText(/Failed to fetch DHIS2 metadata/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/not reachable/i)).not.toBeInTheDocument();

    // 2. Online DHIS2 -> loads metadata cleanly and sends org_unit_name + rel_type_id on Dry-Run
    fireEvent.click(screen.getByRole('button', { name: /Online DHIS2/i }));
    await waitFor(() => {
      expect(screen.getByText(/Connected as/i)).toBeInTheDocument();
    });
    fireEvent.change(screen.getByLabelText(/Target Facility/i), { target: { value: 'ou_adama' } });
    fireEvent.click(screen.getByRole('button', { name: /Preview Matches/i }));

    await waitFor(() => {
      expect(calls.some((c) => c.u.includes('/api/data-management/mother-neonate-linker/dry-run'))).toBe(true);
    });
    const dryBody = calls.find((c) => c.u.includes('/mother-neonate-linker/dry-run')).body;
    expect(dryBody.org_unit_id).toBe('ou_adama');
    expect(dryBody.org_unit_name).toBe('Adama Hospital');
    expect(dryBody.rel_type_id).toBe('Mym9LgC6uWZ');
  });

  it('NcfNidSyncPage suppresses connection-refused errors when Offline DHIS2 is not started', async () => {
    globalThis.fetch = vi.fn(async (url) => {
      const u = String(url);
      if (u.includes('/api/settings/connections')) {
        return {
          ok: true,
          json: async () => [
            { system: 'dhis2_offline', effective_url: 'http://localhost:8080', source: 'env' },
          ],
        };
      }
      if (u.includes('/api/data-management/ncf-nid/connect')) {
        return {
          ok: true,
          json: async () => ({
            ok: false,
            unreachable: true,
            error: 'Offline DHIS2 is not reachable.',
            org_units: [],
          }),
        };
      }
      return { ok: true, text: async () => '', json: async () => ({}) };
    });

    render(
      <MemoryRouter initialEntries={['/data-management/ncf-nid-sync']}>
        <NcfNidSyncPage />
      </MemoryRouter>
    );

    fireEvent.click(screen.getByRole('button', { name: /Offline DHIS2/i }));
    await waitFor(() => {
      expect(globalThis.fetch).toHaveBeenCalledWith(
        '/api/data-management/ncf-nid/connect',
        expect.anything()
      );
    });

    expect(mockShowToast).not.toHaveBeenCalled();
    expect(screen.queryByText(/Connection refused/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/not reachable/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/Max retries exceeded/i)).not.toBeInTheDocument();
  });
});
