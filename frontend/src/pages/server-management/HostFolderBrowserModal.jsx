import React, { useState, useEffect, useCallback } from 'react';
import {
  FolderOpen,
  FolderUp,
  FolderPlus,
  HardDrive,
  ChevronRight,
  Lock,
  Monitor,
  ArrowRight,
  Check,
  X,
  Loader2,
} from 'lucide-react';
import { Button, FieldLabel, Modal } from '../../ui';
import { extractErrorMessage } from '../../utils/errors';

const WIN_DRIVE_RE = /^[A-Za-z]:(?:[\\/]|$)/;
const WIN_UNC_RE = /^\\\\[^\\]+\\[^\\]+/;

export function stripMatchingQuotes(raw) {
  const s = String(raw || '').trim();
  if (s.length >= 2 && s[0] === s[s.length - 1] && (s[0] === '"' || s[0] === "'")) {
    return s.slice(1, -1).trim();
  }
  return s;
}

/**
 * Validate a host directory path across Linux, macOS, and Windows.
 * Accepts ANY absolute or home-relative (`~/...`) folder on the computer where IMNID Hub runs.
 */
export function validateHostDirectoryPath(dirVal, hostInfo = null) {
  const clean = stripMatchingQuotes(dirVal);
  if (!clean) {
    const example = hostInfo?.default_backup_dir || '/home/backup';
    return {
      valid: false,
      normalized: '',
      error: `Enter a folder path on this computer (for example ${example}).`,
    };
  }
  if (clean.toLowerCase().startsWith('[local')) {
    const example = hostInfo?.default_backup_dir || '/home/backup';
    return {
      valid: false,
      normalized: clean,
      error: `Browser-only "[Local Folder]" selections cannot run in background schedules. Enter or browse a full path on this host (for example ${example}).`,
    };
  }

  const isPosix = clean.startsWith('/');
  const isHome = clean === '~' || clean.startsWith('~/') || clean.startsWith('~\\');
  const isWinDrive = WIN_DRIVE_RE.test(clean);
  const isWinUnc = WIN_UNC_RE.test(clean);

  const hostOs = hostInfo?.os || '';
  if (hostOs === 'windows') {
    if (isWinDrive || isWinUnc || isHome) {
      return { valid: true, normalized: clean, error: '' };
    }
    return {
      valid: false,
      normalized: clean,
      error: `IMNID Hub is running on Windows — enter a Windows folder path (for example ${
        hostInfo?.default_backup_dir || 'C:\\IMNID-Backups'
      } or D:\\Backups).`,
    };
  }

  if (hostOs === 'linux' || hostOs === 'macos') {
    if (isPosix || isHome) {
      return { valid: true, normalized: clean, error: '' };
    }
    if (isWinDrive || isWinUnc) {
      return {
        valid: false,
        normalized: clean,
        error: `IMNID Hub is running on ${hostInfo?.os_label || 'Linux'} (${
          hostInfo?.hostname || 'this host'
        }). Backups save to the computer where IMNID Hub is installed — enter a path on this machine (e.g. ${
          hostInfo?.default_backup_dir || '/home/backup'
        }).`,
      };
    }
    return {
      valid: false,
      normalized: clean,
      error: `Enter an absolute path on this host (for example ${
        hostInfo?.default_backup_dir || '/home/backup'
      } or ~/backups).`,
    };
  }

  if (isPosix || isHome || isWinDrive || isWinUnc) {
    return { valid: true, normalized: clean, error: '' };
  }
  return {
    valid: false,
    normalized: clean,
    error: 'Enter a full folder path on this computer (for example /home/backup, ~/backups, or D:\\Backups).',
  };
}

function joinHostPath(basePath, childName, isWindows = false) {
  const sep = isWindows ? '\\' : '/';
  const trimmedBase = String(basePath || '').replace(/[\\/]+$/, '');
  const trimmedChild = String(childName || '').replace(/^[\\/]+|[\\/]+$/g, '');
  if (!trimmedBase) return isWindows ? trimmedChild : `/${trimmedChild}`;
  if (!trimmedChild) return trimmedBase;
  return `${trimmedBase}${sep}${trimmedChild}`;
}

