import React from 'react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import Openmrs3xToolsPage from '../pages/concepts/Openmrs3xToolsPage';
import { TOOLS_3X } from '../pages/concepts/schemaConstants';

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

describe('CM-19 OpenMRS 3 Careforms Bundle Importer UI', () => {
  let submittedRequests;
  let origEventSource;

  beforeEach(() => {
    submittedRequests = [];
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
      if (u.includes('/api/concepts/upload-folder') && opts.method === 'POST') {
        const fd = opts.body;
        submittedRequests.push({
          _endpoint: 'upload_folder',
          folder_name: fd.get('folder_name'),
          rel_paths: fd.getAll('rel_paths'),
          files_count: fd.getAll('files').length,
        });
        return {
          ok: true,
          json: async () => ({
            status: 'success',
            folder_name: 'Updated_Concepts_and_Schemas',
            folder_path: '/data/uploads/abcd1234_Updated_Concepts_and_Schemas',
            total_files: fd.getAll('files').length,
          }),
        };
      }
      if (u.includes('/api/concepts/careforms-scan') && opts.method === 'POST') {
        return {
          ok: true,
          json: async () => ({
            status: 'success',
            concepts_count: 1277,
            sets_count: 20,
            placeholders_count: 1,
            forms_count: 2,
            forms: [
              {
                key: 'Form Schemas/Maternal Inpatient Data/APH CHART.json',
                name: 'APH CHART',
                uuid: 'fm-aph-1',
                category: 'maternal',
                rel_path: 'Form Schemas/Maternal Inpatient Data/APH CHART.json',
              },
              {
                key: 'Form Schemas/Neonatal Care Form/NICU Admission Careform.json',
                name: 'NICU Admission Careform',
                uuid: 'fm-nicu-1',
                category: 'neonatal',
                rel_path: 'Form Schemas/Neonatal Care Form/NICU Admission Careform.json',
              },
            ],
          }),
        };
      }
      if (u.includes('/api/concepts/careforms-import') && opts.method === 'POST') {
        const body = JSON.parse(opts.body);
        submittedRequests.push(body);
        return { ok: true, json: async () => ({ status: 'submitted', job_id: 'cm19_job_1' }) };
      }
      if (u.includes('/api/concepts/form-update-scan') && opts.method === 'POST') {
        return {
          ok: true,
          json: async () => ({
            status: 'success',
            forms_count: 1,
            forms: [
              {
                name: 'Maternal History',
                uuid: 'fm-mh-1',
                rel_path: 'Maternal History.json',
                questions: 12,
                calculate: 1,
                validators: 1,
                hide: 2,
                total_rules: 4,
              },
            ],
          }),
        };
      }
      if (u.includes('/api/concepts/form-update') && opts.method === 'POST') {
        const body = JSON.parse(opts.body);
        submittedRequests.push({ _endpoint: 'form_update', ...body });
        return { ok: true, json: async () => ({ status: 'submitted', job_id: 'cm20_job_1' }) };
      }
      if (u.includes('/api/connections/status')) {
        return { ok: true, json: async () => ({ openmrs: { configured: true, status: 'connected' } }) };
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

  it('registers CM-19 alongside existing O3 tools and publishes only forms checked in the Publish Checklist', async () => {
    expect(TOOLS_3X.some((t) => t.id === 'cm19_o3_careforms' && t.code === 'CM-19')).toBe(true);
    expect(TOOLS_3X.some((t) => t.id === 'cm18_o3_tabular' && t.code === 'CM-18')).toBe(true);

    render(
      <MemoryRouter initialEntries={['/concepts/3x']}>
        <Openmrs3xToolsPage />
      </MemoryRouter>
    );

    // Select CM-19 tile
    fireEvent.click(screen.getByRole('button', { name: /CM-19/i }));

    // Fill snapshot + Careforms bundle paths
    fireEvent.change(screen.getByPlaceholderText('/data/exports/openmrs_all_concepts.json'), {
      target: { value: '/data/exports/openmrs_all_concepts.json' },
    });
    fireEvent.change(screen.getByPlaceholderText('/home/kbrom/Work/IMNID/Openmrs 03/IMNID Careforms'), {
      target: { value: '/home/kbrom/Work/IMNID/Openmrs 03/IMNID Careforms' },
    });

    // Scan bundle -> Publish Checklist appears with ALL forms unchecked by default
    fireEvent.click(screen.getByRole('button', { name: /Scan Bundle/i }));

    await waitFor(() => {
      expect(screen.getByText('APH CHART')).toBeInTheDocument();
      expect(screen.getByText('NICU Admission Careform')).toBeInTheDocument();
    });
    expect(screen.getByText(/0 \/ 2 selected to publish/i)).toBeInTheDocument();

    // Check Maternal Only -> only APH CHART selected
    fireEvent.click(screen.getByRole('button', { name: /^Maternal Only$/i }));
    expect(screen.getByText(/1 \/ 2 selected to publish/i)).toBeInTheDocument();

    // Verify Duplicate vs Update existing checkbox cards toggle existing_form_policy
    const dupCheckbox = screen.getByLabelText(/Duplicate \(Create copy\)/i);
    const updCheckbox = screen.getByLabelText(/Update existing form/i);
    expect(dupCheckbox).toBeChecked();
    expect(updCheckbox).not.toBeChecked();
    fireEvent.click(updCheckbox);
    expect(updCheckbox).toBeChecked();
    expect(dupCheckbox).not.toBeChecked();

    // Verify Dry-Run submits exact payload with updated policy & only checked form in publish_forms
    fireEvent.click(screen.getByRole('button', { name: /Dry-Run Simulation/i }));

    await waitFor(() => {
      expect(submittedRequests.length).toBe(1);
    });
    expect(submittedRequests[0].apply).toBe(false);
    expect(submittedRequests[0].existing_form_policy).toBe('update_draft');
    expect(submittedRequests[0].publish_forms).toEqual([
      'Form Schemas/Maternal Inpatient Data/APH CHART.json',
    ]);
  });

  it('supports uploading a nested Careforms folder with relative paths and auto-scans it in CM-19', async () => {
    render(
      <MemoryRouter initialEntries={['/concepts/3x']}>
        <Openmrs3xToolsPage />
      </MemoryRouter>
    );

    fireEvent.click(screen.getByRole('button', { name: /CM-19/i }));
    expect(screen.getByRole('button', { name: /Upload Folder\.\.\./i })).toBeInTheDocument();
    expect(screen.getByText(/Drop ZIP or folder here/i)).toBeInTheDocument();

    const folderInput = screen.getByTestId('cm19-bundle-folder-input');
    const f1 = new File(['[]'], 'concepts_import.json', { type: 'application/json' });
    Object.defineProperty(f1, 'webkitRelativePath', {
      value: 'Updated_Concepts_and_Schemas/03 concepts/APH CHART/concepts_import.json',
    });
    const f2 = new File(['{}'], 'APH CHART.json', { type: 'application/json' });
    Object.defineProperty(f2, 'webkitRelativePath', {
      value: 'Updated_Concepts_and_Schemas/IMNID Schemas/APH CHART.json',
    });

    fireEvent.change(folderInput, { target: { files: [f1, f2] } });

    await waitFor(() => {
      expect(submittedRequests.some((r) => r._endpoint === 'upload_folder')).toBe(true);
      expect(screen.getByText('APH CHART')).toBeInTheDocument();
    });

    const uploadReq = submittedRequests.find((r) => r._endpoint === 'upload_folder');
    expect(uploadReq.folder_name).toBe('Updated_Concepts_and_Schemas');
    expect(uploadReq.files_count).toBe(2);
    expect(uploadReq.rel_paths).toEqual([
      'Updated_Concepts_and_Schemas/03 concepts/APH CHART/concepts_import.json',
      'Updated_Concepts_and_Schemas/IMNID Schemas/APH CHART.json',
    ]);
    expect(
      screen.getByDisplayValue('/data/uploads/abcd1234_Updated_Concepts_and_Schemas')
    ).toBeInTheDocument();
  });

  it('registers CM-20 for rules-only form schema updates with zero concept writes and preserves publish state', async () => {
    expect(TOOLS_3X.some((t) => t.id === 'cm20_o3_form_update' && t.code === 'CM-20')).toBe(true);

    render(
      <MemoryRouter initialEntries={['/concepts/3x']}>
        <Openmrs3xToolsPage />
      </MemoryRouter>
    );

    fireEvent.click(screen.getByRole('button', { name: /CM-20/i }));

    fireEvent.change(screen.getByPlaceholderText('/data/uploads/Maternal History.json'), {
      target: { value: '/data/uploads/Maternal History.json' },
    });
    fireEvent.click(screen.getByRole('button', { name: /Scan Schema/i }));

    await waitFor(() => {
      expect(screen.getAllByText('Maternal History').length).toBeGreaterThan(1);
      expect(screen.getByText(/1 calc/i)).toBeInTheDocument();
      expect(screen.getByText(/1 validators/i)).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole('button', { name: /Dry-Run Simulation/i }));

    await waitFor(() => {
      expect(submittedRequests.some((r) => r._endpoint === 'form_update')).toBe(true);
    });
    const req = submittedRequests.find((r) => r._endpoint === 'form_update');
    expect(req.apply).toBe(false);
    expect(req.update_mode).toBe('rules_only');
    expect(req.publish_mode).toBe('preserve');
    expect(req.clear_removed_rules).toBe(false);
  });
});
