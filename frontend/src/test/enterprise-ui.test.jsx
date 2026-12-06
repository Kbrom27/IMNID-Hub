import React from 'react';
import { describe, it, expect, vi, afterEach } from 'vitest';
import { render, screen, fireEvent, cleanup } from '@testing-library/react';
import Modal from '../ui/Modal';
import { TrendBarAreaChart, DonutMetricChart, HorizontalBreakdownChart } from '../ui/Charts';
import SearchableFacilitySelect from '../pages/interop/SearchableFacilitySelect';
import { I18nProvider, useI18n } from '../context/I18nContext';

afterEach(() => {
  cleanup();
  localStorage.clear();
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
