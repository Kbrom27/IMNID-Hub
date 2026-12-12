import { useEffect } from 'react';
import { useNavigationGuard } from '../context/NavigationGuardContext';

/**
 * useUnsavedChangesGuard
 * Protects against both browser tab closes (`beforeunload`) and in-app SPA navigation
 * via NavigationGuardContext whenever unsaved changes are active.
 */
export const useUnsavedChangesGuard = (
  isDirty,
  message = 'You have unsaved changes. Are you sure you want to leave?'
) => {
  const { setDirtyState } = useNavigationGuard();

  useEffect(() => {
    setDirtyState(Boolean(isDirty), message);
    return () => setDirtyState(false);
  }, [isDirty, message, setDirtyState]);

  useEffect(() => {
    if (!isDirty) return undefined;
    const handleBeforeUnload = (e) => {
      e.preventDefault();
      e.returnValue = message;
      return message;
    };
    window.addEventListener('beforeunload', handleBeforeUnload);
    return () => window.removeEventListener('beforeunload', handleBeforeUnload);
  }, [isDirty, message]);
};

export default useUnsavedChangesGuard;
