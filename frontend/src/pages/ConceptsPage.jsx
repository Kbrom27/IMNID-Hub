import React, { lazy, Suspense } from 'react';
import { useParams, useSearchParams } from 'react-router-dom';
import { Spinner } from '../ui';

const ConceptsIndex = lazy(() => import('./concepts/ConceptsIndex'));
const Openmrs3xToolsPage = lazy(() => import('./concepts/Openmrs3xToolsPage'));
const Legacy21ToolsPage = lazy(() => import('./concepts/Legacy21ToolsPage'));
const FormDesignerPage = lazy(() => import('./concepts/FormDesignerPage'));

const SUBPAGES = {
  '3x': Openmrs3xToolsPage,
  'openmrs-3x': Openmrs3xToolsPage,
  '3.x': Openmrs3xToolsPage,
  legacy21: Legacy21ToolsPage,
  'legacy-21': Legacy21ToolsPage,
  legacy: Legacy21ToolsPage,
  designer: FormDesignerPage,
  'form-designer': FormDesignerPage,
};

const SubViewFallback = () => (
  <div className="min-h-[40vh] flex flex-col items-center justify-center p-8 text-slate-400 gap-2.5">
    <Spinner size="lg" />
    <span className="text-xs font-semibold tracking-wider uppercase text-slate-500">
      Loading concepts workspace...
    </span>
  </div>
);

const ConceptsPage = () => {
  const { feature } = useParams();
  const [searchParams] = useSearchParams();
  const tab = searchParams.get('tab');

  const TargetPage = SUBPAGES[feature] || SUBPAGES[tab] || ConceptsIndex;
  return (
    <Suspense fallback={<SubViewFallback />}>
      <TargetPage />
    </Suspense>
  );
};

export default ConceptsPage;
