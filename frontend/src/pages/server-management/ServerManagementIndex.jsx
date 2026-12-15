import React, { useState, useEffect, useCallback } from 'react';
import {
  Server,
  HardDrive,
  RotateCcw,
  Database,
  RefreshCw,
  CheckCircle2,
  AlertTriangle,
  FolderOpen,
  Clock,
} from 'lucide-react';
import {
  PageHeader,
  Card,
  CardHeader,
  CardTitle,
  CardDescription,
  CardContent,
  Button,
  Badge,
  OperationsTable,
} from '../../ui';
import HubModuleCard from '../../components/HubModuleCard';
import { useAuth } from '../../context/AuthContext';
import { fetchWithCache, readQueryCache } from '../../utils/queryCache';

const SERVER_TOOLS = [
  {
    id: 'db-backup',
    title: 'Database Backup',
    tag: 'OpenMRS 3 + Bahmni',
    description:
      'Schedule automated backups (.sql.gz or .sql), run one-click dumps, manage retention, and download archives for OpenMRS 3 and Bahmni (Local or SSH).',
    icon: HardDrive,
    accent: 'sky',
    path: '/server-management/db-backup',
  },
  {
    id: 'db-restore',
    title: 'Database Restore',
    tag: 'Safe Restore',
    description:
      'Safely restore OpenMRS 3 or Bahmni databases from saved server backups or uploaded .sql/.sql.gz files with automatic pre-restore safety snapshots.',
    icon: RotateCcw,
    accent: 'amber',
    path: '/server-management/db-restore',
  },
];

