import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { ToastProvider } from '../ui';
import FormDesignerPage from '../pages/concepts/FormDesignerPage';

vi.mock('../context/AuthContext', () => ({
  useAuth: () => ({
    authHeader: () => ({ Authorization: 'Bearer test' }),
    isViewer: false,
    user: { username: 'admin', role: 'admin' },
  }),
}));

describe('FormDesignerPage', () => {
  beforeEach(() => {
    global.fetch = vi.fn(async (url) => {
      if (String(url).includes('/designer/forms')) {
        return {
          ok: true,
          json: async () => ({
            platform: 'o3',
            forms: [{ uuid: 'f-1', name: 'Delivery summary', published: true, formType: 'o3_schema' }],
            encounterTypes: [{ uuid: 'et-1', name: 'Consultation' }],
          }),
        };
      }
      if (String(url).includes('/designer/load')) {
        return {
          ok: true,
          json: async () => ({
            source: 'clob:1',
            warnings: [],
            model: {
              platform: 'o3',
              formUuid: 'f-1',
              formName: 'Delivery summary',
              version: '1.0',
              published: true,
              encounterTypeUuid: 'et-1',
              pages: [
                {
                  id: 'p0',
                  label: 'Main',
                  sections: [
                    {
                      id: 's0',
                      label: 'Delivery',
                      isExpanded: true,
                      fields: [
                        {
                          id: 'mode',
                          label: 'Mode of delivery',
                          conceptUuid: 'c-mode',
                          conceptName: 'Mode of delivery',
                          datatype: 'Coded',
                          answers: [{ uuid: 'a-cs', label: 'CS' }],
                          behaviors: { rendering: 'select', required: true, dropdown: true },
                          rules: { hideWhenExpression: '', disableWhenExpression: '', calculateExpression: '', requiredExpression: '', validators: [] },
                          children: [],
                        },
                      ],
                    },
                  ],
                },
              ],
              bahmniRules: [],
            },
          }),
        };
      }
      return { ok: true, json: async () => ({}) };
    });
  });

  it('loads an existing O3 form and switches field behavior and platform to Bahmni', async () => {
    render(
      <ToastProvider>
        <MemoryRouter>
          <FormDesignerPage />
        </MemoryRouter>
      </ToastProvider>
    );

    fireEvent.click(screen.getByRole('button', { name: /Fetch Forms/i }));
    await waitFor(() => expect(screen.getByText(/Delivery summary/)).toBeInTheDocument());

    fireEvent.change(screen.getByDisplayValue(/Select existing form/i), { target: { value: 'f-1' } });
    fireEvent.click(screen.getByRole('button', { name: 'Load Form' }));
    await waitFor(() => expect(screen.getByText('Mode of delivery')).toBeInTheDocument());
    expect(screen.getByLabelText(/Mandatory \(Required\)/i)).toBeChecked();

    // OpenMRS 3 displays Pages -> Sections -> Questions
    expect(screen.getByRole('button', { name: /\+ Page/i })).toBeInTheDocument();
    expect(screen.getByText('Page 1')).toBeInTheDocument();

    // Switch to Rules tab and verify visual builder renders
    fireEvent.click(screen.getByRole('button', { name: /Rules & Skip Logic/i }));
    expect(screen.getByText(/Visual Condition Builder/i)).toBeInTheDocument();

    // Switch platform to Bahmni Legacy 2.1: NO pages, Bahmni section structure & skip rule builder
    fireEvent.click(screen.getByRole('button', { name: /Bahmni Legacy 2.1/i }));
    expect(screen.queryByRole('button', { name: /\+ Page/i })).not.toBeInTheDocument();
    expect(screen.getByText(/No Pages/i)).toBeInTheDocument();
    expect(screen.getByText(/Add Skip Pattern \/ Validation Rule \(formConditions\.js\)/i)).toBeInTheDocument();
  });

  it('filters field behaviors by selected field datatype (no dropdown/multi-select on Numeric)', async () => {
    global.fetch = vi.fn(async (url) => {
      if (String(url).includes('/designer/forms')) {
        return {
          ok: true,
          json: async () => ({
            platform: 'bahmni',
            forms: [{ uuid: 't-1', name: 'Vitals', published: true, formType: 'obs_template' }],
            encounterTypes: [],
          }),
        };
      }
      if (String(url).includes('/designer/load')) {
        return {
          ok: true,
          json: async () => ({
            source: 'rest',
            warnings: [],
            model: {
              platform: 'bahmni',
              formUuid: 't-1',
              formName: 'Vitals',
              version: '1.0',
              published: true,
              formType: 'obs_template',
              pages: [
                {
                  id: 'p0',
                  label: 'Vitals',
                  sections: [
                    {
                      id: 's0',
                      label: 'Vitals Section',
                      conceptName: 'Vitals Section',
                      behaviors: { allowAddMore: false },
                      isExpanded: true,
                      fields: [
                        {
                          id: 'temp',
                          label: 'Temperature',
                          conceptUuid: 'c-temp',
                          conceptName: 'Temperature',
                          datatype: 'Numeric',
                          answers: [],
                          behaviors: { rendering: 'number', required: false, stepper: false },
                          rules: {},
                          children: [],
                        },
                      ],
                    },
                  ],
                },
              ],
              bahmniRules: [],
            },
          }),
        };
      }
      return { ok: true, json: async () => ({}) };
    });

    render(
      <ToastProvider>
        <MemoryRouter>
          <FormDesignerPage />
        </MemoryRouter>
      </ToastProvider>
    );

    // Lock toggles stay hidden until a form is loaded (or has fields)
    expect(screen.queryByText(/Make Entire Form Read-Only/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/Lock Editing After Specified Time/i)).not.toBeInTheDocument();
    expect(screen.getByText(/Load a form \(or add fields to a new form\) to configure/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /Bahmni Legacy 2.1/i }));
    fireEvent.click(screen.getByRole('button', { name: /Fetch Forms/i }));
    await waitFor(() => expect(screen.getByText(/Vitals/)).toBeInTheDocument());
    fireEvent.change(screen.getByDisplayValue(/Select existing form/i), { target: { value: 't-1' } });
    fireEvent.click(screen.getByRole('button', { name: 'Load Form' }));
    await waitFor(() => expect(screen.getByText('Temperature')).toBeInTheDocument());

    // Numeric field shows Stepper & Mandatory, NOT Dropdown / Multi-Select / Button Select
    expect(screen.getByLabelText(/Numeric Stepper/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/Mandatory \(required\)/i)).toBeInTheDocument();
    expect(screen.queryByLabelText(/^Dropdown$/i)).not.toBeInTheDocument();
    expect(screen.queryByLabelText(/^Multi-Select$/i)).not.toBeInTheDocument();
    expect(screen.queryByLabelText(/^Button Select$/i)).not.toBeInTheDocument();
  });

  it('evaluates live Bahmni skip rules, stepper, and mandatory validation in InteractiveFormPreview', async () => {
    const { default: InteractiveFormPreview } = await import('../pages/concepts/InteractiveFormPreview');
    const model = {
      formName: 'Delivery Preview',
      pages: [
        {
          id: 'p0',
          label: 'Delivery',
          sections: [
            {
              id: 's0',
              label: 'Delivery Details',
              behaviors: { allowAddMore: true },
              fields: [
                {
                  id: 'mode',
                  label: 'Mode of delivery',
                  conceptName: 'Mode of delivery',
                  datatype: 'Coded',
                  answers: [{ uuid: 'a1', label: 'SVD' }, { uuid: 'a2', label: 'CS' }],
                  behaviors: { dropdown: true, required: true },
                },
                {
                  id: 'indication',
                  label: 'CS Indication',
                  conceptName: 'CS Indication',
                  datatype: 'Text',
                  answers: [],
                  behaviors: {},
                },
                {
                  id: 'temp',
                  label: 'Temperature',
                  conceptName: 'Temperature',
                  datatype: 'Numeric',
                  answers: [],
                  behaviors: { stepper: true, units: 'C' },
                },
              ],
            },
          ],
        },
      ],
      bahmniRules: [
        {
          id: 'r1',
          combinator: 'AND',
          conditions: [{ sourceConceptName: 'Mode of delivery', operator: 'equals', value: 'CS' }],
          action: 'show',
          targetConceptNames: ['CS Indication'],
        },
      ],
    };

    render(<InteractiveFormPreview model={model} platform="bahmni" />);
    // CS Indication hidden initially by skip rule
    expect(screen.queryByText('CS Indication')).not.toBeInTheDocument();
    expect(screen.getByText(/1 hidden by rule/i)).toBeInTheDocument();

    // Selecting CS reveals CS Indication live
    fireEvent.change(screen.getByRole('combobox'), { target: { value: 'CS' } });
    expect(screen.getByText('CS Indication')).toBeInTheDocument();

    // Clicking '+' stepper increments numeric value
    fireEvent.click(screen.getByRole('button', { name: '+' }));
    expect(screen.getByRole('spinbutton')).toHaveValue(1);

    // Mandatory test validation passes once Mode of delivery is selected
    fireEvent.click(screen.getByRole('button', { name: 'Test Validation' }));
    expect(screen.getByText(/Mandatory OK/i)).toBeInTheDocument();
  });

  it('displays existing form read-only & hospital time-lock rules and allows undoing both', async () => {
    global.fetch = vi.fn(async (url) => {
      if (String(url).includes('/designer/forms')) {
        return {
          ok: true,
          json: async () => ({
            platform: 'bahmni',
            forms: [{ uuid: 'anc-1', name: 'ANC Form', published: true, formType: 'obs_template' }],
            encounterTypes: [],
          }),
        };
      }
      if (String(url).includes('/designer/load')) {
        return {
          ok: true,
          json: async () => ({
            source: 'ssh+rest',
            warnings: [],
            model: {
              platform: 'bahmni',
              formUuid: 'anc-1',
              formName: 'ANC Form',
              version: '1.0',
              published: true,
              formType: 'obs_template',
              pages: [
                {
                  id: 'p0',
                  label: 'ANC Form',
                  sections: [
                    {
                      id: 's0',
                      label: 'General',
                      fields: [
                        {
                          id: 'bp',
                          label: 'Systolic BP',
                          conceptName: 'Systolic BP',
                          datatype: 'Numeric',
                          answers: [],
                          behaviors: { rendering: 'number' },
                          rules: {},
                          children: [],
                        },
                      ],
                    },
                  ],
                },
              ],
              bahmniRules: [],
              formLock: {
                readonly: true,
                readonlyInitial: true,
                readonlyFoundIn: ['formConditions.js', 'customControl.js'],
                readonlySource: 'imnid',
                lockAfterHoursEnabled: true,
                lockAfterHours: 24,
                lockAfterHoursInitial: true,
                lockAfterHoursSource: 'hospital',
                lockAfterHoursKey: 'ANC Form',
                lockAfterHoursRaw: '24',
              },
            },
          }),
        };
      }
      return { ok: true, json: async () => ({}) };
    });

    render(
      <ToastProvider>
        <MemoryRouter>
          <FormDesignerPage />
        </MemoryRouter>
      </ToastProvider>
    );

    // Lock toggles stay hidden until a form is loaded (or has fields)
    expect(screen.queryByText(/Make Entire Form Read-Only/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/Lock Editing After Specified Time/i)).not.toBeInTheDocument();
    expect(screen.getByText(/Load a form \(or add fields to a new form\) to configure/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /Bahmni Legacy 2.1/i }));
    fireEvent.click(screen.getByRole('button', { name: /Fetch Forms/i }));
    await waitFor(() => expect(screen.getByText(/ANC Form/)).toBeInTheDocument());
    fireEvent.change(screen.getByDisplayValue(/Select existing form/i), { target: { value: 'anc-1' } });
    fireEvent.click(screen.getByRole('button', { name: 'Load Form' }));
    await waitFor(() => expect(screen.getByText(/Locked \(Read-Only\)/i)).toBeInTheDocument());
    expect(screen.getByText(/^Hospital LOCK_AFTER_HOURS$/i)).toBeInTheDocument();

    // Live Preview reflects active read-only and edit-lock badges
    fireEvent.click(screen.getByRole('button', { name: /Live Preview/i }));
    expect(screen.getByText(/Read-Only Form/i)).toBeInTheDocument();
    expect(screen.getByText(/Edit lock after 24h/i)).toBeInTheDocument();

    // Undo both locks -> badges flip to Will Unlock / Will Remove on Apply
    fireEvent.click(screen.getByRole('button', { name: /Undo Read-Only/i }));
    fireEvent.click(screen.getByRole('button', { name: /Undo Time Lock/i }));
    expect(screen.getByText(/Will Unlock on Apply/i)).toBeInTheDocument();
    expect(screen.getByText(/Will Remove on Apply/i)).toBeInTheDocument();
  });
});
