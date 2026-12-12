import React, { useState, useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import { useTheme } from '../context/ThemeContext';
import { useI18n } from '../context/I18nContext';
import { Lock, User, KeyRound, Languages, Sun, Moon, Check, AlertTriangle } from 'lucide-react';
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
    typeof __APP_VERSION__ !== 'undefined' ? __APP_VERSION__ : 'v2.1.0';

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
    <div className="relative min-h-screen bg-slate-50 dark:bg-slate-950 overflow-hidden flex flex-col justify-center py-10 px-4 sm:px-6 lg:px-8 transition-colors">
      {/* Subtle ambient clinical-teal background accents */}
      <div
        aria-hidden="true"
        className="pointer-events-none absolute -top-28 left-1/2 -translate-x-1/2 w-[36rem] h-[36rem] rounded-full bg-teal-500/10 blur-3xl"
      />
      <div
        aria-hidden="true"
        className="pointer-events-none absolute -bottom-40 -right-24 w-[28rem] h-[28rem] rounded-full bg-sky-500/10 dark:bg-sky-500/5 blur-3xl"
      />

      {/* Top-right compact environment toggles */}
      <div className="absolute top-4 right-4 z-10 flex items-center gap-2">
        <button
          type="button"
          onClick={toggleTheme}
          className="inline-flex items-center justify-center p-2 rounded-lg bg-white/90 dark:bg-slate-900/90 hover:bg-slate-100 dark:hover:bg-slate-800 border border-slate-200 dark:border-slate-800 text-slate-600 dark:text-slate-300 shadow-2xs transition cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-teal-500"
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
          className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-white/90 dark:bg-slate-900/90 hover:bg-slate-100 dark:hover:bg-slate-800 border border-slate-200 dark:border-slate-800 text-xs font-bold text-slate-700 dark:text-slate-200 shadow-2xs transition cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-teal-500"
          aria-label={t('topbar.switchLanguage', 'Switch language')}
        >
          <Languages className="w-3.5 h-3.5 text-teal-600 dark:text-teal-400" />
          <span>{locale === 'am' ? 'አማርኛ / EN' : 'EN / አማርኛ'}</span>
        </button>
      </div>

      {/* Brand Identity Header */}
      <div className="relative z-10 sm:mx-auto sm:w-full sm:max-w-md text-center space-y-2.5">
        <div className="flex justify-center">
          <BrandLogo size="lg" />
        </div>
        <div>
          <h1 className="text-2xl sm:text-3xl font-extrabold text-slate-900 dark:text-white tracking-tight">
            IMNID Hub
          </h1>
          <p className="text-xs sm:text-sm text-slate-500 dark:text-slate-400 mt-1">
            {t('login.subtitle', 'Maternal & Neonatal Health Data Interoperability Console')}
          </p>
        </div>
      </div>

      {/* Auth Card */}
      <div className="relative z-10 mt-7 sm:mx-auto sm:w-full sm:max-w-md">
        <div className="bg-white/95 dark:bg-slate-900/90 backdrop-blur-md py-7 px-6 shadow-xl shadow-slate-200/60 dark:shadow-black/40 rounded-2xl sm:px-8 border border-slate-200 dark:border-slate-800 space-y-5">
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

              <div className="pt-1">
                <Button
                  type="submit"
                  variant="primary"
                  size="md"
                  loading={loading}
                  className="w-full"
                >
                  {loading
                    ? t('login.authenticating', 'Authenticating...')
                    : t('login.signIn', 'Sign In')}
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

        {/* Subtle instance/version footer */}
        <div className="mt-4 flex items-center justify-center gap-2 text-xs text-slate-400 dark:text-slate-500 tabular-nums">
          <span className="font-semibold text-slate-500 dark:text-slate-400">IMNID Hub</span>
          <span>·</span>
          <span>{appVersion}</span>
          <span>·</span>
          <span className="uppercase tracking-wider text-[11px] font-semibold text-teal-600 dark:text-teal-400">
            LOCAL
          </span>
        </div>
      </div>
    </div>
  );
};

export default Login;
