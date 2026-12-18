import React from 'react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, fireEvent, cleanup } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import UserGuidePage from '../pages/UserGuidePage';
import GuideDrawer from '../components/GuideDrawer';
import Sidebar from '../components/Sidebar';
import Topbar from '../components/Topbar';
import CommandPalette from '../components/CommandPalette';
import { PageHeader } from '../ui';
import { I18nProvider } from '../context/I18nContext';
import { ThemeProvider } from '../context/ThemeContext';
import { NavigationGuardProvider } from '../context/NavigationGuardContext';
import ActiveJobsContext from '../context/ActiveJobsContext';
import {
  GUIDE_MODULES,
  findGuideByRoute,
  getAllGuidePages,
} from '../guide/userGuideData';

const { authState } = vi.hoisted(() => ({
  authState: {
    current: {
      user: { id: 'u1', username: 'admin', role: 'admin', permissions: { dashboard: 'edit' } },
      token: 'test-token',
      isAdmin: true,
      isViewer: false,
      isOperator: true,
      canView: () => true,
      canEdit: () => true,
      authHeader: () => ({ Authorization: 'Bearer test-token' }),
    },
  },
}));

vi.mock('../context/AuthContext', () => ({
  useAuth: () => authState.current,
}));

vi.mock('../context/ConnectionContext', () => ({
  useConnections: () => ({
    summary: { connectedCount: 4, totalCount: 5, overallHealth: 'operational', isInitialLoading: false },
    secondsAgo: 3,
    testSingle: vi.fn(),
    testAll: vi.fn(),
    testingAll: false,
  }),
  ConnectionProvider: ({ children }) => children,
}));

const renderWithProviders = (ui, { route = '/' } = {}) => {
  return render(
    <ThemeProvider>
      <I18nProvider>
        <ActiveJobsContext.Provider
          value={{
            jobs: [],
            runningJobs: [],
            recentResumableJobs: [],
            isTrayOpen: false,
            toggleTray: vi.fn(),
          }}
        >
          <MemoryRouter initialEntries={[route]}>
            <NavigationGuardProvider>{ui}</NavigationGuardProvider>
          </MemoryRouter>
        </ActiveJobsContext.Provider>
      </I18nProvider>
    </ThemeProvider>
  );
};

