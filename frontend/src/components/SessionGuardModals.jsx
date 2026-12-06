import React, { useState } from 'react';
import { Clock, LogOut, ShieldAlert, CheckCircle2 } from 'lucide-react';
import { Modal, Button, TextInput } from '../ui';
import { useAuth } from '../context/AuthContext';
import { useI18n } from '../context/I18nContext';

/**
 * SessionExpiryModal
 * Gives the user a 60-second countdown warning before inactivity auto-logout so
 * unsaved multi-step forms are never lost unexpectedly.
 */
export const SessionExpiryModal = ({ secondsRemaining, onExtend, onLogout }) => {
  const { t } = useI18n();
  const isOpen = typeof secondsRemaining === 'number' && secondsRemaining > 0;

  return (
    <Modal
      isOpen={isOpen}
      onClose={onExtend}
      title={t('session.expiringTitle', 'Session Expiring Soon')}
      description={t(
        'session.expiringDesc',
        'For security, inactive IMNID Hub sessions automatically lock after 10 minutes.'
      )}
      size="sm"
      footer={
        <>
          <Button variant="secondary" icon={<LogOut className="w-3.5 h-3.5" />} onClick={onLogout}>
            {t('session.signOutNow', 'Sign Out')}
          </Button>
          <Button variant="primary" icon={<Clock className="w-3.5 h-3.5" />} onClick={onExtend}>
            {t('session.staySignedIn', 'Stay Signed In')}
          </Button>
        </>
      }
    >
      <div className="flex items-center gap-3.5 p-3.5 rounded-xl bg-amber-50 dark:bg-amber-950/40 border border-amber-200 dark:border-amber-800">
        <div className="w-11 h-11 rounded-full bg-amber-100 dark:bg-amber-900/60 flex items-center justify-center font-mono font-extrabold text-amber-800 dark:text-amber-200 text-base shrink-0 tabular-nums">
          {secondsRemaining}s
        </div>
        <p className="text-xs text-amber-900 dark:text-amber-200 leading-relaxed">
          {t(
            'session.countdownBody',
            'Your session will close automatically when the timer reaches zero. Click "Stay Signed In" to continue without losing your work.'
          )}
        </p>
      </div>
    </Modal>
  );
};

/**
 * ForcePasswordChangeModal
 * Blocking gate enforced whenever an authenticated account has must_change_password === true.
 */
export const ForcePasswordChangeModal = () => {
  const { user, changePassword, logout } = useAuth();
  const { t } = useI18n();
  const [currentPassword, setCurrentPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);

  const isOpen = Boolean(user?.must_change_password);
  if (!isOpen) return null;

  const strengthScore =
    (newPassword.length >= 8 ? 1 : 0) +
    (/[A-Z]/.test(newPassword) && /[a-z]/.test(newPassword) ? 1 : 0) +
    (/\d/.test(newPassword) ? 1 : 0) +
    (/[^A-Za-z0-9]/.test(newPassword) ? 1 : 0);

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError('');
    if (newPassword.length < 8) {
      setError('New password must be at least 8 characters long.');
      return;
    }
    if (newPassword !== confirmPassword) {
      setError('New password and confirmation do not match.');
      return;
    }
    setSaving(true);
    try {
      await changePassword(currentPassword, newPassword);
      setCurrentPassword('');
      setNewPassword('');
      setConfirmPassword('');
    } catch (err) {
      setError(err.message || 'Could not update password.');
    } finally {
      setSaving(false);
    }
  };

  return (
    <Modal
      isOpen={isOpen}
      onClose={() => {}}
      title={t('session.forcePwTitle', 'Password Rotation Required')}
      description={t(
        'session.forcePwDesc',
        'An administrator requires you to set a new password before continuing.'
      )}
      size="sm"
    >
      <form onSubmit={handleSubmit} className="space-y-3.5">
        <div className="flex items-start gap-2.5 p-3 rounded-lg bg-amber-50 dark:bg-amber-950/40 border border-amber-200 dark:border-amber-800 text-xs text-amber-900 dark:text-amber-200">
          <ShieldAlert className="w-4 h-4 text-amber-600 dark:text-amber-400 shrink-0 mt-0.5" />
          <span>
            Account <strong>{user?.username}</strong> must set a personal password (minimum 8 characters) to unlock the workspace.
          </span>
        </div>

        {error && (
          <div
            role="alert"
            className="p-2.5 rounded-lg bg-rose-50 dark:bg-rose-950/40 border border-rose-200 dark:border-rose-800 text-xs text-rose-700 dark:text-rose-300 font-medium"
          >
            {error}
          </div>
        )}

        <TextInput
          label="Current / Temporary Password"
          type="password"
          required
          value={currentPassword}
          onChange={(e) => setCurrentPassword(e.target.value)}
        />

        <div className="space-y-1.5">
          <TextInput
            label="New Password (min 8 characters)"
            type="password"
            required
            value={newPassword}
            onChange={(e) => setNewPassword(e.target.value)}
            error={newPassword && newPassword.length < 8 ? 'Must be at least 8 characters' : undefined}
          />
          {newPassword.length > 0 && (
            <div className="flex items-center gap-1.5">
              {[1, 2, 3, 4].map((step) => (
                <span
                  key={step}
                  className={`h-1 flex-1 rounded-full transition-colors ${
                    strengthScore >= step
                      ? strengthScore >= 3
                        ? 'bg-emerald-500'
                        : strengthScore === 2
                        ? 'bg-amber-500'
                        : 'bg-rose-500'
                      : 'bg-slate-200 dark:bg-slate-700'
                  }`}
                />
              ))}
              <span className="text-[10px] font-semibold text-slate-500 dark:text-slate-400 ml-1">
                {strengthScore >= 3 ? 'Strong' : strengthScore === 2 ? 'Fair' : 'Weak'}
              </span>
            </div>
          )}
        </div>

        <TextInput
          label="Confirm New Password"
          type="password"
          required
          value={confirmPassword}
          onChange={(e) => setConfirmPassword(e.target.value)}
          error={confirmPassword && confirmPassword !== newPassword ? 'Passwords do not match' : undefined}
        />

        <div className="flex items-center justify-between pt-3 border-t border-slate-100 dark:border-slate-800">
          <Button type="button" variant="ghost" size="sm" onClick={() => logout()}>
            Sign Out
          </Button>
          <Button
            type="submit"
            variant="primary"
            size="sm"
            loading={saving}
            disabled={newPassword.length < 8 || newPassword !== confirmPassword || !currentPassword}
            icon={saving ? undefined : <CheckCircle2 className="w-3.5 h-3.5" />}
          >
            {t('session.savePwContinue', 'Save Password & Continue')}
          </Button>
        </div>
      </form>
    </Modal>
  );
};

export const SessionGuardController = () => {
  const { sessionWarningSeconds, extendSession, logout } = useAuth();
  return (
    <>
      <SessionExpiryModal
        secondsRemaining={sessionWarningSeconds}
        onExtend={extendSession}
        onLogout={() => logout()}
      />
      <ForcePasswordChangeModal />
    </>
  );
};

export default SessionGuardController;
