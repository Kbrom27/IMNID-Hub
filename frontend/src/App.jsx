import React, { lazy, Suspense } from 'react';
import { BrowserRouter, Routes, Route, Navigate, Link } from 'react-router-dom';
import { ShieldAlert, ArrowRight } from 'lucide-react';
import { AuthProvider, useAuth } from './context/AuthContext';
import {
  canViewModule,
  getFirstAccessiblePath,
  getModuleLabel,
} from './utils/permissions';
import { ThemeProvider } from './context/ThemeContext';
import { I18nProvider } from './context/I18nContext';
import { ConnectionProvider } from './context/ConnectionContext';
import { ActiveJobsProvider } from './context/ActiveJobsContext';
import { ToastProvider } from './ui/ToastProvider';
import Layout from './components/Layout';
import SessionGuardController from './components/SessionGuardModals';
import { NavigationGuardProvider } from './context/NavigationGuardContext';
import { Spinner, ErrorBoundary } from './ui';

// Lazy-loaded route chunks
const Login = lazy(() => import('./pages/Login'));
const Dashboard = lazy(() => import('./pages/Dashboard'));
const Settings = lazy(() => import('./pages/Settings'));
const JobHistory = lazy(() => import('./pages/JobHistory'));
const UserGuidePage = lazy(() => import('./pages/UserGuidePage'));
const SmartcarePage = lazy(() => import('./pages/SmartcarePage'));
const DataManagementPage = lazy(() => import('./pages/DataManagementPage'));
const InteropPage = lazy(() => import('./pages/InteropPage'));
const ConceptsPage = lazy(() => import('./pages/ConceptsPage'));
const HmisPage = lazy(() => import('./pages/HmisPage'));
const ServerManagementPage = lazy(() => import('./pages/ServerManagementPage'));

const PageLoader = () => (
  <div className="min-h-[50vh] flex flex-col items-center justify-center p-8 text-slate-400 gap-3">
    <Spinner size="lg" />
    <span className="text-xs font-semibold tracking-wider uppercase text-slate-500">
      Loading view...
    </span>
  </div>
);

const ProtectedRoute = ({ children }) => {
  const { token, loading } = useAuth();
  if (loading) {
    return (
      <div className="h-screen w-screen flex flex-col items-center justify-center bg-slate-950 text-teal-400 gap-3">
        <Spinner size="xl" />
        <span className="text-xs font-mono text-slate-400">Authenticating session...</span>
      </div>
    );
  }
  if (!token) {
    return <Navigate to="/login" replace />;
  }
  return (
    <>
      {children}
      <SessionGuardController />
    </>
  );
};

const ModuleGuard = ({ moduleKey, autoRedirect = false, children }) => {
  const { user, canView } = useAuth();
  const allowed = typeof canView === 'function' ? canView(moduleKey) : canViewModule(user, moduleKey);
  if (allowed) return children;

  const fallbackPath = getFirstAccessiblePath(user);
  if (autoRedirect && fallbackPath && fallbackPath !== '/') {
    return <Navigate to={fallbackPath} replace />;
  }

  return (
    <div className="min-h-[55vh] flex items-center justify-center p-6">
      <div className="max-w-md w-full rounded-2xl bg-white dark:bg-[#0e1525] border border-slate-200/80 dark:border-slate-800 p-7 text-center shadow-card space-y-4">
        <div className="w-12 h-12 rounded-2xl bg-amber-50 dark:bg-amber-950/50 border border-amber-200/80 dark:border-amber-800/70 text-amber-600 dark:text-amber-400 flex items-center justify-center mx-auto">
          <ShieldAlert className="w-6 h-6" />
        </div>
        <div className="space-y-1.5">
          <h2 className="text-lg font-extrabold text-slate-900 dark:text-white tracking-tight">
            Access Restricted
          </h2>
          <p className="text-xs sm:text-sm text-slate-500 dark:text-slate-400 leading-relaxed">
            Your account does not have permission to access{' '}
            <strong className="text-slate-700 dark:text-slate-200">{getModuleLabel(moduleKey)}</strong>.
            Contact an administrator if you need View or Edit access to this module.
          </p>
        </div>
        {fallbackPath && (
          <Link
            to={fallbackPath}
            className="inline-flex items-center justify-center gap-2 px-4 py-2.5 rounded-xl bg-gradient-to-b from-teal-500 to-teal-600 hover:from-teal-500 hover:to-teal-700 text-white text-sm font-semibold shadow-sm transition-all"
          >
            <span>Go to My Permitted Workspace</span>
            <ArrowRight className="w-4 h-4" />
          </Link>
        )}
      </div>
    </div>
  );
};