const HostFolderBrowserModal = ({
  isOpen,
  onClose,
  initialPath = '',
  onSelectPath,
  authHeader,
  title = 'Select Backup Folder on This Computer',
  accent = 'sky',
  allowCreateFolder = true,
  hostInfo: initialHostInfo = null,
  showToast = null,
}) => {
  const [browser, setBrowser] = useState({
    loading: false,
    current_path: initialPath || initialHostInfo?.default_backup_dir || '/home/backup',
    display_path: initialPath || initialHostInfo?.default_backup_dir || '/home/backup',
    parent_path: null,
    is_virtual_root: false,
    writable: true,
    directories: [],
    shortcuts: [],
    requested_path: '',
    requested_exists: true,
    host_info: initialHostInfo,
    error: '',
  });
  const [pathInput, setPathInput] = useState(initialPath || '');
  const [showHidden, setShowHidden] = useState(false);
  const [creatingFolder, setCreatingFolder] = useState(false);
  const [newFolderName, setNewFolderName] = useState('');
  const [savingFolder, setSavingFolder] = useState(false);
  const [pickingNative, setPickingNative] = useState(false);
  const [nativeUnavailable, setNativeUnavailable] = useState(false);

  const isLocalBrowser =
    typeof window !== 'undefined' &&
    ['localhost', '127.0.0.1', '::1'].includes(window.location.hostname);

  const activeHost = browser.host_info || initialHostInfo;
  const isWindows = Boolean(activeHost?.is_windows || activeHost?.os === 'windows');

  const loadDirectory = useCallback(
    async (pathToOpen, hiddenFlag = showHidden) => {
      setBrowser((prev) => ({ ...prev, loading: true, error: '' }));
      try {
        const clean = stripMatchingQuotes(pathToOpen || '');
        const safeTarget = clean.toLowerCase().startsWith('[local') ? '' : clean;
        const params = new URLSearchParams();
        if (safeTarget) params.set('path', safeTarget);
        if (hiddenFlag) params.set('show_hidden', 'true');
        const res = await fetch(`/api/server-management/filesystem/list?${params.toString()}`, {
          headers: authHeader ? authHeader() : {},
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) {
          throw new Error(extractErrorMessage(data, 'Could not list directories on this host'));
        }
        const curr = data.current_path || safeTarget || '/home/backup';
        setBrowser({
          loading: false,
          current_path: curr,
          display_path: data.display_path || curr,
          parent_path: data.parent_path || null,
          is_virtual_root: Boolean(data.is_virtual_root),
          writable: Boolean(data.writable),
          directories: data.directories || [],
          shortcuts: data.shortcuts || [],
          requested_path: data.requested_path || '',
          requested_exists: data.requested_exists !== false,
          host_info: data.host_info || initialHostInfo || null,
          error: data.error || '',
        });
        if (!data.is_virtual_root) {
          setPathInput(data.requested_exists === false && data.requested_path ? data.requested_path : curr);
        } else {
          setPathInput('');
        }
      } catch (err) {
        setBrowser((prev) => ({ ...prev, loading: false, error: err.message || 'Could not browse host folders' }));
      }
    },
    [authHeader, initialHostInfo, showHidden]
  );

  useEffect(() => {
    if (isOpen) {
      setCreatingFolder(false);
      setNewFolderName('');
      loadDirectory(initialPath || initialHostInfo?.default_backup_dir || '', showHidden);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isOpen]);

  const handleGoToPath = (e) => {
    e?.preventDefault?.();
    const trimmed = stripMatchingQuotes(pathInput);
    if (!trimmed) return;
    loadDirectory(trimmed, showHidden);
  };

  const handleCreateSubfolder = async (e) => {
    e?.preventDefault?.();
    const folderClean = String(newFolderName || '').trim();
    if (!folderClean || browser.is_virtual_root) return;
    const fullNewPath =
      folderClean.startsWith('/') || WIN_DRIVE_RE.test(folderClean) || WIN_UNC_RE.test(folderClean)
        ? folderClean
        : joinHostPath(browser.current_path, folderClean, isWindows);

    setSavingFolder(true);
    try {
      const res = await fetch('/api/server-management/filesystem/mkdir', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...(authHeader ? authHeader() : {}) },
        body: JSON.stringify({ path: fullNewPath }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(extractErrorMessage(data, 'Could not create folder'));
      }
      setCreatingFolder(false);
      setNewFolderName('');
      showToast?.(`Created folder: ${data.path || fullNewPath}`, 'success');
      await loadDirectory(data.path || fullNewPath, showHidden);
    } catch (err) {
      setBrowser((prev) => ({ ...prev, error: err.message || 'Could not create folder' }));
    } finally {
      setSavingFolder(false);
    }
  };

  const handleCreateRequestedPath = async () => {
    if (!browser.requested_path) return;
    setSavingFolder(true);
    try {
      const res = await fetch('/api/server-management/filesystem/mkdir', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...(authHeader ? authHeader() : {}) },
        body: JSON.stringify({ path: browser.requested_path }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(extractErrorMessage(data, 'Could not create folder'));
      }
      const created = data.path || browser.requested_path;
      showToast?.(`Created folder: ${created}`, 'success');
      onSelectPath(created);
      onClose();
    } catch (err) {
      setBrowser((prev) => ({ ...prev, error: err.message || 'Could not create folder' }));
    } finally {
      setSavingFolder(false);
    }
  };

  const handleNativePicker = async () => {
    setPickingNative(true);
    try {
      const res = await fetch('/api/server-management/filesystem/pick-native', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...(authHeader ? authHeader() : {}) },
        body: JSON.stringify({
          initial_dir: browser.is_virtual_root ? '' : browser.current_path,
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (res.ok && data?.available) {
        if (data.path) {
          onSelectPath(data.path);
          onClose();
        }
      } else {
        setNativeUnavailable(true);
        showToast?.('System folder dialog is unavailable on this headless host — browse folders directly below.', 'info');
      }
    } catch {
      setNativeUnavailable(true);
    } finally {
      setPickingNative(false);
    }
  };

  const accentHover =
    accent === 'amber'
      ? 'hover:bg-amber-50 dark:hover:bg-amber-950/40'
      : 'hover:bg-sky-50 dark:hover:bg-sky-950/40';
  const iconColor = accent === 'amber' ? 'text-amber-500' : 'text-sky-500';

  const typedValidation = validateHostDirectoryPath(pathInput, activeHost);
  const canUseTypedCustom =
    Boolean(pathInput.trim()) &&
    typedValidation.valid &&
    !browser.is_virtual_root &&
    typedValidation.normalized !== browser.current_path;

  return (
    <Modal isOpen={isOpen} onClose={onClose} title={title} size="md">
      <div className="space-y-3">
        {/* Host machine banner */}
        <div className="flex flex-wrap items-center justify-between gap-2 px-3 py-2 rounded-lg bg-slate-50 dark:bg-slate-900/70 border border-slate-200/80 dark:border-slate-800 text-xs text-slate-600 dark:text-slate-300">
          <span className="flex items-center gap-1.5 min-w-0">
            <Monitor className={`w-3.5 h-3.5 shrink-0 ${iconColor}`} />
            <span className="truncate">
              Browsing{' '}
              <strong className="text-slate-900 dark:text-white">
                {activeHost?.hostname || 'this host'}
              </strong>
              {activeHost?.os_label ? ` (${activeHost.os_label})` : ''} — any writable folder can be used.
            </span>
          </span>
          {isLocalBrowser && !nativeUnavailable && (
            <Button
              type="button"
              size="sm"
              variant="secondary"
              loading={pickingNative}
              onClick={handleNativePicker}
              icon={<FolderOpen className="w-3.5 h-3.5" />}
            >
              OS Dialog
            </Button>
          )}
        </div>

        {/* Direct path entry bar */}
        <form onSubmit={handleGoToPath} className="flex items-center gap-2">
          <input
            type="text"
            aria-label="Go to folder path"
            value={pathInput}
            onChange={(e) => setPathInput(e.target.value)}
            placeholder={isWindows ? 'C:\\IMNID-Backups or D:\\Backups' : '/home/backup or /mnt/usb/backups'}
            className="flex-1 min-w-0 h-9 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-xs font-mono text-slate-900 dark:text-slate-100 focus:outline-none focus:ring-2 focus:ring-sky-500/30 focus:border-sky-500"
          />
          <Button type="submit" size="sm" variant="secondary" icon={<ArrowRight className="w-3.5 h-3.5" />}>
            Go
          </Button>
        </form>

        {/* Quick shortcuts (Root /, All Drives, Home, Desktop, Mounted Drives, etc.) */}
        {browser.shortcuts.length > 0 && (
          <div className="flex flex-wrap gap-1.5">
            {browser.shortcuts.map((sc) => (
              <button
                key={sc.path}
                type="button"
                onClick={() => loadDirectory(sc.path, showHidden)}
                className={`px-2.5 py-1 rounded-lg text-[11px] font-medium bg-slate-100 dark:bg-slate-800 ${accentHover} text-slate-700 dark:text-slate-300 border border-slate-200 dark:border-slate-700 transition-colors cursor-pointer`}
              >
                {sc.label}
              </button>
            ))}
          </div>
        )}

        {/* Current folder bar + Up / New Folder / Hidden toggle */}
        <div className="flex flex-wrap items-center justify-between gap-2 p-2.5 rounded-lg bg-slate-50 dark:bg-slate-900 border border-slate-200 dark:border-slate-800">
          <div className="flex items-center gap-2 min-w-0 flex-1">
            <span className="font-mono text-xs font-semibold text-slate-800 dark:text-slate-200 truncate">
              {browser.display_path || browser.current_path}
            </span>
            {!browser.is_virtual_root && !browser.writable && (
              <span
                title="IMNID Hub may not have write permission to this folder"
                className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded text-[10px] font-semibold bg-amber-100 text-amber-800 dark:bg-amber-950/60 dark:text-amber-300 shrink-0"
              >
                <Lock className="w-2.5 h-2.5" />
                Read-only
              </span>
            )}
          </div>
          <div className="flex items-center gap-1.5 shrink-0">
            {allowCreateFolder && !browser.is_virtual_root && (
              <Button
                type="button"
                size="sm"
                variant="ghost"
                onClick={() => setCreatingFolder((v) => !v)}
                icon={<FolderPlus className="w-3.5 h-3.5" />}
              >
                New Folder
              </Button>
            )}
            {browser.parent_path && (
              <Button
                type="button"
                size="sm"
                variant="ghost"
                onClick={() => loadDirectory(browser.parent_path, showHidden)}
                icon={<FolderUp className="w-3.5 h-3.5" />}
              >
                Up
              </Button>
            )}
          </div>
        </div>

        {/* Inline New Folder creator */}
        {creatingFolder && !browser.is_virtual_root && (
          <form
            onSubmit={handleCreateSubfolder}
            className="flex items-center gap-2 p-2.5 rounded-lg bg-sky-50/70 dark:bg-sky-950/25 border border-sky-200 dark:border-sky-800/70"
          >
            <input
              type="text"
              aria-label="New folder name"
              autoFocus
              value={newFolderName}
              onChange={(e) => setNewFolderName(e.target.value)}
              placeholder="Enter new folder name (e.g. emr-backups)"
              className="flex-1 min-w-0 h-8 px-2.5 rounded-md border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-xs font-mono text-slate-900 dark:text-slate-100 focus:outline-none focus:ring-2 focus:ring-sky-500/30"
            />
            <Button
              type="submit"
              size="sm"
              variant="primary"
              loading={savingFolder}
              disabled={!newFolderName.trim()}
              icon={<Check className="w-3.5 h-3.5" />}
            >
              Create
            </Button>
            <Button
              type="button"
              size="sm"
              variant="ghost"
              onClick={() => {
                setCreatingFolder(false);
                setNewFolderName('');
              }}
            >
              <X className="w-3.5 h-3.5" />
            </Button>
          </form>
        )}

        {/* Notice when typed path does not exist yet */}
        {!browser.requested_exists && browser.requested_path && (
          <div className="flex flex-wrap items-center justify-between gap-2 p-2.5 rounded-lg bg-amber-50/80 dark:bg-amber-950/30 border border-amber-200 dark:border-amber-800/70 text-xs text-amber-900 dark:text-amber-200">
            <span className="truncate">
              <span className="font-mono font-semibold">{browser.requested_path}</span> does not exist yet.
            </span>
            <div className="flex items-center gap-1.5 shrink-0">
              {allowCreateFolder && (
                <Button
                  type="button"
                  size="sm"
                  variant="primary"
                  loading={savingFolder}
                  onClick={handleCreateRequestedPath}
                >
                  Create &amp; Use
                </Button>
              )}
              <Button
                type="button"
                size="sm"
                variant="secondary"
                onClick={() => {
                  onSelectPath(browser.requested_path);
                  onClose();
                }}
              >
                Use Path Anyway
              </Button>
            </div>
          </div>
        )}

        {browser.error && <p className="text-xs text-rose-600 dark:text-rose-400">{browser.error}</p>}

        {/* Directory / drive list */}
        <div className="max-h-64 overflow-y-auto divide-y divide-slate-100 dark:divide-slate-800 border border-slate-200 dark:border-slate-800 rounded-xl">
          {browser.loading ? (
            <div className="py-8 text-center text-xs text-slate-400">Loading folders...</div>
          ) : browser.directories.length === 0 ? (
            <div className="py-6 text-center text-xs text-slate-400">
              No subfolders inside this directory.
            </div>
          ) : (
            browser.directories.map((d) => (
              <button
                key={d.path}
                type="button"
                onClick={() => loadDirectory(d.path, showHidden)}
                className="w-full px-3 py-2 text-left flex items-center justify-between gap-2 hover:bg-slate-50 dark:hover:bg-slate-800/70 transition-colors cursor-pointer"
              >
                <span className="flex items-center gap-2 text-xs font-mono text-slate-800 dark:text-slate-200 truncate">
                  {d.is_drive ? (
                    <HardDrive className={`w-3.5 h-3.5 shrink-0 ${iconColor}`} />
                  ) : (
                    <FolderOpen className={`w-3.5 h-3.5 shrink-0 ${iconColor}`} />
                  )}
                  <span className="truncate">{d.name}</span>
                  {d.writable === false && (
                    <Lock className="w-3 h-3 text-slate-400 shrink-0" title="Read-only folder" />
                  )}
                </span>
                <ChevronRight className="w-3.5 h-3.5 text-slate-400 shrink-0" />
              </button>
            ))
          )}
        </div>

        {/* Footer: Hidden toggle + Cancel / Use */}
        <div className="flex flex-wrap items-center justify-between gap-2 pt-2">
          {!isWindows ? (
            <label className="inline-flex items-center gap-1.5 text-[11px] text-slate-500 dark:text-slate-400 cursor-pointer select-none">
              <input
                type="checkbox"
                checked={showHidden}
                onChange={(e) => {
                  const next = e.target.checked;
                  setShowHidden(next);
                  loadDirectory(browser.current_path, next);
                }}
                className="rounded border-slate-300 dark:border-slate-600"
              />
              Show hidden folders
            </label>
          ) : (
            <span />
          )}

          <div className="flex items-center gap-2">
            <Button type="button" size="sm" variant="ghost" onClick={onClose}>
              Cancel
            </Button>
            <Button
              type="button"
              size="sm"
              variant="primary"
              disabled={browser.is_virtual_root && !canUseTypedCustom}
              onClick={() => {
                const chosen = canUseTypedCustom ? typedValidation.normalized : browser.current_path;
                if (!chosen || chosen === '__DRIVES__') return;
                onSelectPath(chosen);
                onClose();
              }}
            >
              {browser.is_virtual_root
                ? 'Select a Drive Above'
                : `Use ${canUseTypedCustom ? typedValidation.normalized : browser.current_path}`}
            </Button>
          </div>
        </div>
      </div>
    </Modal>
  );
};

export const HostDirectoryInput = ({
  id,
  name,
  label = 'Backup Folder',
  tooltip,
  value = '',
  onChange,
  onSelectPath,
  onBlurValid,
  authHeader,
  hostInfo = null,
  presets = [],
  placeholder = '/home/backup',
  allowCreateFolder = true,
  modalTitle = 'Select Backup Folder',
  accent = 'sky',
  extraActions = null,
  showToast = null,
}) => {
  const [modalOpen, setModalOpen] = useState(false);
  const [browsingNative, setBrowsingNative] = useState(false);

  const check = validateHostDirectoryPath(value, hostInfo);
  const isLocalBrowser =
    typeof window !== 'undefined' &&
    ['localhost', '127.0.0.1', '::1'].includes(window.location.hostname);

  const commitPath = (nextPath) => {
    onChange?.(nextPath);
    onSelectPath?.(nextPath);
  };

  /**
   * Matches DirectoryPicker's "Browse Local..." UX:
   * 1. On localhost desktop (Windows, macOS, Ubuntu Desktop — even under systemd), opens the native OS
   *    file explorer directly so the user navigates to ANY folder and gets the genuine absolute path.
   * 2. On headless servers or remote browsers accessing IMNID Hub over LAN, automatically opens
   *    HostFolderBrowserModal so the user navigates every drive & directory on the host machine.
   */
  const handleBrowseLocal = async () => {
    if (isLocalBrowser) {
      setBrowsingNative(true);
      try {
        const res = await fetch('/api/server-management/filesystem/pick-native', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', ...(authHeader ? authHeader() : {}) },
          body: JSON.stringify({
            initial_dir: check.valid ? check.normalized : '',
          }),
        });
        const data = await res.json().catch(() => ({}));
        if (res.ok && data?.available) {
          if (data.path) {
            commitPath(data.path);
          }
          return;
        }
      } catch {
        // Fall through cleanly to HostFolderBrowserModal
      } finally {
        setBrowsingNative(false);
      }
    }
    setModalOpen(true);
  };

  const iconAccent = accent === 'amber' ? 'text-amber-600 dark:text-amber-400' : 'text-teal-600 dark:text-teal-400';

  return (
    <div className="space-y-1.5">
      <div className="flex flex-wrap items-center justify-between gap-2 min-h-[20px]">
        <div className="flex flex-wrap items-center gap-2">
          <FieldLabel
            htmlFor={id}
            label={label}
            tooltip={tooltip}
            leadingIcon={<FolderOpen className={`w-4 h-4 shrink-0 ${iconAccent}`} />}
          />
          {hostInfo?.hostname && (
            <span className="px-2 py-0.5 rounded-md text-[10px] font-semibold bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 border border-slate-200/80 dark:border-slate-700/80">
              Host: {hostInfo.hostname} ({hostInfo.os_label})
            </span>
          )}
        </div>
        {presets.length > 0 && (
          <div className="flex flex-wrap items-center gap-1">
            {presets.slice(0, 3).map((preset) => {
              const active = value === preset.path;
              return (
                <button
                  key={preset.path}
                  type="button"
                  onClick={() => commitPath(preset.path)}
                  title={preset.path}
                  className={`px-2 py-0.5 rounded-md text-[10px] font-semibold transition-colors cursor-pointer border ${
                    active
                      ? 'bg-teal-100 dark:bg-teal-900/60 text-teal-800 dark:text-teal-200 border-teal-300 dark:border-teal-700'
                      : 'bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 hover:bg-slate-200 dark:hover:bg-slate-700 border-slate-200/70 dark:border-slate-700/60'
                  }`}
                >
                  {preset.label}
                </button>
              );
            })}
          </div>
        )}
      </div>

      <div className="flex items-center gap-2">
        <div className="relative flex-1 min-w-0">
          <input
            id={id}
            name={name}
            type="text"
            autoComplete="off"
            value={value || ''}
            onChange={(e) => onChange?.(e.target.value)}
            onBlur={() => {
              const c = validateHostDirectoryPath(value, hostInfo);
              if (c.valid) {
                if (c.normalized !== value) onChange?.(c.normalized);
                onBlurValid?.(c.normalized);
              }
            }}
            placeholder={placeholder}
            className={`w-full h-[42px] px-3.5 pl-10 rounded-xl border bg-white dark:bg-slate-900/90 text-slate-900 dark:text-slate-100 text-sm font-mono font-medium shadow-[0_1px_2px_rgba(15,23,42,0.03)] focus:outline-none focus:ring-4 transition-all ${
              !check.valid
                ? 'border-rose-400 dark:border-rose-600 focus:border-rose-500 focus:ring-rose-500/15'
                : 'border-slate-200/90 dark:border-slate-700/90 hover:border-slate-300 dark:hover:border-slate-600 focus:border-teal-500 focus:ring-teal-500/15'
            }`}
          />
          <FolderOpen className="w-4 h-4 text-slate-400 absolute left-3.5 top-1/2 -translate-y-1/2 pointer-events-none" />
        </div>

        <Button
          type="button"
          variant="secondary"
          size="md"
          disabled={browsingNative}
          onClick={handleBrowseLocal}
          title="Navigate to any folder on the computer where IMNID Hub is installed"
          icon={
            browsingNative ? (
              <Loader2 className={`w-4 h-4 animate-spin ${iconAccent}`} />
            ) : (
              <HardDrive className={`w-4 h-4 ${iconAccent}`} />
            )
          }
          className="shrink-0 font-medium text-slate-700 dark:text-slate-200"
        >
          {browsingNative ? 'Opening...' : 'Browse Local...'}
        </Button>

        {extraActions}
      </div>

      {!check.valid && (
        <p className="text-xs font-semibold text-rose-600 dark:text-rose-400">{check.error}</p>
      )}

      <HostFolderBrowserModal
        isOpen={modalOpen}
        onClose={() => setModalOpen(false)}
        initialPath={value || placeholder}
        onSelectPath={commitPath}
        authHeader={authHeader}
        title={modalTitle}
        accent={accent}
        allowCreateFolder={allowCreateFolder}
        hostInfo={hostInfo}
        showToast={showToast}
      />
    </div>
  );
};

export default HostFolderBrowserModal;
