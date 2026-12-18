import React, { useState, useEffect, useRef } from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import {
  Menu,
  Activity,
  BookOpen,
  Search,
  Bell,
  Sun,
  Moon,
  ChevronDown,
  RefreshCw,
  LogOut,
  KeyRound,
  Server,
  ExternalLink,
  Languages,
  Keyboard,
} from 'lucide-react';
import { useAuth } from '../context/AuthContext';
import { useTheme } from '../context/ThemeContext';
import { useI18n } from '../context/I18nContext';
import { useConnections } from '../context/ConnectionContext';
import { useActiveJobs } from '../context/ActiveJobsContext';
import { Alert, Button, Modal, TextInput, Tooltip } from '../ui';
import BrandLogo from './BrandLogo';
import CommandPalette from './CommandPalette';

/**
 * Topbar (AppHeader)
 * Calm modern top navigation bar:
 * - Left: Sidebar toggle + left-aligned vector brand + LOCAL environment badge
 * - Center/Left-flex: Spacious global Command Palette bar (Ctrl+K)
 * - Right: Consolidated controls (Connections pill, unified Activity Bell + Jobs Dock trigger, Language, Theme, User menu)
 */
export const Topbar = ({ onMenuClick, isCollapsed, onToggleCollapse }) => {
  const { user, logout, changePassword } = useAuth();
  const { theme, toggleTheme } = useTheme();
  const { locale, toggleLocale, t } = useI18n();
  const { summary, secondsAgo, testSingle, testAll, testingAll } = useConnections();
  const { jobs, runningJobs, recentResumableJobs, isTrayOpen, toggleTray } = useActiveJobs();
  const navigate = useNavigate();
  const location = useLocation();

  const [showConnPopover, setShowConnPopover] = useState(false);
  const [showUserMenu, setShowUserMenu] = useState(false);
  const [showBellPopover, setShowBellPopover] = useState(false);
  const [showPalette, setShowPalette] = useState(false);
  const recentJobs = jobs.slice(0, 6);

  // Change password modal state
  const [showPasswordModal, setShowPasswordModal] = useState(false);
  const [currentPw, setCurrentPw] = useState('');
  const [newPw, setNewPw] = useState('');
  const [confirmPw, setConfirmPw] = useState('');
  const [pwError, setPwError] = useState('');
  const [pwSuccess, setPwSuccess] = useState('');
  const [pwLoading, setPwLoading] = useState(false);

  const popoverRef = useRef(null);
  const userMenuRef = useRef(null);
  const bellMenuRef = useRef(null);

  // Global Ctrl+K shortcut for command palette & Escape to dismiss open header popovers
  useEffect(() => {
    const handleKeyDown = (e) => {
      if ((e.metaKey || e.ctrlKey) && e.key === 'k') {
        e.preventDefault();
        setShowPalette((prev) => !prev);
      } else if (e.key === 'Escape') {
        setShowConnPopover(false);
        setShowBellPopover(false);
        setShowUserMenu(false);
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, []);

  // Close dropdowns on outside click
  useEffect(() => {
    const handleOutsideClick = (e) => {
      if (popoverRef.current && !popoverRef.current.contains(e.target)) {
        setShowConnPopover(false);
      }
      if (userMenuRef.current && !userMenuRef.current.contains(e.target)) {
        setShowUserMenu(false);
      }
      if (bellMenuRef.current && !bellMenuRef.current.contains(e.target)) {
        setShowBellPopover(false);
      }
    };
    document.addEventListener('mousedown', handleOutsideClick);
    return () => document.removeEventListener('mousedown', handleOutsideClick);
  }, []);

  const handleChangePassword = async (e) => {
    e.preventDefault();
    setPwError('');
    setPwSuccess('');

    if (newPw.length < 8) {
      setPwError('New password must be at least 8 characters long');
      return;
    }
    if (newPw !== confirmPw) {
      setPwError('New passwords do not match');
      return;
    }

    setPwLoading(true);
    try {
      await changePassword(currentPw, newPw);
      setPwSuccess('Password changed successfully');
      setCurrentPw('');
      setNewPw('');
      setConfirmPw('');
      setTimeout(() => setShowPasswordModal(false), 1200);
    } catch (err) {
      setPwError(err.message || 'Failed to change password');
    } finally {
      setPwLoading(false);
    }
  };

  const hasRunningJobs = runningJobs.length > 0;
  const hasFailedJobs = recentJobs.some((j) => j.status === 'failed');
  const attentionCount = runningJobs.length + recentResumableJobs.length;

  const handleToggleClick = () => {
    if (window.innerWidth < 1024) {
      if (onMenuClick) onMenuClick();
    } else {
      if (onToggleCollapse) onToggleCollapse();
    }
  };

  return (
    <>
      <header className="h-16 bg-white/80 dark:bg-[#0a101d]/80 backdrop-blur-md text-slate-700 dark:text-slate-200 border-b border-slate-200/80 dark:border-slate-800/85 z-30 flex-shrink-0 sticky top-0 px-3 sm:px-6 select-none transition-colors print:hidden">
        <div className="w-full h-full flex items-center justify-between gap-3 sm:gap-4">
          {/* Left: Sidebar Toggle + Mobile Brand */}
          <div className="flex items-center gap-2 sm:gap-3 min-w-0 flex-shrink-0">
            <button
              type="button"
              onClick={handleToggleClick}
              className="w-9 h-9 min-w-[36px] min-h-[36px] flex items-center justify-center text-slate-500 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white rounded-xl hover:bg-slate-100/90 dark:hover:bg-slate-800/80 focus:outline-none focus-visible:ring-2 focus-visible:ring-teal-500 transition-colors flex-shrink-0 cursor-pointer"
              aria-label="Toggle navigation sidebar"
              title={isCollapsed ? 'Expand sidebar ([)' : 'Collapse sidebar ([)'}
            >
              <Menu className="w-5 h-5" />
            </button>

            <Link
              to="/"
              className="flex lg:hidden items-center gap-2.5 focus:outline-none focus-visible:ring-2 focus-visible:ring-teal-500 rounded-xl px-1.5 py-1 group transition-colors hover:bg-slate-100/80 dark:hover:bg-slate-800/70 flex-shrink-0"
              title="IMNID Hub Dashboard"
            >
              <BrandLogo size="sm" className="group-hover:scale-105 transition-transform" />
              <span className="text-[15px] font-extrabold text-slate-900 dark:text-white tracking-tight leading-none">
                IMNID Hub
              </span>
            </Link>
          </div>

          {/* Center: Spacious Frosted Global Command Search */}
          <div className="hidden md:flex flex-1 max-w-md lg:max-w-lg min-w-0">
            <button
              type="button"
              onClick={() => setShowPalette(true)}
              className="w-full flex items-center justify-between gap-2 px-3.5 py-2 rounded-xl border border-slate-200/90 dark:border-slate-800 bg-slate-100/75 dark:bg-slate-900/85 hover:bg-white dark:hover:bg-slate-800/90 hover:border-slate-300 dark:hover:border-slate-700 text-slate-500 dark:text-slate-400 hover:text-slate-800 dark:hover:text-slate-100 text-xs transition-all focus:outline-none focus-visible:ring-2 focus-visible:ring-teal-500 cursor-pointer shadow-[0_1px_2px_rgba(15,23,42,0.03)]"
              title="Search tools, pipelines, and reports (Ctrl+K)"
            >
              <span className="flex items-center gap-2.5 truncate">
                <Search className="w-3.5 h-3.5 text-slate-400 flex-shrink-0" />
                <span className="font-medium truncate">
                  {t('topbar.search', 'Search tools, pipelines, or jobs...')}
                </span>
              </span>
              <kbd className="inline-flex items-center px-1.5 py-0.5 text-[10px] font-mono font-semibold text-slate-500 dark:text-slate-400 bg-white dark:bg-slate-800 border border-slate-200/90 dark:border-slate-700 rounded-md shadow-2xs flex-shrink-0">
                Ctrl+K
              </kbd>
            </button>
          </div>

          {/* Right: Consolidated System Status, Activity, Localization, Theme, User */}
          <div className="flex items-center justify-end gap-1.5 sm:gap-2 min-w-0 flex-shrink-0">
            <button
              type="button"
              onClick={() => setShowPalette(true)}
              className="flex md:hidden p-2 text-slate-500 dark:text-slate-300 hover:text-slate-900 dark:hover:text-white rounded-xl hover:bg-slate-100 dark:hover:bg-slate-800 transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-teal-500 cursor-pointer"
              title="Search tools (Ctrl+K)"
              aria-label="Search tools"
            >
              <Search className="w-4 h-4" />
            </button>

            {/* Connection Status Pill & Popover */}
            <div className="relative" ref={popoverRef}>
              <button
                type="button"
                onClick={() => {
                  setShowConnPopover((prev) => !prev);
                  setShowBellPopover(false);
                  setShowUserMenu(false);
                }}
                aria-expanded={showConnPopover}
                aria-haspopup="true"
                className={`flex items-center gap-2 px-2.5 sm:px-3 py-1.5 rounded-full border text-xs font-semibold transition-all focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-teal-500 cursor-pointer shadow-2xs ${
                  summary.isInitialLoading
                    ? 'bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 border-slate-200 dark:border-slate-700'
                    : summary.overallHealth === 'operational'
                    ? 'bg-emerald-50/90 dark:bg-emerald-500/15 text-emerald-800 dark:text-emerald-300 border-emerald-200/90 dark:border-emerald-500/35 hover:bg-emerald-100/70 dark:hover:bg-emerald-500/20'
                    : summary.overallHealth === 'degraded'
                    ? 'bg-amber-50/90 dark:bg-amber-500/15 text-amber-800 dark:text-amber-300 border-amber-200/90 dark:border-amber-500/35 hover:bg-amber-100/70 dark:hover:bg-amber-500/20'
                    : 'bg-rose-50/90 dark:bg-rose-500/15 text-rose-800 dark:text-rose-300 border-rose-200/90 dark:border-rose-500/35 hover:bg-rose-100/70 dark:hover:bg-rose-500/20'
                }`}
                title={`System status: ${summary.connectedCount}/${summary.totalCount} operational`}
                aria-label="Server connections status dropdown"
              >
                {summary.isInitialLoading ? (
                  <>
                    <RefreshCw className="w-3 h-3 animate-spin text-teal-600 dark:text-teal-400" />
                    <span className="font-medium text-xs">{t('topbar.checking', 'Checking...')}</span>
                  </>
                ) : (
                  <>
                    <span
                      className={`w-2 h-2 rounded-full flex-shrink-0 ${
                        summary.overallHealth === 'operational'
                          ? 'bg-emerald-500 shadow-[0_0_6px_rgba(16,185,129,0.6)]'
                          : summary.overallHealth === 'degraded'
                          ? 'bg-amber-500 animate-pulse'
                          : 'bg-rose-500 animate-pulse'
                      }`}
                    />
                    <span className="tabular-nums font-semibold text-xs">
                      <span className="sm:hidden">
                        {summary.connectedCount}/{summary.totalCount}
                      </span>
                      <span className="hidden sm:inline">
                        {summary.connectedCount}/{summary.totalCount} {t('topbar.connected', 'Connected')}
                      </span>
                    </span>
                  </>
                )}
                <ChevronDown className="w-3.5 h-3.5 opacity-65" />
              </button>

              {showConnPopover && (
                <div className="absolute right-0 mt-2 w-80 sm:w-96 max-w-[calc(100vw-32px)] bg-white dark:bg-[#0e1525] rounded-2xl shadow-dropdown border border-slate-200/90 dark:border-slate-800 py-3.5 px-4 z-50 animate-in fade-in slide-in-from-top-1 duration-150 text-slate-700 dark:text-slate-200">
                  <div className="flex items-center justify-between pb-3 border-b border-slate-100 dark:border-slate-800">
                    <div>
                      <h3 className="font-bold text-slate-900 dark:text-white text-sm flex items-center gap-2">
                        <Server className="w-4 h-4 text-teal-600 dark:text-teal-400" />
                        {t('topbar.targetSystems', 'Target Systems')}
                      </h3>
                      <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
                        <span className="font-semibold text-emerald-600 dark:text-emerald-400">{summary.connectedCount} connected</span>
                        {summary.offlineCount > 0 && (
                          <span className="text-rose-600 dark:text-rose-400 ml-1">· {summary.offlineCount} offline</span>
                        )}
                        <span className="text-slate-400 ml-1.5 font-sans tabular-nums">({secondsAgo}s ago)</span>
                      </p>
                    </div>

                    <button
                      type="button"
                      onClick={testAll}
                      disabled={testingAll}
                      className="px-2.5 py-1 text-xs font-semibold rounded-lg bg-teal-50 dark:bg-teal-950/60 hover:bg-teal-100 dark:hover:bg-teal-900/80 text-teal-700 dark:text-teal-300 border border-teal-200 dark:border-teal-800 transition flex items-center gap-1 cursor-pointer"
                      title="Test all server endpoints"
                    >
                      <RefreshCw className={`w-3 h-3 ${testingAll ? 'animate-spin' : ''}`} />
                      <span>{testingAll ? t('topbar.testingAll', 'Testing...') : t('topbar.testAll', 'Test All')}</span>
                    </button>
                  </div>

                  <div className="divide-y divide-slate-100 dark:divide-slate-800 my-2 max-h-72 overflow-y-auto pr-1">
                    {summary.list.map((sys) => (
                      <div key={sys.key} className="py-2.5 flex items-center justify-between gap-3 hover:bg-slate-50 dark:hover:bg-slate-800/40 px-1.5 rounded-lg transition-colors">
                        <div className="min-w-0 flex-1">
                          <div className="flex items-center gap-2">
                            <span
                              className={`w-2 h-2 rounded-full flex-shrink-0 ${
                                sys.isTesting
                                  ? 'bg-amber-400 animate-ping'
                                  : sys.isConnected
                                  ? 'bg-emerald-500'
                                  : sys.isConfigured
                                  ? 'bg-rose-500'
                                  : 'bg-slate-400'
                              }`}
                            />
                            <span className="font-semibold text-xs text-slate-900 dark:text-slate-100 truncate">
                              {sys.name}
                            </span>
                            <span className="text-[11px] px-1.5 py-0.5 rounded-md font-medium bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 border border-slate-200/80 dark:border-slate-700/60">
                              {sys.source}
                            </span>
                          </div>
                          <div className="font-mono text-[11px] text-slate-500 dark:text-slate-400 truncate mt-0.5 pl-4">
                            {sys.effectiveUrl || 'Not configured'}
                          </div>
                        </div>

                        <div className="flex items-center gap-2 flex-shrink-0">
                          {sys.latencyMs !== null && sys.latencyMs > 0 && (
                            <span className="text-xs font-sans tabular-nums font-medium text-slate-600 dark:text-slate-300">
                              {sys.latencyMs} ms
                            </span>
                          )}
                          <button
                            type="button"
                            onClick={() => testSingle(sys.key)}
                            disabled={sys.isTesting}
                            className="p-1 rounded-md text-slate-400 hover:text-teal-600 dark:hover:text-teal-400 hover:bg-slate-100 dark:hover:bg-slate-800 transition cursor-pointer"
                            title={`Test connection for ${sys.name}`}
                            aria-label={`Test connection for ${sys.name}`}
                          >
                            <RefreshCw className={`w-3.5 h-3.5 ${sys.isTesting ? 'animate-spin text-teal-600 dark:text-teal-400' : ''}`} />
                          </button>
                        </div>
                      </div>
                    ))}
                  </div>

                  <div className="pt-2.5 border-t border-slate-100 dark:border-slate-800 flex justify-between items-center text-xs">
                    <Link
                      to="/settings"
                      onClick={() => setShowConnPopover(false)}
                      className="text-teal-600 dark:text-teal-400 hover:underline flex items-center gap-1 font-semibold"
                    >
                      <span>{t('topbar.settingsVault', 'Settings & Credentials')}</span>
                      <ExternalLink className="w-3 h-3" />
                    </Link>
                    <button
                      type="button"
                      onClick={() => setShowConnPopover(false)}
                      className="text-slate-500 hover:text-slate-800 dark:hover:text-slate-200 cursor-pointer"
                    >
                      {t('common.close', 'Close')}
                    </button>
                  </div>
                </div>
              )}
            </div>

            {/* Unified Operations & Activity Control */}
            <div className="relative" ref={bellMenuRef}>
              <button
                type="button"
                onClick={() => {
                  setShowBellPopover((prev) => !prev);
                  setShowConnPopover(false);
                  setShowUserMenu(false);
                }}
                aria-expanded={showBellPopover}
                aria-haspopup="true"
                className={`relative flex items-center gap-1.5 px-2.5 py-2 rounded-xl transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-teal-500 cursor-pointer ${
                  hasRunningJobs
                    ? 'bg-teal-50 dark:bg-teal-500/15 text-teal-700 dark:text-teal-300 border border-teal-200/90 dark:border-teal-500/35 hover:bg-teal-100/80 dark:hover:bg-teal-500/25'
                    : 'text-slate-500 dark:text-slate-300 hover:text-slate-900 dark:hover:text-white hover:bg-slate-100/90 dark:hover:bg-slate-800'
                }`}
                title="Operations Activity & Background Jobs"
                aria-label="Activity Notifications"
              >
                <Bell className="w-4 h-4" />
                {hasRunningJobs && (
                  <span className="text-[11px] font-bold tabular-nums leading-none">
                    {runningJobs.length}
                  </span>
                )}
                {(hasRunningJobs || hasFailedJobs || attentionCount > 0) && !hasRunningJobs && (
                  <span
                    className={`absolute top-1.5 right-1.5 w-2 h-2 rounded-full ${
                      hasFailedJobs
                        ? 'bg-rose-500 ring-2 ring-white dark:ring-[#0a101d]'
                        : 'bg-amber-400 ring-2 ring-white dark:ring-[#0a101d]'
                    }`}
                  />
                )}
              </button>

              {showBellPopover && (
                <div className="absolute right-0 mt-2 w-80 max-w-[calc(100vw-32px)] bg-white dark:bg-[#0e1525] rounded-2xl shadow-dropdown border border-slate-200/90 dark:border-slate-800 py-3 px-4 z-50 animate-in fade-in slide-in-from-top-1 duration-150 text-slate-700 dark:text-slate-200">
                  <div className="flex items-center justify-between pb-2.5 border-b border-slate-100 dark:border-slate-800">
                    <h3 className="font-bold text-slate-900 dark:text-white text-xs sm:text-sm">
                      {t('topbar.recentActivity', 'Recent Activity')}
                    </h3>
                    <div className="flex items-center gap-2.5">
                      {attentionCount > 0 && (
                        <button
                          type="button"
                          onClick={() => {
                            setShowBellPopover(false);
                            toggleTray();
                          }}
                          className="inline-flex items-center gap-1 text-xs font-semibold text-amber-600 dark:text-amber-300 hover:text-amber-700 dark:hover:text-amber-200 cursor-pointer"
                        >
                          <Activity className="w-3 h-3" />
                          <span>{isTrayOpen ? 'Hide Dock' : `Dock (${attentionCount})`}</span>
                        </button>
                      )}
                      <Link
                        to="/jobs"
                        onClick={() => setShowBellPopover(false)}
                        className="text-xs text-teal-600 dark:text-teal-400 hover:underline font-semibold"
                      >
                        {t('topbar.viewAllJobs', 'View All Jobs')} →
                      </Link>
                    </div>
                  </div>

                  <div className="divide-y divide-slate-100 dark:divide-slate-800 my-2 max-h-60 overflow-y-auto">
                    {recentJobs.length === 0 ? (
                      <p className="py-4 text-center text-xs text-slate-400">
                        {t('topbar.noActivity', 'No recent operations recorded')}
                      </p>
                    ) : (
                      recentJobs.map((j) => (
                        <button
                          type="button"
                          key={j.id}
                          onClick={() => {
                            setShowBellPopover(false);
                            navigate(`/jobs?job=${encodeURIComponent(j.id)}`);
                          }}
                          className="w-full text-left py-2.5 px-1.5 -mx-1.5 rounded-lg hover:bg-slate-50 dark:hover:bg-slate-800/70 transition-colors flex items-start gap-2.5 cursor-pointer"
                        >
                          <span
                            className={`w-2 h-2 rounded-full mt-1.5 flex-shrink-0 ${
                              j.status === 'completed'
                                ? 'bg-emerald-500'
                                : j.status === 'running'
                                ? 'bg-sky-500 animate-pulse'
                                : j.status === 'failed'
                                ? 'bg-rose-500'
                                : 'bg-slate-400'
                            }`}
                          />
                          <div className="min-w-0 flex-1">
                            <div className="text-xs font-semibold text-slate-900 dark:text-slate-200 truncate">
                              {j.action || j.pipeline || j.id}
                            </div>
                            <div className="text-xs text-slate-500 dark:text-slate-400 mt-0.5 capitalize">
                              {j.module} · {j.status}
                            </div>
                          </div>
                        </button>
                      ))
                    )}
                  </div>
                </div>
              )}
            </div>

            {/* Contextual Page Guide (How to Use) */}
            <Tooltip content={t('guide.howToUse', 'How to Use This Page')}>
              <button
                type="button"
                onClick={() =>
                  window.dispatchEvent(
                    new CustomEvent('imnid:open-guide', {
                      detail: { pathname: location.pathname, search: location.search || '' },
                    })
                  )
                }
                className="p-2 text-slate-500 dark:text-slate-300 hover:text-teal-700 dark:hover:text-teal-300 rounded-xl hover:bg-teal-50/80 dark:hover:bg-teal-950/40 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-teal-500 cursor-pointer"
                aria-label="Open User Guide for current page"
              >
                <BookOpen className="w-4 h-4" />
              </button>
            </Tooltip>

            {/* Language Switcher (English / Amharic) */}
            <Tooltip content={t('topbar.switchLanguage', 'Switch language (English / አማርኛ)')}>
              <button
                type="button"
                onClick={toggleLocale}
                className="inline-flex items-center gap-1 px-2.5 py-1.5 text-xs font-bold text-slate-600 dark:text-slate-300 hover:text-slate-900 dark:hover:text-white rounded-xl hover:bg-slate-100/90 dark:hover:bg-slate-800 border border-slate-200/80 dark:border-slate-800 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-teal-500 cursor-pointer"
                aria-label={t('topbar.switchLanguage', 'Switch language')}
              >
                <Languages className="w-3.5 h-3.5 text-teal-600 dark:text-teal-400" />
                <span>{locale === 'am' ? 'አማ' : 'EN'}</span>
              </button>
            </Tooltip>

            {/* Theme Toggle */}
            <Tooltip content={theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode'}>
              <button
                type="button"
                onClick={toggleTheme}
                className="p-2 text-slate-500 dark:text-slate-300 hover:text-slate-900 dark:hover:text-white rounded-xl hover:bg-slate-100/90 dark:hover:bg-slate-800 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-teal-500 cursor-pointer"
                aria-label={theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode'}
              >
                {theme === 'dark' ? (
                  <Sun className="w-4 h-4 text-amber-400 hover:text-amber-300" />
                ) : (
                  <Moon className="w-4 h-4 text-slate-600 hover:text-slate-900" />
                )}
              </button>
            </Tooltip>

            {/* User Avatar & Profile Dropdown */}
            <div className="relative pl-1.5 sm:pl-2.5 border-l border-slate-200/80 dark:border-slate-800 flex-shrink-0" ref={userMenuRef}>
              <button
                type="button"
                onClick={() => {
                  setShowUserMenu((prev) => !prev);
                  setShowConnPopover(false);
                  setShowBellPopover(false);
                }}
                aria-expanded={showUserMenu}
                aria-haspopup="true"
                className="flex items-center gap-2 p-1 rounded-xl hover:bg-slate-100/90 dark:hover:bg-slate-800 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-teal-500 cursor-pointer flex-shrink-0"
                title={`${user?.username || 'User'} (${user?.role || 'Admin'})`}
                aria-label="User account menu"
              >
                <div className="w-8 h-8 rounded-full bg-gradient-to-br from-teal-500 to-cyan-600 text-white flex items-center justify-center font-bold text-xs shadow-sm ring-2 ring-teal-500/20 flex-shrink-0">
                  {user?.username ? user.username.slice(0, 2).toUpperCase() : 'AD'}
                </div>
                <div className="hidden lg:flex flex-col text-left">
                  <span className="text-xs font-bold text-slate-800 dark:text-slate-100 leading-tight">
                    {user?.username || 'admin'}
                  </span>
                  <span className="text-[11px] text-slate-500 dark:text-slate-400 capitalize leading-tight">
                    {user?.role || 'administrator'}
                  </span>
                </div>
                <ChevronDown className="w-3.5 h-3.5 text-slate-400 hidden sm:inline" />
              </button>

              {showUserMenu && (
                <div className="absolute right-0 mt-2 w-56 max-w-[calc(100vw-32px)] bg-white dark:bg-[#0e1525] rounded-2xl shadow-dropdown border border-slate-200/90 dark:border-slate-800 py-1.5 z-50 animate-in fade-in slide-in-from-top-1 duration-150 text-slate-700 dark:text-slate-200">
                  <div className="px-4 py-2.5 border-b border-slate-100 dark:border-slate-800">
                    <p className="text-xs font-bold text-slate-900 dark:text-white">
                      {user?.username || 'admin'}
                    </p>
                    <p className="text-xs text-slate-500 dark:text-slate-400 capitalize">
                      Role: {user?.role || 'Administrator'}
                    </p>
                  </div>

                  <div className="py-1">
                    <button
                      type="button"
                      onClick={() => {
                        setShowUserMenu(false);
                        navigate('/guide');
                      }}
                      className="w-full text-left px-4 py-2 text-xs font-medium text-slate-700 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-800 hover:text-slate-900 dark:hover:text-white flex items-center gap-2 cursor-pointer"
                    >
                      <BookOpen className="w-4 h-4 text-teal-600 dark:text-teal-400" />
                      <span>{t('nav.userGuide', 'User Guide')}</span>
                    </button>

                    <button
                      type="button"
                      onClick={() => {
                        setShowUserMenu(false);
                        window.dispatchEvent(new CustomEvent('imnid:open-shortcuts'));
                      }}
                      className="w-full text-left px-4 py-2 text-xs font-medium text-slate-700 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-800 hover:text-slate-900 dark:hover:text-white flex items-center justify-between gap-2 cursor-pointer"
                    >
                      <span className="flex items-center gap-2">
                        <Keyboard className="w-4 h-4 text-slate-400" />
                        <span>{t('shortcuts.title', 'Keyboard Shortcuts')}</span>
                      </span>
                      <kbd className="px-1.5 py-0.5 text-[10px] font-mono bg-slate-100 dark:bg-slate-800 border border-slate-200 dark:border-slate-700 rounded text-slate-500 dark:text-slate-400">
                        ?
                      </kbd>
                    </button>

                    <button
                      type="button"
                      onClick={() => {
                        setShowUserMenu(false);
                        setPwError('');
                        setPwSuccess('');
                        setShowPasswordModal(true);
                      }}
                      className="w-full text-left px-4 py-2 text-xs font-medium text-slate-700 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-800 hover:text-slate-900 dark:hover:text-white flex items-center gap-2 cursor-pointer"
                    >
                      <KeyRound className="w-4 h-4 text-slate-400" />
                      <span>{t('topbar.changePassword', 'Change Password')}</span>
                    </button>

                    <button
                      type="button"
                      onClick={() => {
                        setShowUserMenu(false);
                        logout();
                        navigate('/login');
                      }}
                      className="w-full text-left px-4 py-2 text-xs font-semibold text-rose-600 dark:text-rose-400 hover:bg-rose-50/70 dark:hover:bg-rose-950/30 flex items-center gap-2 cursor-pointer"
                    >
                      <LogOut className="w-4 h-4 text-rose-500 dark:text-rose-400" />
                      <span>{t('topbar.signOut', 'Sign Out')}</span>
                    </button>
                  </div>
                </div>
              )}
            </div>
          </div>
        </div>
      </header>

      {/* Global Command Palette */}
      <CommandPalette isOpen={showPalette} onClose={() => setShowPalette(false)} />

      {/* Accessible Shared Change Password Modal */}
      <Modal
        isOpen={showPasswordModal}
        onClose={() => setShowPasswordModal(false)}
        title={t('topbar.changePassword', 'Change Password')}
        size="sm"
      >
        <form onSubmit={handleChangePassword} className="space-y-4">
          {pwError && <Alert variant="danger">{pwError}</Alert>}
          {pwSuccess && <Alert variant="success">{pwSuccess}</Alert>}

          <TextInput
            label="Current Password"
            type="password"
            autoComplete="current-password"
            value={currentPw}
            onChange={(e) => setCurrentPw(e.target.value)}
            required
          />

          <TextInput
            label="New Password (min 8 characters)"
            type="password"
            autoComplete="new-password"
            value={newPw}
            onChange={(e) => setNewPw(e.target.value)}
            required
          />

          <TextInput
            label="Confirm New Password"
            type="password"
            autoComplete="new-password"
            value={confirmPw}
            onChange={(e) => setConfirmPw(e.target.value)}
            required
          />

          <div className="flex items-center justify-end gap-2 pt-2 border-t border-slate-100 dark:border-slate-800">
            <Button
              type="button"
              variant="ghost"
              size="sm"
              onClick={() => setShowPasswordModal(false)}
            >
              {t('common.cancel', 'Cancel')}
            </Button>
            <Button type="submit" variant="primary" size="sm" loading={pwLoading}>
              {pwLoading ? 'Saving...' : 'Update Password'}
            </Button>
          </div>
        </form>
      </Modal>
    </>
  );
};

export default Topbar;