function App() {
  return (
    <ThemeProvider>
      <I18nProvider>
      <ToastProvider>
        <AuthProvider>
          <ActiveJobsProvider>
          <ConnectionProvider>
            <BrowserRouter>
            <NavigationGuardProvider>
            <ErrorBoundary>
              <Suspense fallback={<PageLoader />}>
                <Routes>
                <Route path="/login" element={<Login />} />
                <Route
                  path="/"
                  element={
                    <ProtectedRoute>
                      <Layout />
                    </ProtectedRoute>
                  }
                >
                  <Route index element={<ModuleGuard moduleKey="dashboard" autoRedirect><Dashboard /></ModuleGuard>} />
                  <Route path="smartcare" element={<ModuleGuard moduleKey="smartcare"><SmartcarePage /></ModuleGuard>} />

                  {/* Data Management Hub & Subroutes */}
                  <Route path="data-management" element={<ModuleGuard moduleKey="data_management"><DataManagementPage /></ModuleGuard>} />
                  <Route path="data-management/:feature" element={<ModuleGuard moduleKey="data_management"><DataManagementPage /></ModuleGuard>} />

                  {/* Interoperability Pipelines & Subroutes */}
                  <Route path="interop" element={<ModuleGuard moduleKey="interop"><InteropPage /></ModuleGuard>} />
                  <Route path="interop/:feature" element={<ModuleGuard moduleKey="interop"><InteropPage /></ModuleGuard>} />

                  {/* Concepts & Forms & Subroutes */}
                  <Route path="concepts" element={<ModuleGuard moduleKey="concepts"><ConceptsPage /></ModuleGuard>} />
                  <Route path="concepts/:feature" element={<ModuleGuard moduleKey="concepts"><ConceptsPage /></ModuleGuard>} />

                  {/* HMIS Reporting & Subroutes */}
                  <Route path="hmis" element={<ModuleGuard moduleKey="hmis"><HmisPage /></ModuleGuard>} />
                  <Route path="hmis/:feature" element={<ModuleGuard moduleKey="hmis"><HmisPage /></ModuleGuard>} />

                  {/* Server Management & Subroutes */}
                  <Route path="server-management" element={<ModuleGuard moduleKey="server_management"><ServerManagementPage /></ModuleGuard>} />
                  <Route path="server-management/:feature" element={<ModuleGuard moduleKey="server_management"><ServerManagementPage /></ModuleGuard>} />

                  <Route path="jobs" element={<ModuleGuard moduleKey="jobs"><JobHistory /></ModuleGuard>} />
                  <Route path="guide" element={<UserGuidePage />} />
                  <Route path="guide/:moduleId" element={<UserGuidePage />} />
                  <Route path="guide/:moduleId/:pageId" element={<UserGuidePage />} />
                  <Route path="settings" element={<ModuleGuard moduleKey="settings"><Settings /></ModuleGuard>} />
                </Route>
                <Route path="*" element={<Navigate to="/" replace />} />
              </Routes>
            </Suspense>
          </ErrorBoundary>
        </NavigationGuardProvider>
        </BrowserRouter>
      </ConnectionProvider>
      </ActiveJobsProvider>
    </AuthProvider>
    </ToastProvider>
    </I18nProvider>
  </ThemeProvider>
);
}

export default App;
