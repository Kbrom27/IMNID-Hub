import React, { lazy, Suspense } from 'react';
import { useParams, useSearchParams } from 'react-router-dom';
import { Spinner } from '../ui';

const ServerManagementIndex = lazy(() => import('./server-management/ServerManagementIndex'));
const DbBackupPage = lazy(() => import('./server-management/DbBackupPage'));

const SUBPAGES = {
  'db-backup': DbBackupPage,
  backup: DbBackupPage,
  backups: DbBackupPage,
};

const SubViewFallback = () => (
  <div className="min-h-[40vh] flex flex-col items-center justify-center p-8 text-slate-400 gap-2.5">
    <Spinner size="lg" />
    <span className="text-xs font-semibold tracking-wider uppercase text-slate-500">
      Loading Server Management...
    </span>
  </div>
);

const ServerManagementPage = () => {
  const { feature } = useParams();
  const [searchParams] = useSearchParams();
  const tab = searchParams.get('tab');

  const TargetPage = SUBPAGES[feature] || SUBPAGES[tab] || ServerManagementIndex;
  return (
    <Suspense fallback={<SubViewFallback />}>
      <TargetPage />
    </Suspense>
  );
};

export default ServerManagementPage;