describe('Integrated User Guide & Field Reference', () => {
  beforeEach(() => {
    window.localStorage.clear();
    authState.current = {
      user: { id: 'u1', username: 'admin', role: 'admin', permissions: { dashboard: 'edit' } },
      token: 'test-token',
      isAdmin: true,
      isViewer: false,
      isOperator: true,
      canView: () => true,
      canEdit: () => true,
      authHeader: () => ({ Authorization: 'Bearer test-token' }),
    };
  });

  afterEach(() => {
    cleanup();
  });

  it('covers all 9 modules with non-empty steps and resolves routes & tab aliases cleanly', () => {
    expect(GUIDE_MODULES.length).toBe(9);
    const allPages = getAllGuidePages();
    expect(allPages.length).toBeGreaterThanOrEqual(30);

    for (const page of allPages) {
      expect(page.title).toBeTruthy();
      expect(page.purpose).toBeTruthy();
      expect(Array.isArray(page.steps) && page.steps.length > 0).toBe(true);
    }

    expect(findGuideByRoute('/interop/bahmni').page.id).toBe('bahmni-pipeline');
    expect(findGuideByRoute('/settings', '?tab=users').page.id).toBe('user-management');
    expect(findGuideByRoute('/settings', '?tab=audit').page.id).toBe('security-audit-log');
    expect(findGuideByRoute('/hmis/nh').page.id).toBe('hmis-nch-report');
    expect(findGuideByRoute('/concepts/legacy').page.id).toBe('legacy21-tools');
    expect(findGuideByRoute('/server-management/backup').page.id).toBe('db-backup');
  });

  it('supports Whole Document, Selected Module, Selected Page views, and keyword search in UserGuidePage', () => {
    renderWithProviders(
      <Routes>
        <Route path="/guide" element={<UserGuidePage />} />
      </Routes>,
      { route: '/guide' }
    );

    // Default: Whole Document shows TOC and all module sections
    expect(screen.getByText('Table of Contents')).toBeInTheDocument();
    expect(screen.getByRole('tab', { name: /Whole Document/i })).toHaveAttribute('aria-selected', 'true');
    expect(screen.getByRole('heading', { name: /Database Backup \(Manual & Scheduled\)/i })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: /SmartCare to OpenMRS 3\.x Wizard/i })).toBeInTheDocument();

    // Switch to Selected Module view -> focuses only selected module
    fireEvent.click(screen.getByRole('tab', { name: /Selected Module/i }));
    const modSelect = screen.getByLabelText(/Select Module/i);
    fireEvent.change(modSelect, { target: { value: 'server-management' } });
    expect(screen.getAllByText(/Module 8: Server Management \(Backup & Restore\)/i).length).toBeGreaterThanOrEqual(1);
    expect(screen.queryByRole('heading', { name: /SmartCare to OpenMRS 3\.x Wizard/i })).not.toBeInTheDocument();

    // Switch to Selected Page view -> displays focused single page & field reference table
    fireEvent.click(screen.getByRole('tab', { name: /Selected Page/i }));
    const pageSelect = screen.getByLabelText(/Select Page \/ Tool Guide/i);
    fireEvent.change(pageSelect, { target: { value: 'db-backup' } });
    expect(screen.getByText(/Field-by-Field Reference \(What to Fill\)/i)).toBeInTheDocument();
    expect(screen.getAllByText(/Backup Folder/i).length).toBeGreaterThanOrEqual(1);

    // Search filters across modules, field descriptions, and tool codes
    const searchBox = screen.getByLabelText(/Search User Guide/i);
    fireEvent.change(searchBox, { target: { value: 'CM-18' } });
    expect(screen.getByRole('heading', { name: /OpenMRS 3\.x Tools Suite/i })).toBeInTheDocument();
    expect(screen.getByText(/of \d+ pages/i)).toBeInTheDocument();
  });

  it('opens contextual GuideDrawer straight to the active page when clicking "How to Use" in PageHeader', () => {
    renderWithProviders(
      <>
        <PageHeader title="Bahmni Pipeline" subtitle="Sync Bahmni EMR to DHIS2" />
        <GuideDrawer />
      </>,
      { route: '/interop/bahmni' }
    );

    const howToBtn = screen.getByRole('button', { name: /How to Use/i });
    fireEvent.click(howToBtn);

    const dialog = screen.getByRole('dialog', { name: /How to Use: Bahmni Pipeline/i });
    expect(dialog).toBeInTheDocument();
    expect(dialog.textContent).toMatch(/Multi-Select Visit Type Merging/i);

    // Can switch pages within the same module inside the drawer
    const drawerSwitch = screen.getByLabelText(/Switch page within module/i);
    fireEvent.change(drawerSwitch, { target: { value: 'sync-scheduler' } });
    expect(screen.getByRole('dialog', { name: /How to Use: EMR–DHIS2 Sync Scheduler/i })).toBeInTheDocument();

    // Escape dismisses drawer cleanly
    fireEvent.keyDown(window, { key: 'Escape' });
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('exposes User Guide in Sidebar for restricted users, Topbar, and Command Palette', () => {
    authState.current = {
      user: { id: 'u2', username: 'viewer1', role: 'custom', permissions: { hmis: 'view' } },
      token: 'test-token',
      isAdmin: false,
      isViewer: true,
      isOperator: false,
      canView: (m) => m === 'hmis',
      canEdit: () => false,
      authHeader: () => ({ Authorization: 'Bearer test-token' }),
    };

    renderWithProviders(
      <>
        <Topbar onMenuClick={vi.fn()} isCollapsed={false} onToggleCollapse={vi.fn()} />
        <Sidebar
          isMobileOpen={false}
          setIsMobileOpen={vi.fn()}
          isCollapsed={false}
          setIsCollapsed={vi.fn()}
          sidebarWidth={280}
          onSidebarWidthChange={vi.fn()}
        />
        <CommandPalette isOpen onClose={vi.fn()} />
      </>,
      { route: '/hmis/delivery-register' }
    );

    // Sidebar always shows User Guide even when user has restricted modules and no Settings access
    expect(screen.getByRole('link', { name: /User Guide/i })).toHaveAttribute('href', '/guide');
    expect(screen.getByRole('button', { name: /Open User Guide for current page/i })).toBeInTheDocument();
    expect(screen.getByText(/How to Use Current Page \(User Guide\)/i)).toBeInTheDocument();
  });
});
