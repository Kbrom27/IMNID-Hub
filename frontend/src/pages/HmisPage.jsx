import React, { lazy, Suspense } from 'react';
import { useParams, useSearchParams } from 'react-router-dom';
import { Spinner } from '../ui';

const HmisIndex = lazy(() => import('./hmis/HmisIndex'));
const HmisRmhReportPage = lazy(() => import('./hmis/HmisRmhReportPage'));
const HmisNchReportPage = lazy(() => import('./hmis/HmisNchReportPage'));
const NicuRegisterPage = lazy(() => import('./hmis/NicuRegisterPage'));
const DeliveryRegisterPage = lazy(() => import('./hmis/DeliveryRegisterPage'));
const MohAggregatePage = lazy(() => import('./hmis/MohAggregatePage'));

const SUBPAGES = {
  'rmh-report': HmisRmhReportPage,
  'nch-report': HmisNchReportPage,
  'nicu-register': NicuRegisterPage,
  'delivery-register': DeliveryRegisterPage,
  'moh-aggregate': MohAggregatePage,
  rmh: HmisRmhReportPage,
  nh: HmisNchReportPage,
  nicu: NicuRegisterPage,
  delivery: DeliveryRegisterPage,
};

const SubViewFallback = () => (
  <div className="min-h-[40vh] flex flex-col items-center justify-center p-8 text-slate-400 gap-2.5">
    <Spinner size="lg" />
    <span className="text-xs font-semibold tracking-wider uppercase text-slate-500">
      Loading HMIS report...
    </span>
  </div>
);

const HmisPage = () => {
  const { feature } = useParams();
  const [searchParams] = useSearchParams();
  const tab = searchParams.get('tab');

  const TargetPage = SUBPAGES[feature] || SUBPAGES[tab] || HmisIndex;
  return (
    <Suspense fallback={<SubViewFallback />}>
      <TargetPage />
    </Suspense>
  );
};

export default HmisPage;