const ServerManagementIndex = () => {
  const { authHeader } = useAuth();
  const [statusData, setStatusData] = useState(null);
  const [scheduleCount, setScheduleCount] = useState(0);
  const [loadingStatus, setLoadingStatus] = useState(true);
  const [recentJobs, setRecentJobs] = useState(() => readQueryCache('jobs:server_management') || []);

  const loadOverview = useCallback(async () => {
    setLoadingStatus(true);
    try {
      const [statusRes, schedRes] = await Promise.all([
        fetch('/api/server-management/openmrs/status', { headers: authHeader() }),
        fetch('/api/server-management/backups/schedules', { headers: authHeader() }),
      ]);
      if (statusRes.ok) {
        setStatusData(await statusRes.json());
      }
      if (schedRes.ok) {
        const sJson = await schedRes.json();
        setScheduleCount((sJson.schedules || []).filter((s) => s.enabled).length);
      }
    } catch (err) {
      console.error('Failed to inspect OpenMRS 3 server status:', err);
    } finally {
      setLoadingStatus(false);
    }
  }, [authHeader]);

  useEffect(() => {
    loadOverview();
    fetchWithCache('jobs:server_management', async () => {
      const res = await fetch('/api/jobs?limit=50', { headers: authHeader() });
      if (!res.ok) return null;
      const data = await res.json();
      const list = Array.isArray(data) ? data : data?.jobs || [];
      return list
        .filter((j) => (j.module || '') === 'server_management' || (j.action || '').includes('backup'))
        .slice(0, 5);
    })
      .then((filtered) => {
        if (filtered) setRecentJobs(filtered);
      })
      .catch(() => {});
  }, [authHeader, loadOverview]);

  const stack = statusData?.stack_containers || [];
  const dbContainer = statusData?.db_container;

  return (
    <div className="space-y-6 w-full">
      <PageHeader
        hero
        accent="sky"
        icon={<Server className="w-5 h-5" />}
        title="Server Management"
        subtitle="Manage OpenMRS 3 and Bahmni server operations, container health, automated database backups, and safe database restore."
        breadcrumbs={[
          { label: 'Overview', to: '/' },
          { label: 'Server Management', to: '/server-management' },
        ]}
        actions={
          <Button
            variant="secondary"
            size="sm"
            onClick={loadOverview}
            loading={loadingStatus}
            icon={<RefreshCw className="w-3.5 h-3.5" />}
          >
            Refresh Status
          </Button>
        }
      />

      {/* Server Tools */}
      <div className="space-y-4">
        <div className="flex items-center gap-2.5 pb-2 border-b border-slate-200/80 dark:border-slate-800/90">
          <div className="w-7 h-7 rounded-lg bg-gradient-to-br from-sky-500/15 to-blue-500/10 text-sky-600 dark:text-sky-400 border border-sky-200/80 dark:border-sky-800/70 flex items-center justify-center flex-shrink-0">
            <HardDrive className="w-4 h-4" />
          </div>
          <h2 className="text-base font-bold text-slate-900 dark:text-white tracking-tight">
            Backup &amp; Maintenance Tools
          </h2>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          {SERVER_TOOLS.map((tool) => (
            <HubModuleCard
              key={tool.id}
              to={tool.path}
              title={tool.title}
              description={tool.description}
              icon={tool.icon}
              accent={tool.accent || 'sky'}
              tag={tool.tag}
            />
          ))}
        </div>
      </div>

      {/* Live Local OpenMRS 3 Stack Summary */}
      <Card>
        <CardHeader className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2">
          <div>
            <CardTitle className="flex items-center gap-2">
              <Database className="w-4 h-4 text-sky-600 dark:text-sky-400" />
              Detected OpenMRS 3 Server Stack
            </CardTitle>
            <CardDescription>
              {statusData?.project_dir
                ? `Docker Compose stack at ${statusData.project_dir}`
                : 'Auto-detected Docker containers on this host'}
            </CardDescription>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <Badge variant={dbContainer?.running ? 'success' : 'warning'} dot>
              {dbContainer?.running
                ? `DB Online: ${dbContainer.name}`
                : statusData?.docker_available
                ? 'OpenMRS DB Not Running'
                : 'Docker Unavailable Locally'}
            </Badge>
            <Badge variant="info">
              <Clock className="w-3 h-3 mr-1 inline" />
              {scheduleCount} Active Backup Schedule{scheduleCount === 1 ? '' : 's'}
            </Badge>
            {statusData?.backup_directory?.free_human && (
              <Badge variant="neutral">
                <FolderOpen className="w-3 h-3 mr-1 inline" />
                {statusData.backup_directory.path}: {statusData.backup_directory.free_human} free
              </Badge>
            )}
          </div>
        </CardHeader>
        <CardContent>
          {stack.length > 0 ? (
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
              {stack.map((c) => (
                <div
                  key={c.name}
                  className="p-3.5 rounded-xl border border-slate-200/80 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-900/50 space-y-1.5"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs font-bold text-slate-900 dark:text-white truncate">
                      {c.service || c.name}
                    </span>
                    {c.running ? (
                      <CheckCircle2 className="w-4 h-4 text-emerald-500 shrink-0" />
                    ) : (
                      <AlertTriangle className="w-4 h-4 text-amber-500 shrink-0" />
                    )}
                  </div>
                  <p className="text-[11px] font-mono text-slate-600 dark:text-slate-400 truncate" title={c.name}>
                    {c.name}
                  </p>
                  <p className="text-[11px] text-slate-500 dark:text-slate-400 truncate" title={c.image}>
                    {c.image}
                  </p>
                  <p className="text-[11px] font-medium text-slate-600 dark:text-slate-300">{c.status}</p>
                </div>
              ))}
            </div>
          ) : (
            <div className="text-xs text-slate-500 dark:text-slate-400 py-3">
              {statusData?.docker_error
                ? `Local Docker inspection note: ${statusData.docker_error} — you can still back up a remote OpenMRS 3 server over SSH.`
                : 'No local OpenMRS 3 Docker containers were detected. Open the Database Backup tool to configure a custom container or Remote SSH server.'}
            </div>
          )}
        </CardContent>
      </Card>

      {/* Recent Server Management Jobs */}
      {recentJobs.length > 0 && (
        <OperationsTable
          title="Recent Server Operations"
          jobs={recentJobs}
          emptyMessage="No database backup or restore jobs recorded yet."
        />
      )}
    </div>
  );
};

export default ServerManagementIndex;
