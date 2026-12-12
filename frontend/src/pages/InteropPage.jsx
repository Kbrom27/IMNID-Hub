import React, { lazy, Suspense } from 'react';
import { useParams, useSearchParams } from 'react-router-dom';
import { Spinner } from '../ui';

const InteropIndex = lazy(() => import('./interop/InteropIndex'));
const BahmniPage = lazy(() => import('./interop/BahmniPage'));
const Openmrs3Page = lazy(() => import('./interop/Openmrs3Page'));
const MediatorPage = lazy(() => import('./interop/MediatorPage'));
const SchedulerPage = lazy(() => import('./interop/SchedulerPage'));

const SUBPAGES = {
  bahmni: BahmniPage,
  o3: Openmrs3Page,
  scheduler: SchedulerPage,
  schedules: SchedulerPage,
  mediator: MediatorPage,
};

const SubViewFallback = () => (
  <div className="min-h-[40vh] flex flex-col items-center justify-center p-8 text-slate-400 gap-2.5">
    <Spinner size="lg" />
    <span className="text-xs font-semibold tracking-wider uppercase text-slate-500">
      Loading pipeline...
    </span>
  </div>
);

const InteropPage = () => {
  const { feature } = useParams();
  const [searchParams] = useSearchParams();
  const tab = searchParams.get('tab');

  const TargetPage = SUBPAGES[feature] || SUBPAGES[tab] || InteropIndex;
  return (
    <Suspense fallback={<SubViewFallback />}>
      <TargetPage />
    </Suspense>
  );
};

export default InteropPage;
