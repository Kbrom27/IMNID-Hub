import React, { useRef, useState } from 'react';
import { UploadCloud } from 'lucide-react';
import { FieldLabel } from '../../ui';
import { useToast } from '../../ui/ToastProvider';
import { useAuth } from '../../context/AuthContext';

/**
 * FileUploadField Component
 * Allows browsing local files to upload to Hub server or typing a server file path directly.
 */
export const FileUploadField = ({
  label,
  value,
  onChange,
  accept = '.csv',
  placeholder = 'Select or upload file...',
  hint,
  tooltip,
  description,
  disabled = false,
}) => {
  const fileInputRef = useRef(null);
  const [uploading, setUploading] = useState(false);
  const { showToast } = useToast();
  const { authHeader, isViewer } = useAuth();
  const isDisabled = disabled || isViewer;

  const handleFile = async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setUploading(true);
    const formData = new FormData();
    formData.append('file', file);
    try {
      const res = await fetch('/api/v1/interop/upload', {
        method: 'POST',
        headers: authHeader(),
        body: formData,
      });
      if (res.ok) {
        const data = await res.json();
        onChange(data.filepath);
        showToast(`Uploaded "${file.name}" to server`, 'success');
      } else {
        const err = await res.json().catch(() => ({}));
        const detail = Array.isArray(err.detail)
          ? err.detail.map((d) => d.msg || JSON.stringify(d)).join('; ')
          : err.detail;
        showToast(`Upload error: ${detail || 'Server error'}`, 'error');
      }
    } catch (err) {
      showToast(`Upload error: ${String(err)}`, 'error');
    } finally {
      setUploading(false);
      e.target.value = '';
    }
  };

  return (
    <div className="space-y-1.5">
      <div className="flex justify-between items-center">
        <FieldLabel
          label={label}
          tooltip={tooltip || description || hint}
        />
      </div>
      <div className="flex items-center gap-2">
        <input
          type="text"
          aria-label={label}
          value={value}
          disabled={isDisabled}
          onChange={(e) => onChange(e.target.value)}
          placeholder={placeholder}
          className="flex-1 h-[42px] text-sm font-mono font-medium border border-slate-200/90 dark:border-slate-700/90 hover:border-slate-300 dark:hover:border-slate-600 rounded-xl px-3.5 bg-white dark:bg-slate-900/90 text-slate-900 dark:text-slate-100 shadow-[0_1px_2px_rgba(15,23,42,0.03)] focus:outline-none focus:ring-4 focus:border-teal-500 focus:ring-teal-500/15 transition-all disabled:opacity-60"
        />
        <input
          type="file"
          ref={fileInputRef}
          aria-label={`Upload file for ${label}`}
          accept={accept}
          onChange={handleFile}
          className="hidden"
        />
        <button
          type="button"
          onClick={() => fileInputRef.current?.click()}
          disabled={uploading || isDisabled}
          className="h-[42px] px-4 bg-white hover:bg-slate-50 dark:bg-slate-800/90 dark:hover:bg-slate-800 border border-slate-200/90 dark:border-slate-700/80 hover:border-slate-300 rounded-xl text-sm font-semibold text-slate-800 dark:text-slate-200 shadow-[0_1px_2px_rgba(15,23,42,0.04)] flex items-center gap-2 transition shrink-0 cursor-pointer disabled:opacity-50 disabled:cursor-not-allowed"
        >
          <UploadCloud className={`w-4 h-4 text-teal-600 dark:text-teal-400 ${uploading ? 'animate-bounce' : ''}`} />
          <span>{uploading ? 'Uploading...' : 'Browse / Upload'}</span>
        </button>
      </div>
    </div>
  );
};

export default FileUploadField;
