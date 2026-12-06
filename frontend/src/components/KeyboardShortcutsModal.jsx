import React, { useEffect, useState } from 'react';
import { Keyboard } from 'lucide-react';
import { Modal, Button } from '../ui';
import { useI18n } from '../context/I18nContext';

const isTypingTarget = (target) => {
  if (!target) return false;
  const tag = (target.tagName || '').toUpperCase();
  return tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || target.isContentEditable;
};

/**
 * KeyboardShortcutsModal
 * Opens via `?` keypress (when not typing in a form field) or the `imnid:open-shortcuts` event.
 */
const KeyboardShortcutsModal = () => {
  const { t } = useI18n();
  const [isOpen, setIsOpen] = useState(false);

  useEffect(() => {
    const onKeyDown = (e) => {
      if (e.metaKey || e.ctrlKey || e.altKey) return;
      if (e.key === '?' && !isTypingTarget(e.target)) {
        e.preventDefault();
        setIsOpen((prev) => !prev);
      }
    };
    const onCustomOpen = () => setIsOpen(true);

    window.addEventListener('keydown', onKeyDown);
    window.addEventListener('imnid:open-shortcuts', onCustomOpen);
    return () => {
      window.removeEventListener('keydown', onKeyDown);
      window.removeEventListener('imnid:open-shortcuts', onCustomOpen);
    };
  }, []);

  const shortcuts = [
    {
      keys: ['Ctrl', 'K'],
      label: t('shortcuts.commandPalette', 'Open Command Palette (quick search across modules & tools)'),
    },
    {
      keys: ['?'],
      label: t('shortcuts.showGuide', 'Toggle this Keyboard Shortcuts reference'),
    },
    {
      keys: ['['],
      label: t('shortcuts.toggleSidebar', 'Collapse or expand the left navigation sidebar'),
    },
    {
      keys: ['Esc'],
      label: t('shortcuts.closeOverlay', 'Close active modal, dialog, or command palette'),
    },
    {
      keys: ['←', '→'],
      label: t('shortcuts.resizeSidebar', 'Resize sidebar when the divider handle is focused (Home/End for min/max)'),
    },
  ];

  return (
    <Modal
      isOpen={isOpen}
      onClose={() => setIsOpen(false)}
      title={t('shortcuts.title', 'Keyboard Shortcuts')}
      description={t('shortcuts.subtitle', 'Navigate IMNID Hub faster without lifting your hands off the keyboard.')}
      size="sm"
      footer={
        <Button variant="primary" size="sm" onClick={() => setIsOpen(false)}>
          {t('common.close', 'Close')}
        </Button>
      }
    >
      <div className="space-y-2">
        <div className="flex items-center gap-2 text-xs text-slate-500 dark:text-slate-400 pb-1">
          <Keyboard className="w-4 h-4 text-teal-600 dark:text-teal-400" />
          <span>{t('shortcuts.globalNavigation', 'Global Navigation & Controls')}</span>
        </div>
        <div className="divide-y divide-slate-100 dark:divide-slate-800 border border-slate-200 dark:border-slate-800 rounded-xl overflow-hidden">
          {shortcuts.map((item, idx) => (
            <div
              key={idx}
              className="flex items-center justify-between gap-4 px-3.5 py-2.5 bg-white dark:bg-slate-900/60"
            >
              <span className="text-xs text-slate-700 dark:text-slate-200">{item.label}</span>
              <div className="flex items-center gap-1 shrink-0">
                {item.keys.map((k, kIdx) => (
                  <React.Fragment key={k}>
                    {kIdx > 0 && <span className="text-[10px] text-slate-400">+</span>}
                    <kbd className="px-2 py-0.5 text-[11px] font-mono font-semibold text-slate-700 dark:text-slate-200 bg-slate-100 dark:bg-slate-800 border border-slate-300 dark:border-slate-700 rounded shadow-2xs">
                      {k}
                    </kbd>
                  </React.Fragment>
                ))}
              </div>
            </div>
          ))}
        </div>
      </div>
    </Modal>
  );
};

export default KeyboardShortcutsModal;
