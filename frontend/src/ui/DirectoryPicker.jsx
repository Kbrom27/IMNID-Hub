import React, { useState, useEffect, useRef, useMemo } from 'react';
import {
  FolderOpen,
  HardDrive,
  X,
  FileUp,
  Loader2,
} from 'lucide-react';
import Button from './Button';
import FieldLabel from './FieldLabel';
import {
  setStoredDirectoryHandle,
  clearStoredDirectoryHandle,
  useStoredDirectoryHandle,
} from '../utils/localFileSystem';

/**
 * DirectoryPicker Component
 *
 * Allows users to select an output directory anywhere on their computer by:
 * 1. Browsing their local computer folder via native OS Directory Picker (desktop)
 *    or browser File System Access API (Docker / remote).
 * 2. Typing or pasting any full folder path on their computer directly.
 * 3. Quick-selecting standard presets via one-click chips.
 */
const DirectoryPicker = ({
  value = '/data/exports',
  onChange,
  label = 'Output Directory',
  helperText,
  tooltip,
  description,
  className = '',
  presetDirs = null,
  allowFileUpload = false,
}) => {
  const [isUploading, setIsUploading] = useState(false);
  const [isBrowsing, setIsBrowsing] = useState(false);
  const [pickerNotice, setPickerNotice] = useState('');
  const storedFolder = useStoredDirectoryHandle();
  const [localFolderName, setLocalFolderName] = useState(() =>
    !allowFileUpload && storedFolder?.name ? storedFolder.name : ''
  );

  useEffect(() => {
    if (!allowFileUpload && storedFolder?.name && String(value || '').startsWith('[Local')) {
      setLocalFolderName(storedFolder.name);
    }
  }, [allowFileUpload, storedFolder, value]);

  const fileInputRef = useRef(null);
  const singleFileInputRef = useRef(null);

  const getAuthToken = () =>
    localStorage.getItem('imnid_token') ||
    localStorage.getItem('access_token') ||
    localStorage.getItem('token') ||
    '';

  const uploadFolderFiles = async (folderName, fileList) => {
    setIsUploading(true);
    try {
      const formData = new FormData();
      formData.append('folder_name', folderName);
      let count = 0;
      for (const item of fileList) {
        const fileObj = item.file || item;
        const rel = item.relPath || fileObj.webkitRelativePath || fileObj.name;
        formData.append('files', fileObj, rel);
        count++;
      }
      const token = getAuthToken();
      const res = await fetch('/api/concepts/upload-folder', {
        method: 'POST',
        headers: {
          Authorization: token ? `Bearer ${token}` : '',
        },
        body: formData,
      });
      if (res.ok) {
        const data = await res.json();
        const serverPath = data.folder_path || `/data/uploads/${folderName}`;
        setLocalFolderName(`${folderName} (${count} file${count === 1 ? '' : 's'} uploaded)`);
        setPickerNotice('');
        onChange(serverPath);
        setIsUploading(false);
        return true;
      } else {
        const errData = await res.json().catch(() => null);
        const errMsg = errData?.detail || `Upload failed with HTTP ${res.status}`;
        console.error('Folder upload failed:', errMsg);
        alert(`Failed to upload folder files to server: ${errMsg}`);
      }
    } catch (err) {
      console.error('Folder upload error:', err);
      alert(`Folder upload error: ${err.message || err}`);
    }
    setIsUploading(false);
    return false;
  };

  const collectFilesFromHandle = async (handle, path = '') => {
    const collected = [];
    for await (const entry of handle.values()) {
      const relPath = path ? `${path}/${entry.name}` : entry.name;
      if (entry.kind === 'file') {
        try {
          const file = await entry.getFile();
          collected.push({ file, relPath });
        } catch (e) {
          console.warn('Cannot read file:', entry.name, e);
        }
      } else if (entry.kind === 'directory') {
        try {
          const subFiles = await collectFilesFromHandle(entry, relPath);
          collected.push(...subFiles);
        } catch (e) {
          console.warn('Cannot read directory:', entry.name, e);
        }
      }
    }
    return collected;
  };

  // Browse local folder on the user's computer (supports saving anywhere on the computer)
  const handleBrowseLocal = async () => {
    setPickerNotice('');

    if (!allowFileUpload) {
      // 1. On local desktop (non-Docker localhost), open native OS folder picker so users
      //    can choose ANY folder on the computer (including Desktop, Documents, D:\, etc.)
      const host = typeof window !== 'undefined' ? window.location.hostname : '';
      const isLocalhost = host === 'localhost' || host === '127.0.0.1' || host === '::1';
      if (isLocalhost) {
        setIsBrowsing(true);
        try {
          const token = getAuthToken();
          const res = await fetch('/api/v1/interop/browse-local-folder', {
            method: 'POST',
            headers: {
              'Content-Type': 'application/json',
              ...(token ? { Authorization: `Bearer ${token}` } : {}),
            },
            body: JSON.stringify({
              initial_dir: value && !String(value).startsWith('[Local') ? value : '',
            }),
          });
          if (res.ok) {
            const data = await res.json();
            if (data && data.available) {
              setIsBrowsing(false);
              if (data.path) {
                clearStoredDirectoryHandle();
                setLocalFolderName('');
                onChange(data.path);
              }
              return;
            }
          }
        } catch (nativeErr) {
          console.warn('Native folder picker unavailable, falling back to browser picker:', nativeErr);
        } finally {
          setIsBrowsing(false);
        }
      }

      // 2. Browser File System Access API fallback (Docker / remote / non-native)
      if (typeof window !== 'undefined' && 'showDirectoryPicker' in window) {
        try {
          const dirHandle = await window.showDirectoryPicker({ mode: 'readwrite' });
          if (dirHandle && dirHandle.name) {
            if (typeof dirHandle.requestPermission === 'function') {
              try {
                await dirHandle.requestPermission({ mode: 'readwrite' });
              } catch (permErr) {
                console.warn('Could not request readwrite permission:', permErr);
              }
            }
            setStoredDirectoryHandle(dirHandle, dirHandle.name);
            setLocalFolderName(dirHandle.name);
            onChange(`[Local Folder] ${dirHandle.name}`);
            return;
          }
        } catch (err) {
          if (err?.name === 'AbortError') {
            return;
          }
          if (err?.name === 'SecurityError') {
            setPickerNotice(
              'Your browser blocks direct access to top-level system folders (like Desktop or Documents). Create/select a subfolder inside it, paste the full folder path directly into the box above, or use "Save to Folder..." after the job completes.'
            );
            return;
          }
          console.warn('Directory picker error:', err);
          setPickerNotice(
            'Could not open the browser folder picker. You can type or paste any folder path directly into the box above, or click "Save to Folder..." when the job completes.'
          );
          return;
        }
      } else {
        setPickerNotice(
          'Your browser does not support folder picking over this connection. Type or paste any full folder path into the box above, or use "Save to Folder..." / "Download" when the job completes.'
        );
      }
      return;
    }

    // Upload / Import source folder mode (e.g. schemas, concept trees)
    if (typeof window !== 'undefined' && 'showDirectoryPicker' in window) {
      try {
        // IMPORTANT: Do NOT overwrite storedDirectoryHandle (which belongs to Output Destination).
        const dirHandle = await window.showDirectoryPicker({ mode: 'read' });
        if (dirHandle && dirHandle.name) {
          const files = await collectFilesFromHandle(dirHandle);
          if (files.length > 0) {
            const ok = await uploadFolderFiles(dirHandle.name, files);
            if (ok) return;
          } else {
            alert(`No files were found in "${dirHandle.name}". Please pick a folder containing CSV or concept files.`);
            return;
          }
        }
      } catch (err) {
        if (err?.name === 'AbortError') {
          return;
        }
        fileInputRef.current?.click();
        return;
      }
    }
    if (fileInputRef.current) {
      fileInputRef.current.click();
    }
  };

  const handleFileInputChange = async (e) => {
    const fileList = e.target.files;
    if (fileList && fileList.length > 0) {
      const relativePath = fileList[0].webkitRelativePath || '';
      const folderName = relativePath.split('/')[0] || 'uploaded_folder';
      const ok = await uploadFolderFiles(folderName, Array.from(fileList));
      if (!ok) {
        const resolved = `/data/uploads/${folderName}`;
        setLocalFolderName(folderName);
        onChange(resolved);
      }
    }
    e.target.value = '';
  };

  const handleSingleFileChange = async (e) => {
    const file = e.target.files?.[0];
    if (file) {
      setIsUploading(true);
      try {
        const formData = new FormData();
        formData.append('file', file);
        const token = getAuthToken();
        const res = await fetch('/api/concepts/upload', {
          method: 'POST',
          headers: {
            Authorization: token ? `Bearer ${token}` : '',
          },
          body: formData,
        });
        if (res.ok) {
          const data = await res.json();
          const serverPath = data.filepath || `/data/uploads/${file.name}`;
          setLocalFolderName(`${file.name} (uploaded)`);
          onChange(serverPath);
        } else {
          const errData = await res.json().catch(() => null);
          alert(`File upload failed: ${errData?.detail || res.status}`);
        }
      } catch (err) {
        console.error('File upload error:', err);
        alert(`File upload error: ${err.message || err}`);
      }
      setIsUploading(false);
    }
    e.target.value = '';
  };

  const handleSelectPreset = (dirPath) => {
    onChange(dirPath);
    setLocalFolderName('');
    setPickerNotice('');
    if (!allowFileUpload) {
      clearStoredDirectoryHandle();
    }
  };

  const commonPresets = useMemo(() => {
    if (presetDirs && Array.isArray(presetDirs) && presetDirs.length > 0) {
      return presetDirs.map((p) => {
        if (typeof p === 'string') {
          const parts = p.split('/').filter(Boolean);
          const label = parts.length > 1 ? parts.slice(-2).join('/') : (parts[0] || p);
          return { label, path: p };
        }
        return p;
      });
    }
    return [
      { label: 'Default', path: '/data/exports' },
      { label: 'Bahmni', path: '/data/exports/bahmni' },
      { label: 'O3', path: '/data/exports/o3' },
      { label: 'Data Export', path: '/data/exports/data-export' },
      { label: 'Analysis', path: '/data/exports/analysis' },
    ];
  }, [presetDirs]);

  return (
    <div className={`space-y-1.5 ${className}`}>
      {/* Hidden file input for browsers without showDirectoryPicker (folder) */}
      <input
        ref={fileInputRef}
        type="file"
        webkitdirectory="true"
        directory="true"
        multiple
        className="hidden"
        onChange={handleFileInputChange}
      />

      {/* Hidden single file input for .json and .zip files */}
      <input
        ref={singleFileInputRef}
        type="file"
        accept=".json,.zip"
        className="hidden"
        onChange={handleSingleFileChange}
      />

      {/* Label and Source indicator */}
      <div className="flex items-center justify-between">
        <FieldLabel
          label={label}
          tooltip={tooltip || description || helperText}
          leadingIcon={<FolderOpen className="w-4 h-4 text-teal-600 dark:text-teal-400 shrink-0" />}
        />
        {isUploading ? (
          <span className="text-xs font-semibold text-teal-600 dark:text-teal-400 flex items-center gap-1.5 bg-teal-50 dark:bg-teal-950/40 px-2.5 py-1 rounded-lg animate-pulse">
            <Loader2 className="w-3.5 h-3.5 animate-spin" />
            Uploading to server...
          </span>
        ) : localFolderName ? (
          <span className="text-xs font-semibold text-emerald-600 dark:text-emerald-400 flex items-center gap-1.5 bg-emerald-50 dark:bg-emerald-950/40 px-2.5 py-1 rounded-lg border border-emerald-500/20">
            <HardDrive className="w-3.5 h-3.5" />
            <span>Local: {localFolderName}</span>
            <button
              type="button"
              onClick={() => {
                setLocalFolderName('');
                if (!allowFileUpload) {
                  clearStoredDirectoryHandle();
                }
                onChange('/data/exports');
              }}
              className="text-slate-400 hover:text-rose-500 transition-colors ml-1"
              title="Clear local folder selection"
            >
              <X className="w-3.5 h-3.5" />
            </button>
          </span>
        ) : null}
      </div>

      {/* Main Input + Browse Controls */}
      <div className="relative">
        <div className="flex items-center gap-2">
          {/* Output path display / editable input */}
          <div className="relative flex-1">
            <input
              type="text"
              value={value || ''}
              onChange={(e) => {
                onChange(e.target.value);
                setLocalFolderName('');
                setPickerNotice('');
                if (!allowFileUpload) {
                  clearStoredDirectoryHandle();
                }
              }}
              placeholder={
                allowFileUpload
                  ? '/data/schemas'
                  : 'Enter any folder path on your computer or click Browse Local...'
              }
              className="w-full h-11 px-3.5 pl-10 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-900 dark:text-slate-100 text-sm font-mono font-medium focus:outline-none focus:ring-2 focus:ring-teal-500 focus:border-transparent transition-colors"
            />
            <FolderOpen className="w-4 h-4 text-slate-400 absolute left-3.5 top-3.5 pointer-events-none" />
          </div>

          {/* Browse Local Folder Button */}
          <Button
            type="button"
            variant="secondary"
            size="md"
            icon={
              isUploading || isBrowsing ? (
                <Loader2 className="w-4 h-4 animate-spin text-teal-600" />
              ) : (
                <HardDrive className="w-4 h-4 text-teal-600 dark:text-teal-400" />
              )
            }
            onClick={handleBrowseLocal}
            disabled={isUploading || isBrowsing}
            title={
              allowFileUpload
                ? 'Browse folder on your local computer to upload'
                : 'Choose any output folder on your computer'
            }
            className="shrink-0 font-medium text-slate-700 dark:text-slate-200"
          >
            {isUploading ? 'Uploading...' : isBrowsing ? 'Opening...' : 'Browse Local...'}
          </Button>

          {/* Browse File Button (only for upload/import contexts) */}
          {allowFileUpload && (
            <Button
              type="button"
              variant="secondary"
              size="md"
              icon={<FileUp className="w-4 h-4 text-teal-600 dark:text-teal-400" />}
              onClick={() => singleFileInputRef.current?.click()}
              disabled={isUploading}
              title="Upload a single schema JSON or ZIP file from computer"
              className="shrink-0 font-medium text-slate-700 dark:text-slate-200"
            >
              Upload File...
            </Button>
          )}
        </div>
      </div>

      {helperText && (
        <p className="text-xs text-slate-500 dark:text-slate-400">{helperText}</p>
      )}

      {pickerNotice && (
        <p className="text-xs text-amber-700 dark:text-amber-300 bg-amber-50 dark:bg-amber-950/30 border border-amber-200 dark:border-amber-800 rounded-lg px-2.5 py-1.5">
          {pickerNotice}
        </p>
      )}

      {/* Preset Chips Bar for 1-Click Selection (min 28px height, 12px text) */}
      <div className="flex flex-wrap items-center gap-2 pt-1">
        <span className="text-xs font-semibold text-slate-500 dark:text-slate-400">Presets:</span>
        {commonPresets.map((preset) => {
          const isSelected = value === preset.path;
          return (
            <button
              key={preset.path}
              type="button"
              onClick={() => handleSelectPreset(preset.path)}
              className={`min-h-[28px] px-3 py-1 rounded-lg text-xs font-semibold transition-colors flex items-center shadow-2xs ${
                isSelected
                  ? 'bg-teal-100 dark:bg-teal-900/60 text-teal-800 dark:text-teal-200 border border-teal-300 dark:border-teal-700 font-bold'
                  : 'bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 hover:bg-slate-200 dark:hover:bg-slate-700 border border-slate-200 dark:border-slate-700/60'
              }`}
            >
              {preset.label}
            </button>
          );
        })}
      </div>
    </div>
  );
};

export default DirectoryPicker;
