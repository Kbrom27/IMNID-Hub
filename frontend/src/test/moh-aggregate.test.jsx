import React from 'react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, fireEvent, cleanup, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { ToastProvider } from '../ui/ToastProvider';
import { I18nProvider } from '../context/I18nContext';
import MohAggregatePage from '../pages/hmis/MohAggregatePage';

const { STABLE_AUTH_CONTEXT } = vi.hoisted(() => {
  const stableAuthHeader = () => ({ Authorization: 'Bearer test-token' });
  return {
    STABLE_AUTH_CONTEXT: {
      user: { id: 1, username: 'admin', role: 'admin' },
      token: 'test-token',
      isViewer: false,
      isOperator: true,
      authHeader: stableAuthHeader,
    },
  };
});

vi.mock('../context/AuthContext', () => ({
  useAuth: () => STABLE_AUTH_CONTEXT,
}));

vi.mock('../utils/localFileSystem', () => ({
  getStoredDirectoryHandle: () => null,
  useStoredDirectoryHandle: () => null,
}));

describe('MohAggregatePage Facility Scope Selector', () => {
  const origFetch = globalThis.fetch;
  const origEventSource = globalThis.EventSource;
  let fetchMock;

  beforeEach(() => {
    class MockEventSource {
      addEventListener() {}
      close() {}
    }
    globalThis.EventSource = MockEventSource;

    fetchMock = vi.fn(async (url) => {
      const u = String(url);
      if (u.includes('/api/hmis/connections')) {
        return {
          ok: true,
          json: async () => ({
            dhis2_moh: {
              system: 'dhis2_moh',
              name: 'DHIS2 MOH Central',
              base_url: 'https://dhis.moh.gov.et',
              username: 'Childhealth',
            },
          }),
        };
      }
      if (u.includes('/api/hmis/dhis2/data-elements')) {
        return {
          ok: true,
          json: async () => ({
            data_elements: [{ id: 'lzhOxCHJMOV', name: 'N_NICU_admissions' }],
          }),
        };
      }
      if (u.includes('/api/hmis/mapping-files')) {
        return {
          ok: true,
          json: async () => ({
            mapping_files: [{ filename: 'Maternal aggregate.xlsx', is_default: true }],
          }),
        };
      }
      if (u.includes('/api/hmis/moh-aggregate/run')) {
        return {
          ok: true,
          json: async () => ({ job_id: 'job-moh-1', status: 'submitted' }),
        };
      }
      return { ok: true, json: async () => ({}), text: async () => '' };
    });
    globalThis.fetch = fetchMock;
  });

  afterEach(() => {
    cleanup();
    globalThis.fetch = origFetch;
    globalThis.EventSource = origEventSource;
  });

  const renderPage = () =>
    render(
      <MemoryRouter>
        <I18nProvider>
          <ToastProvider>
            <MohAggregatePage />
          </ToastProvider>
        </I18nProvider>
      </MemoryRouter>
    );

  it('defaults to IMNID Facilities and submits mapping_file with facility_scope="imnid"', async () => {
    renderPage();

    const imnidRadio = screen.getByRole('radio', { name: /IMNID Facilities/i });
    const allRadio = screen.getByRole('radio', { name: /All Facilities/i });
    expect(imnidRadio).toBeChecked();
    expect(allRadio).not.toBeChecked();
    expect(screen.getByText('IMNID Facility Mapping')).toBeInTheDocument();

    const filenameInput = screen.getByDisplayValue('N_NICU_admissions_imnid_only');
    expect(filenameInput).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /Run MOH Analytics Export/i }));

    await waitFor(() => {
      const runCall = fetchMock.mock.calls.find(([u]) => String(u).includes('/api/hmis/moh-aggregate/run'));
      expect(runCall).toBeTruthy();
      const body = JSON.parse(runCall[1].body);
      expect(body.facility_scope).toBe('imnid');
      expect(body.mapping_file).toBe('Maternal aggregate.xlsx');
      expect(body.output_filename).toBe('N_NICU_admissions_imnid_only');
    });
  });

  it('switches to All Facilities, hides facility mapping filter, updates default name, and omits mapping_file', async () => {
    renderPage();

    const allRadio = screen.getByRole('radio', { name: /All Facilities/i });
    fireEvent.click(allRadio);

    expect(allRadio).toBeChecked();
    expect(screen.queryByText('IMNID Facility Mapping')).not.toBeInTheDocument();
    expect(screen.getByDisplayValue('N_NICU_admissions_all_facilities')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /Run MOH Analytics Export/i }));

    await waitFor(() => {
      const runCall = fetchMock.mock.calls.find(([u]) => String(u).includes('/api/hmis/moh-aggregate/run'));
      expect(runCall).toBeTruthy();
      const body = JSON.parse(runCall[1].body);
      expect(body.facility_scope).toBe('all');
      expect(body.mapping_file).toBeUndefined();
      expect(body.output_filename).toBe('N_NICU_admissions_all_facilities');
    });
  });

  it('preserves a custom workbook filename when switching between facility scopes', () => {
    renderPage();

    const filenameInput = screen.getByDisplayValue('N_NICU_admissions_imnid_only');
    fireEvent.change(filenameInput, { target: { value: 'custom_moh_export' } });

    fireEvent.click(screen.getByRole('radio', { name: /All Facilities/i }));
    expect(screen.getByDisplayValue('custom_moh_export')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('radio', { name: /IMNID Facilities/i }));
    expect(screen.getByDisplayValue('custom_moh_export')).toBeInTheDocument();
  });
});
