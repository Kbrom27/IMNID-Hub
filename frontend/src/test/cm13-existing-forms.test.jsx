import React from 'react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import Legacy21ToolsPage from '../pages/concepts/Legacy21ToolsPage';

const STABLE_AUTH_HEADER = () => ({ Authorization: 'Bearer test-token' });
const STABLE_SHOW_TOAST = vi.fn();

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

describe('CM-13 Existing Forms 3-Option Policy', () => {
  let submittedPayloads;
  let origEventSource;

  beforeEach(() => {
    submittedPayloads = [];
    origEventSource = globalThis.EventSource;
    globalThis.EventSource = vi.fn(function MockEventSource() {
      this.addEventListener = vi.fn();
      this.close = vi.fn();
      this.onmessage = null;
      this.onerror = null;
    });
    STABLE_SHOW_TOAST.mockReset();
    globalThis.fetch = vi.fn(async (url, opts = {}) => {
      const u = String(url);
      if (u.includes('/api/concepts/legacy-bulk-import') && opts.method === 'POST') {
        submittedPayloads.push(JSON.parse(opts.body));
        return { ok: true, json: async () => ({ status: 'submitted', job_id: 'cm13_job_1' }) };
      }
      if (u.includes('/api/connections')) {
        return { ok: true, json: async () => ({ connections: [] }) };
      }
      if (u.includes('/api/jobs')) {
        return { ok: true, json: async () => ({ jobs: [] }) };
      }
      return { ok: true, json: async () => ({}) };
    });
  });

  afterEach(() => {
    globalThis.EventSource = origEventSource;
  });

  it('defaults to keep, toggles between Option A (readonly_ui) and Option B (archive_dashboard), and submits exact policy', async () => {
    render(
      <MemoryRouter initialEntries={['/concepts/legacy']}>
        <Legacy21ToolsPage />
      </MemoryRouter>
    );

    fireEvent.click(screen.getByRole('button', { name: /CM-13/i }));

    const keepOpt = screen.getByLabelText(/Do nothing to existing forms/i);
    const roOpt = screen.getByLabelText(/Keep published & lock read-only/i);
    const archOpt = screen.getByLabelText(/Archive & keep history on dashboard/i);

    expect(keepOpt).toBeChecked();
    expect(roOpt).not.toBeChecked();
    expect(archOpt).not.toBeChecked();

    // Provide folder path (using the Folder DirectoryPicker input placeholder '/data/schemas')
    fireEvent.change(screen.getByPlaceholderText('/data/schemas'), {
      target: { value: '/data/uploads/IMNID_Concepts' },
    });

    // Switch to Option A (readonly_ui) and run dry-run
    fireEvent.click(roOpt);
    expect(roOpt).toBeChecked();
    expect(keepOpt).not.toBeChecked();

    fireEvent.click(screen.getByRole('button', { name: /Run Dry-Run|Dry-Run|Execute|Start/i }));
    await waitFor(() => {
      expect(submittedPayloads.length).toBe(1);
    });
    expect(submittedPayloads[0].existing_form_policy).toBe('readonly_ui');
  });

  it('submits archive_dashboard (Option B) when selected', async () => {
    render(
      <MemoryRouter initialEntries={['/concepts/legacy']}>
        <Legacy21ToolsPage />
      </MemoryRouter>
    );

    fireEvent.click(screen.getByRole('button', { name: /CM-13/i }));
    fireEvent.change(screen.getByPlaceholderText('/data/schemas'), {
      target: { value: '/data/uploads/IMNID_Concepts' },
    });

    const archOpt = screen.getByLabelText(/Archive & keep history on dashboard/i);
    fireEvent.click(archOpt);
    expect(archOpt).toBeChecked();

    fireEvent.click(screen.getByRole('button', { name: /Run Dry-Run|Dry-Run|Execute|Start/i }));
    await waitFor(() => {
      expect(submittedPayloads.length).toBe(1);
    });
    expect(submittedPayloads[0].existing_form_policy).toBe('archive_dashboard');
  });

  it('scans exact and suspected similar forms, passes ticked extras to CM-13, and supports apply-only', async () => {
    const applyOnlyPayloads = [];
    globalThis.fetch = vi.fn(async (url, opts = {}) => {
      const u = String(url);
      if (u.includes('/api/concepts/legacy-similar-forms-scan') && opts.method === 'POST') {
        return {
          ok: true,
          json: async () => ({
            incoming_forms: ['Maternal History', 'APH chart'],
            exact_matches: [
              { source: 'obs_templates', name: 'Maternal History', existing_name: 'Maternal History', uuid: 'old-mh', existing_uuid: 'old-mh', imnid_form: 'Maternal History', score: 1, reason: 'Exact name match' },
            ],
            suspected_matches: [
              { source: 'obs_templates', name: 'APH folloup sheet', existing_name: 'APH folloup sheet', uuid: 'old-aph', existing_uuid: 'old-aph', imnid_form: 'APH chart', score: 0.94, reason: 'Same core term(s): aph' },
            ],
            all_existing_forms: [
              { source: 'obs_templates', name: 'Maternal History', uuid: 'old-mh' },
              { source: 'obs_templates', name: 'APH folloup sheet', uuid: 'old-aph' },
            ],
            warnings: [],
          }),
        };
      }
      if (u.includes('/api/concepts/legacy-bulk-import') && opts.method === 'POST') {
        submittedPayloads.push(JSON.parse(opts.body));
        return { ok: true, json: async () => ({ status: 'submitted', job_id: 'cm13_job_2' }) };
      }
      if (u.includes('/api/concepts/legacy-apply-existing-forms') && opts.method === 'POST') {
        applyOnlyPayloads.push(JSON.parse(opts.body));
        return { ok: true, json: async () => ({ status: 'submitted', job_id: 'apply_only_1' }) };
      }
      if (u.includes('/api/connections')) return { ok: true, json: async () => ({ connections: [] }) };
      if (u.includes('/api/jobs')) return { ok: true, json: async () => ({ jobs: [] }) };
      return { ok: true, json: async () => ({}) };
    });

    render(
      <MemoryRouter initialEntries={['/concepts/legacy']}>
        <Legacy21ToolsPage />
      </MemoryRouter>
    );

    fireEvent.click(screen.getByRole('button', { name: /CM-13/i }));
    fireEvent.click(screen.getByLabelText(/Keep published & lock read-only/i));
    fireEvent.click(screen.getByRole('button', { name: /Scan Existing & Similar Forms/i }));

    await waitFor(() => {
      expect(screen.getByText('APH folloup sheet')).toBeInTheDocument();
    });

    const mhBox = screen.getByLabelText(/Maternal History/i);
    const aphBox = screen.getByLabelText(/APH folloup sheet/i);
    expect(mhBox).toBeChecked();
    expect(aphBox).not.toBeChecked();

    // Tick suspected similar form and verify Apply to Selected Only (2)
    fireEvent.click(aphBox);
    expect(aphBox).toBeChecked();

    fireEvent.click(screen.getByRole('button', { name: /Apply to Selected Only \(2\)/i }));
    await waitFor(() => {
      expect(applyOnlyPayloads.length).toBe(1);
    });
    expect(applyOnlyPayloads[0].policy).toBe('readonly_ui');
    expect(applyOnlyPayloads[0].selected_forms.map((f) => f.uuid).sort()).toEqual(['old-aph', 'old-mh']);
  });

  it('CM-21 fetches read-only forms, shows LOCK_AFTER_HOURS notice, and unlocks selected forms', async () => {
    const unlockPayloads = [];
    globalThis.fetch = vi.fn(async (url, opts = {}) => {
      const u = String(url);
      if (u.includes('/api/concepts/legacy-readonly-forms-fetch') && opts.method === 'POST') {
        return {
          ok: true,
          json: async () => ({
            locked_forms: [
              { name: 'Maternal History', uuid: 'old-mh', source: 'obs_templates', replacement: 'Maternal History form', found_in: ['formConditions.js', 'customControl.js'] },
              { name: 'APH folloup sheet', uuid: 'old-aph', source: 'obs_templates', replacement: 'APH chart', found_in: ['formConditions.js'] },
            ],
            count: 2,
            source: 'ssh',
            sources_checked: ['formConditions.js', 'customControl.js'],
            ssh_available: true,
            lock_after_hours_forms: ['ANC Form'],
            warnings: [],
          }),
        };
      }
      if (u.includes('/api/concepts/legacy-unlock-readonly-forms') && opts.method === 'POST') {
        unlockPayloads.push(JSON.parse(opts.body));
        return { ok: true, json: async () => ({ status: 'submitted', job_id: 'cm21_job_1' }) };
      }
      if (u.includes('/api/settings/connections')) return { ok: true, json: async () => [] };
      if (u.includes('/api/jobs')) return { ok: true, json: async () => ({ jobs: [] }) };
      return { ok: true, json: async () => ({}) };
    });

    render(
      <MemoryRouter initialEntries={['/concepts/legacy']}>
        <Legacy21ToolsPage />
      </MemoryRouter>
    );

    fireEvent.click(screen.getByRole('button', { name: /CM-21/i }));
    fireEvent.click(screen.getByRole('button', { name: /Fetch Read-Only Forms/i }));

    await waitFor(() => {
      expect(screen.getByText('Maternal History')).toBeInTheDocument();
      expect(screen.getByText('APH folloup sheet')).toBeInTheDocument();
      expect(screen.getByText(/LOCK_AFTER_HOURS/i)).toBeInTheDocument();
      expect(screen.getByText(/ANC Form/i)).toBeInTheDocument();
    });

    const mhBox = screen.getByLabelText(/Maternal History/i);
    fireEvent.click(mhBox);
    expect(mhBox).toBeChecked();

    fireEvent.click(screen.getByRole('button', { name: /Unlock 1 Form\(s\) & Deploy/i }));
    await waitFor(() => {
      expect(unlockPayloads.length).toBe(1);
    });
    expect(unlockPayloads[0].unlock_all).toBe(false);
    expect(unlockPayloads[0].selected_forms).toEqual([
      { name: 'Maternal History', uuid: 'old-mh', source: 'obs_templates' },
    ]);
  });
});
