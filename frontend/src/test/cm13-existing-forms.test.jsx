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
});
