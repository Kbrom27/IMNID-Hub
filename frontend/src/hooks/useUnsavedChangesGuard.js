import { useEffect } from 'react';

/**
 * useUnsavedChangesGuard
 * Warns the user via the browser beforeunload prompt when navigating away or closing
 * the tab while unsaved form changes are pending.
 */
export const useUnsavedChangesGuard = (isDirty, message = 'You have unsaved changes. Are you sure you want to leave?') => {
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
