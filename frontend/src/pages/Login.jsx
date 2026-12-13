import React, { useState, useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import { useTheme } from '../context/ThemeContext';
import { useI18n } from '../context/I18nContext';
import {
  Lock,
  User,
  KeyRound,
  Languages,
  Sun,
  Moon,
  Check,
  AlertTriangle,
  ArrowRight,
  FileSpreadsheet,
  ShieldCheck,
  Clock,
  Activity,
} from 'lucide-react';
import { Alert, Button, FieldLabel, TextInput } from '../ui';
import BrandLogo from '../components/BrandLogo';

const Login = () => {
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [capsLockOn, setCapsLockOn] = useState(false);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);

  // Forced password change state
  const [mustChangePassword, setMustChangePassword] = useState(false);
  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [passwordChangeSuccess, setPasswordChangeSuccess] = useState('');

  const { login, changePassword } = useAuth();
  const { theme, toggleTheme } = useTheme();
  const { locale, toggleLocale, t } = useI18n();
  const navigate = useNavigate();

  const appVersion =
    typeof __APP_VERSION__ !== 'undefined' ? __APP_VERSION__ : 'v2.2.0';

  useEffect(() => {
    if (typeof document !== 'undefined') {
      document.title = 'Sign In · IMNID Hub';
    }
    const reason = localStorage.getItem('imnid_session_reason');
    if (reason) {
      setError(reason);
      localStorage.removeItem('imnid_session_reason');
    }
  }, []);

  const handleKeyState = (e) => {
    if (typeof e.getModifierState === 'function') {
      setCapsLockOn(Boolean(e.getModifierState('CapsLock')));
    }
  };

  const handleLoginSubmit = async (e) => {
    e.preventDefault();
    setError('');
    setLoading(true);
    try {
      const resp = await login(username, password);
      if (resp?.must_change_password) {
        setMustChangePassword(true);
        setError('');
      } else {
        navigate('/');
      }
    } catch (err) {
      setError(err.message || 'Login failed');
    } finally {
      setLoading(false);
    }
  };

  const meetsMinLength = newPassword.length >= 8;
  const passwordsMatch = Boolean(newPassword) && newPassword === confirmPassword;

  const handlePasswordChangeSubmit = async (e) => {
    e.preventDefault();
    setError('');

    if (!meetsMinLength) {
      setError('New password must be at least 8 characters long');
      return;
    }

    if (!passwordsMatch) {
      setError('New password and confirmation do not match');
      return;
    }

    setLoading(true);
    try {
      await changePassword(password, newPassword);
      setPasswordChangeSuccess(
        t('login.pwUpdatedRedirect', 'Password updated successfully! Redirecting...')
      );
      setTimeout(() => {
        navigate('/');
      }, 900);
    } catch (err) {
      setError(err.message || 'Failed to change password');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="relative min-h-screen overflow-hidden flex flex-col justify-between bg-[#eef4f8] dark:bg-[#050b14] text-slate-900 dark:text-white transition-colors">
      {/* Atmospheric Horizon Aurora + Architectural Grid + Subtle Orbital Rings */}
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-0 imnid-dot-grid-light dark:imnid-dot-grid opacity-80 dark:opacity-45"
      />
      <div
        aria-hidden="true"
        className="pointer-events-none absolute -top-44 left-1/2 -translate-x-1/2 w-[74rem] h-[30rem] rounded-full bg-gradient-to-r from-teal-400/25 via-cyan-400/25 to-emerald-400/25 dark:from-teal-500/20 dark:via-cyan-500/20 dark:to-emerald-500/20 blur-[110px]"
      />
      <div
        aria-hidden="true"
        className="pointer-events-none absolute -bottom-48 left-1/2 -translate-x-1/2 w-[62rem] h-[24rem] rounded-full bg-gradient-to-r from-sky-400/15 via-teal-400/15 to-indigo-400/15 dark:from-sky-500/15 dark:via-teal-500/15 dark:to-indigo-500/15 blur-[100px]"
      />
      <div
        aria-hidden="true"
        className="pointer-events-none absolute top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2 w-[48rem] h-[48rem] rounded-full border border-teal-600/[0.06] dark:border-teal-400/[0.08]"
      />
      <div
        aria-hidden="true"
        className="pointer-events-none absolute top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2 w-[66rem] h-[66rem] rounded-full border border-cyan-600/[0.05] dark:border-cyan-400/[0.05]"
      />

      {/* Top Floating Brand & Environment Ribbon */}
      <header className="relative z-10 w-full max-w-6xl mx-auto px-5 sm:px-8 pt-5 pb-2 flex items-center justify-between gap-4">
        <div className="flex items-center gap-2.5">
          <BrandLogo size="sm" />
          <div className="flex items-center gap-2">
            <span className="text-[15px] font-extrabold tracking-tight text-slate-900 dark:text-white">
              IMNID Hub
            </span>
            <span className="hidden sm:inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-[10.5px] font-bold bg-white/80 dark:bg-white/[0.06] border border-slate-200/80 dark:border-white/10 text-teal-700 dark:text-teal-300 shadow-2xs">
              <span className="w-1.5 h-1.5 rounded-full bg-emerald-500 animate-pulse" />
              Local Node · {appVersion}
            </span>
          </div>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={toggleTheme}
            className="inline-flex items-center justify-center p-2 rounded-xl bg-white/85 dark:bg-white/[0.06] hover:bg-white dark:hover:bg-white/[0.12] border border-slate-200/90 dark:border-white/10 text-slate-600 dark:text-slate-200 shadow-2xs backdrop-blur-md transition cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-teal-500"
            aria-label={theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode'}
            title={theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode'}
          >
            {theme === 'dark' ? (
              <Sun className="w-4 h-4 text-amber-400" />
            ) : (
              <Moon className="w-4 h-4 text-slate-600" />
            )}
          </button>

          <button
            type="button"
            onClick={toggleLocale}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-white/85 dark:bg-white/[0.06] hover:bg-white dark:hover:bg-white/[0.12] border border-slate-200/90 dark:border-white/10 text-xs font-bold text-slate-700 dark:text-slate-200 shadow-2xs backdrop-blur-md transition cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-teal-500"
            aria-label={t('topbar.switchLanguage', 'Switch language')}
          >
            <Languages className="w-3.5 h-3.5 text-teal-600 dark:text-teal-400" />
            <span>{locale === 'am' ? 'አማርኛ / EN' : 'EN / አማርኛ'}</span>
          </button>
        </div>
      </header>

      {/* Main Centered Floating Glass Stage */}
      <main className="relative z-10 flex-1 flex flex-col items-center justify-center px-4 sm:px-6 py-6 sm:py-8">
        <div className="w-full max-w-[440px] space-y-5">
          {/* Elevated Prism-Edge Glass Card */}
          <div className="relative overflow-hidden rounded-3xl bg-white/90 dark:bg-[#0b1322]/85 backdrop-blur-xl border border-white/80 dark:border-white/10 shadow-[0_24px_70px_-15px_rgba(15,23,42,0.16),0_4px_16px_-4px_rgba(13,148,136,0.10)] dark:shadow-[0_28px_80px_-15px_rgba(0,0,0,0.75),inset_0_1px_0_rgba(255,255,255,0.06)]">
            {/* Top Gradient Prism Hairline */}
            <div
              aria-hidden="true"
              className="h-1 w-full bg-gradient-to-r from-teal-400 via-cyan-400 to-emerald-400"
            />

            <div className="p-6 sm:p-8 space-y-6">
              {/* Centered Brand Crest & Greeting */}
              <div className="text-center space-y-3">
                <div className="inline-flex p-1.5 rounded-2xl bg-gradient-to-br from-teal-500/15 via-cyan-500/10 to-emerald-500/15 border border-teal-200/70 dark:border-teal-500/25 shadow-sm">
                  <BrandLogo size="lg" />
                </div>
                <div className="space-y-1">
                  <h1 className="text-2xl font-extrabold tracking-tight text-slate-900 dark:text-white">
                    {mustChangePassword
                      ? t('login.updatePasswordHeading', 'Set a new password')
                      : t('login.welcomeBack', 'Sign in to IMNID Hub')}
                  </h1>
                  <p className="text-xs sm:text-[13px] text-slate-500 dark:text-slate-400 leading-relaxed">
                    {mustChangePassword
                      ? t(
                          'login.updatePasswordSub',
                          'Rotate your temporary credentials to unlock your workspace.'
                        )
                      : t(
                          'login.subtitle',
                          'Maternal & Neonatal Health Data Interoperability Console'
                        )}
                  </p>
                </div>
              </div>

              {error && <Alert variant="danger">{error}</Alert>}

              {passwordChangeSuccess && (
                <Alert variant="success">{passwordChangeSuccess}</Alert>
              )}

              {!mustChangePassword ? (
                <form className="space-y-4" onSubmit={handleLoginSubmit}>
                  <TextInput
                    id="login-username"
                    aria-label="Username"
                    label={t('login.username', 'Username')}
                    type="text"
                    autoFocus
                    autoComplete="username"
                    required
                    leadingIcon={<User className="w-4 h-4" />}
                    value={username}
                    onChange={(e) => setUsername(e.target.value)}
                    placeholder={t('login.usernamePlaceholder', 'Enter your username')}
                  />

                  <div className="space-y-1.5">
                    <TextInput
                      id="login-password"
                      aria-label="Password"
                      label={t('login.password', 'Password')}
                      type="password"
                      autoComplete="current-password"
                      required
                      leadingIcon={<Lock className="w-4 h-4" />}
                      value={password}
                      onChange={(e) => setPassword(e.target.value)}
                      onKeyUp={handleKeyState}
                      onKeyDown={handleKeyState}
                      placeholder={t('login.passwordPlaceholder', 'Enter your password')}
                    />
                    {capsLockOn && (
                      <p className="inline-flex items-center gap-1.5 text-xs font-medium text-amber-600 dark:text-amber-400">
                        <AlertTriangle className="w-3.5 h-3.5" />
                        <span>{t('login.capsLock', 'Caps Lock is on')}</span>
                      </p>
                    )}
                  </div>

                  <div className="pt-1.5">
                    <Button
                      type="submit"
                      variant="primary"
                      size="md"
                      loading={loading}
                      className="w-full"
                    >
                      <span className="inline-flex items-center gap-2">
                        <span>
                          {loading
                            ? t('login.authenticating', 'Authenticating...')
                            : t('login.signIn', 'Sign In')}
                        </span>
                        {!loading && <ArrowRight className="w-4 h-4" />}
                      </span>
                    </Button>
                  </div>

                  <p className="pt-1 text-center text-xs text-slate-500 dark:text-slate-400">
                    {t('login.contactAdmin', 'Contact your administrator for access')}
                  </p>
                </form>
              ) : (
                <form className="space-y-4" onSubmit={handlePasswordChangeSubmit}>
                  <Alert variant="warning" title={t('login.pwRequiredTitle', 'Password Change Required')}>
                    <div className="flex items-start gap-2">
                      <KeyRound className="w-4 h-4 mt-0.5 flex-shrink-0 text-amber-600 dark:text-amber-400" />
                      <span>
                        {t(
                          'login.pwRequiredDesc',
                          'You must set a new secure password before accessing the system.'
                        )}
                      </span>
                    </div>
                  </Alert>

                  <div>
                    <div className="mb-1.5">
                      <FieldLabel
                        htmlFor="login-new-password"
                        label={t('login.newPassword', 'New Password (min 8 characters)')}
                        tooltip="Choose a secure password with at least 8 characters."
                      />
                    </div>
                    <TextInput
                      id="login-new-password"
                      type="password"
                      autoFocus
                      autoComplete="new-password"
                      required
                      value={newPassword}
                      onChange={(e) => setNewPassword(e.target.value)}
                      onKeyUp={handleKeyState}
                      placeholder={t('login.newPasswordPlaceholder', 'Enter new password')}
                    />
                  </div>

                  <TextInput
                    id="login-confirm-password"
                    label={t('login.confirmPassword', 'Confirm New Password')}
                    type="password"
                    autoComplete="new-password"
                    required
                    value={confirmPassword}
                    onChange={(e) => setConfirmPassword(e.target.value)}
                    onKeyUp={handleKeyState}
                    placeholder={t('login.confirmPasswordPlaceholder', 'Repeat new password')}
                  />

                  {/* Live inline rules checklist */}
                  <div className="flex flex-wrap items-center gap-3 text-xs pt-0.5">
                    <span
                      className={`inline-flex items-center gap-1 font-medium ${
                        meetsMinLength
                          ? 'text-emerald-600 dark:text-emerald-400'
                          : 'text-slate-400 dark:text-slate-500'
                      }`}
                    >
                      <Check className="w-3.5 h-3.5" />
                      <span>{t('login.ruleMinLength', 'At least 8 characters')}</span>
                    </span>
                    <span
                      className={`inline-flex items-center gap-1 font-medium ${
                        passwordsMatch
                          ? 'text-emerald-600 dark:text-emerald-400'
                          : 'text-slate-400 dark:text-slate-500'
                      }`}
                    >
                      <Check className="w-3.5 h-3.5" />
                      <span>{t('login.ruleMatch', 'Passwords match')}</span>
                    </span>
                  </div>

                  <Button
                    type="submit"
                    variant="primary"
                    size="md"
                    loading={loading}
                    className="w-full"
                  >
                    {loading
                      ? t('login.pwUpdating', 'Updating Password...')
                      : t('login.savePwContinue', 'Save Password & Continue')}
                  </Button>
                </form>
              )}
            </div>
          </div>
        </div>
      </main>

      {/* Bottom Signature Horizontal Interoperability Telemetry Dock */}
      <footer className="relative z-10 w-full max-w-4xl mx-auto px-4 sm:px-6 pb-6">
        <div className="rounded-2xl bg-white/75 dark:bg-white/[0.04] backdrop-blur-md border border-slate-200/80 dark:border-white/10 px-4 py-3.5 shadow-sm space-y-2.5">
          {/* Horizontal Clinical Pipeline Strip */}
          <div className="flex flex-wrap items-center justify-center gap-2 sm:gap-3 text-[11.5px] font-semibold">
            <div className="flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-slate-100/90 dark:bg-slate-900/70 border border-slate-200/80 dark:border-white/10 text-slate-700 dark:text-slate-200">
              <span className="w-2 h-2 rounded-full bg-cyan-500" />
              <span>OpenMRS 3 · Bahmni · SmartCare</span>
            </div>

            <span className="hidden sm:inline-block w-8 h-px bg-gradient-to-r from-cyan-400 to-teal-500" />
            <span className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full bg-gradient-to-r from-teal-500/15 to-cyan-500/15 border border-teal-300/70 dark:border-teal-500/35 text-teal-800 dark:text-teal-200 font-bold">
              <Activity className="w-3.5 h-3.5 text-teal-600 dark:text-teal-400" />
              <span>IMNID Hub Engine</span>
            </span>
            <span className="hidden sm:inline-block w-8 h-px bg-gradient-to-r from-teal-500 to-emerald-400" />

            <div className="flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-slate-100/90 dark:bg-slate-900/70 border border-slate-200/80 dark:border-white/10 text-slate-700 dark:text-slate-200">
              <span className="w-2 h-2 rounded-full bg-emerald-500" />
              <span>DHIS2 Tracker · MoH HMIS · REDCap</span>
            </div>
          </div>

          {/* Capability & Instance Meta Row */}
          <div className="flex flex-wrap items-center justify-center gap-x-5 gap-y-1 text-[11px] text-slate-500 dark:text-slate-400">
            <span className="inline-flex items-center gap-1.5">
              <FileSpreadsheet className="w-3.5 h-3.5 text-emerald-600 dark:text-emerald-400" />
              Excel-Fidelity Previews
            </span>
            <span className="inline-flex items-center gap-1.5">
              <Clock className="w-3.5 h-3.5 text-cyan-600 dark:text-cyan-400" />
              Background Sync Schedulers
            </span>
            <span className="inline-flex items-center gap-1.5">
              <ShieldCheck className="w-3.5 h-3.5 text-teal-600 dark:text-teal-400" />
              Module-Scoped RBAC &amp; Vault
            </span>
          </div>
        </div>
      </footer>
    </div>
  );
};

export default Login;
