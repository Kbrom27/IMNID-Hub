import React, { useState, useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import { useI18n } from '../context/I18nContext';
import { Lock, User, AlertCircle, KeyRound, CheckCircle2, Languages } from 'lucide-react';

const Login = () => {
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);

  // Forced password change state
  const [mustChangePassword, setMustChangePassword] = useState(false);
  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [passwordChangeSuccess, setPasswordChangeSuccess] = useState('');

  const { login, changePassword } = useAuth();
  const { locale, toggleLocale, t } = useI18n();
  const navigate = useNavigate();

  useEffect(() => {
    const reason = localStorage.getItem('imnid_session_reason');
    if (reason) {
      setError(reason);
      localStorage.removeItem('imnid_session_reason');
    }
  }, []);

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

  const handlePasswordChangeSubmit = async (e) => {
    e.preventDefault();
    setError('');

    if (newPassword.length < 8) {
      setError('New password must be at least 8 characters long');
      return;
    }

    if (newPassword !== confirmPassword) {
      setError('New password and confirmation do not match');
      return;
    }

    setLoading(true);
    try {
      await changePassword(password, newPassword);
      setPasswordChangeSuccess('Password updated successfully! Redirecting...');
      setTimeout(() => {
        navigate('/');
      }, 1200);
    } catch (err) {
      setError(err.message || 'Failed to change password');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="relative min-h-screen bg-slate-900 flex flex-col justify-center py-12 sm:px-6 lg:px-8 bg-gradient-to-br from-slate-950 via-slate-900 to-teal-950">
      <div className="absolute top-4 right-4">
        <button
          type="button"
          onClick={toggleLocale}
          className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-slate-800/80 hover:bg-slate-700 border border-slate-700 text-xs font-bold text-slate-200 transition cursor-pointer"
          aria-label={t('topbar.switchLanguage', 'Switch language')}
        >
          <Languages className="w-3.5 h-3.5 text-teal-400" />
          <span>{locale === 'am' ? 'አማርኛ / EN' : 'EN / አማርኛ'}</span>
        </button>
      </div>
      <div className="sm:mx-auto sm:w-full sm:max-w-md text-center">
        <div className="flex justify-center mb-5">
          <div className="h-28 px-6 py-2.5 rounded-2xl bg-white border border-slate-700/60 shadow-xl shadow-teal-500/10 flex items-center justify-center">
            <img
              src="/IMNID_Hub_logo.png"
              alt="IMNID Hub Logo"
              className="h-24 w-auto max-w-[320px] object-contain"
            />
          </div>
        </div>
        <h2 className="text-3xl font-extrabold text-white tracking-tight">IMNID Hub</h2>
      </div>

      <div className="mt-8 sm:mx-auto sm:w-full sm:max-w-md px-4 sm:px-0">
        <div className="bg-slate-800/90 backdrop-blur-md py-8 px-6 shadow-2xl rounded-2xl sm:px-10 border border-slate-700/80">
          {error && (
            <div className="p-3 mb-5 rounded-lg bg-rose-500/10 border border-rose-500/30 text-rose-400 text-xs flex items-center gap-2">
              <AlertCircle className="w-4 h-4 flex-shrink-0" />
              <span>{error}</span>
            </div>
          )}

          {passwordChangeSuccess && (
            <div className="p-3 mb-5 rounded-lg bg-emerald-500/10 border border-emerald-500/30 text-emerald-400 text-xs flex items-center gap-2">
              <CheckCircle2 className="w-4 h-4 flex-shrink-0" />
              <span>{passwordChangeSuccess}</span>
            </div>
          )}

          {!mustChangePassword ? (
            <form className="space-y-5" onSubmit={handleLoginSubmit}>
              <div>
                <label htmlFor="login-username" className="block text-xs font-semibold text-slate-300 uppercase tracking-wider mb-2">
                  {t('login.username', 'Username')}
                </label>
                <div className="relative">
                  <div className="absolute inset-y-0 left-0 pl-3 flex items-center pointer-events-none text-slate-400">
                    <User className="w-4 h-4" />
                  </div>
                  <input
                    id="login-username"
                    aria-label="Username"
                    type="text"
                    required
                    value={username}
                    onChange={(e) => setUsername(e.target.value)}
                    className="block w-full pl-10 pr-3 py-2.5 bg-slate-900/80 border border-slate-700 rounded-lg text-sm text-white placeholder-slate-500 focus:outline-none focus:ring-2 focus:ring-teal-500 focus:border-teal-500"
                    placeholder={t('login.usernamePlaceholder', 'Enter your username')}
                  />
                </div>
              </div>

              <div>
                <label htmlFor="login-password" className="block text-xs font-semibold text-slate-300 uppercase tracking-wider mb-2">
                  {t('login.password', 'Password')}
                </label>
                <div className="relative">
                  <div className="absolute inset-y-0 left-0 pl-3 flex items-center pointer-events-none text-slate-400">
                    <Lock className="w-4 h-4" />
                  </div>
                  <input
                    id="login-password"
                    aria-label="Password"
                    type="password"
                    required
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    className="block w-full pl-10 pr-3 py-2.5 bg-slate-900/80 border border-slate-700 rounded-lg text-sm text-white placeholder-slate-500 focus:outline-none focus:ring-2 focus:ring-teal-500 focus:border-teal-500"
                    placeholder=""
                  />
                </div>
              </div>

              <button
                type="submit"
                disabled={loading}
                className="w-full flex justify-center py-2.5 px-4 border border-transparent rounded-lg shadow-sm text-sm font-semibold text-slate-950 bg-teal-400 hover:bg-teal-300 focus:outline-none focus:ring-2 focus:ring-offset-2 focus:ring-teal-500 disabled:opacity-50 transition cursor-pointer"
              >
                {loading ? t('login.authenticating', 'Authenticating...') : t('login.signIn', 'Sign In')}
              </button>

              <p className="mt-4 text-center text-xs text-slate-500">
                {t('login.contactAdmin', 'Contact your administrator for access')}
              </p>
            </form>
          ) : (
            <form className="space-y-5" onSubmit={handlePasswordChangeSubmit}>
              <div className="p-3 bg-amber-500/10 border border-amber-500/30 rounded-lg text-amber-300 text-xs flex items-start gap-2">
                <KeyRound className="w-4 h-4 mt-0.5 flex-shrink-0" />
                <div>
                  <span className="font-semibold block mb-0.5">Password Change Required</span>
                  You must set a new secure password before accessing the system.
                </div>
              </div>

              <div>
                <label htmlFor="login-new-password" className="block text-xs font-semibold text-slate-300 uppercase tracking-wider mb-2">
                  New Password (min 8 characters)
                </label>
                <input
                  id="login-new-password"
                  type="password"
                  required
                  value={newPassword}
                  onChange={(e) => setNewPassword(e.target.value)}
                  className="block w-full px-3 py-2.5 bg-slate-900/80 border border-slate-700 rounded-lg text-sm text-white placeholder-slate-500 focus:outline-none focus:ring-2 focus:ring-teal-500 focus:border-teal-500"
                  placeholder="Enter new password"
                />
              </div>

              <div>
                <label htmlFor="login-confirm-password" className="block text-xs font-semibold text-slate-300 uppercase tracking-wider mb-2">
                  Confirm New Password
                </label>
                <input
                  id="login-confirm-password"
                  type="password"
                  required
                  value={confirmPassword}
                  onChange={(e) => setConfirmPassword(e.target.value)}
                  className="block w-full px-3 py-2.5 bg-slate-900/80 border border-slate-700 rounded-lg text-sm text-white placeholder-slate-500 focus:outline-none focus:ring-2 focus:ring-teal-500 focus:border-teal-500"
                  placeholder="Repeat new password"
                />
              </div>

              <button
                type="submit"
                disabled={loading}
                className="w-full flex justify-center py-2.5 px-4 border border-transparent rounded-lg shadow-sm text-sm font-semibold text-slate-950 bg-teal-400 hover:bg-teal-300 focus:outline-none focus:ring-2 focus:ring-offset-2 focus:ring-teal-500 disabled:opacity-50 transition cursor-pointer"
              >
                {loading ? 'Updating Password...' : 'Save Password & Continue'}
              </button>
            </form>
          )}
        </div>
      </div>
    </div>
  );
};

export default Login;
