import React, { createContext, useContext, useState, useCallback, useRef } from 'react';
import { AlertTriangle } from 'lucide-react';
import { Button, Modal } from '../ui';

const NavigationGuardContext = createContext({
  isDirty: false,
  message: '',
  setDirtyState: () => {},
  confirmNavigation: (e, proceed) => {
    if (typeof proceed === 'function') proceed();
  },
});

export const NavigationGuardProvider = ({ children }) => {
  const [guardState, setGuardState] = useState({
    isDirty: false,
    message: 'You have unsaved changes. Are you sure you want to leave?',
  });
  const [pendingAction, setPendingAction] = useState(null);
  const bypassRef = useRef(false);

  const setDirtyState = useCallback((dirty, message) => {
    setGuardState((prev) => {
      const nextMsg = message || prev.message;
      if (prev.isDirty === Boolean(dirty) && prev.message === nextMsg) return prev;
      return { isDirty: Boolean(dirty), message: nextMsg };
    });
  }, []);

  const confirmNavigation = useCallback(
    (e, proceed) => {
      if (!guardState.isDirty || bypassRef.current) {
        if (typeof proceed === 'function') proceed();
        return true;
      }
      if (e && typeof e.preventDefault === 'function') {
        e.preventDefault();
      }
      setPendingAction(() => proceed);
      return false;
    },
    [guardState.isDirty]
  );

  const handleDiscardAndLeave = () => {
    const fn = pendingAction;
    setPendingAction(null);
    bypassRef.current = true;
    setGuardState((prev) => ({ ...prev, isDirty: false }));
    setTimeout(() => {
      bypassRef.current = false;
    }, 50);
    if (typeof fn === 'function') fn();
  };

  return (
    <NavigationGuardContext.Provider
      value={{
        isDirty: guardState.isDirty,
        message: guardState.message,
        setDirtyState,
        confirmNavigation,
      }}
    >
      {children}
      <Modal
        isOpen={Boolean(pendingAction)}
        onClose={() => setPendingAction(null)}
        title="Unsaved Changes"
        size="sm"
        footer={
          <>
            <Button variant="secondary" size="sm" onClick={() => setPendingAction(null)}>
              Stay & Keep Editing
            </Button>
            <Button variant="danger" size="sm" onClick={handleDiscardAndLeave}>
              Discard & Leave
            </Button>
          </>
        }
      >
        <div className="flex items-start gap-3 p-3.5 rounded-lg bg-amber-50 dark:bg-amber-950/40 border border-amber-200 dark:border-amber-800 text-xs text-amber-900 dark:text-amber-200 leading-relaxed">
          <AlertTriangle className="w-4 h-4 text-amber-600 dark:text-amber-400 shrink-0 mt-0.5" />
          <span>{guardState.message}</span>
        </div>
      </Modal>
    </NavigationGuardContext.Provider>
  );
};

export const useNavigationGuard = () => useContext(NavigationGuardContext);
export default NavigationGuardContext;
