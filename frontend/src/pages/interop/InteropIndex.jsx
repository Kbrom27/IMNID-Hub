import React, { useState, useEffect } from 'react';
import { ArrowLeftRight, Database, Activity, Clock } from 'lucide-react';
import { PageHeader, OperationsTable } from '../../ui';
import HubModuleCard from '../../components/HubModuleCard';
import { useI18n } from '../../context/I18nContext';
import { useAuth } from '../../context/AuthContext';
import { fetchWithCache, readQueryCache } from '../../utils/queryCache';

const INTEROP_MODULES = [
  {
    id: 'o3',
    title: 'OpenMRS 3 Pipeline',
    description: 'FHIR & REST extraction, transformation, and synced Tracker imports from OpenMRS 3.x.',
    icon: ArrowLeftRight,
    path: '/interop/o3',
  },
  {
    id: 'bahmni',
    title: 'Bahmni Pipeline',
    description: 'Bahmni EMR patient extraction, maternal-neonate mapping, and DHIS2 Tracker sync.',
    icon: Database,
    path: '/interop/bahmni',
  },
  {
    id: 'scheduler',
    title: 'Sync Scheduler',
    description: 'Automated daily or weekly schedules with live outcomes for Bahmni and OpenMRS 3.',
    icon: Clock,
    path: '/interop/scheduler',
  },
  {
    id: 'mediator',
    title: 'Mediator & Checkpoints',
    description: 'Inspect FastAPI sync mediator status, resumable checkpoints, and FHIR SHR logs.',
    icon: Activity,
    path: '/interop/mediator',
  },
];

const InteropIndex = () => {
  const { t } = useI18n();
  const { authHeader } = useAuth();
  const [recentJobs, setRecentJobs] = useState(() => readQueryCache('jobs:interop') || []);

  useEffect(() => {
    fetchWithCache('jobs:interop', async () => {
      const res = await fetch('/api/jobs?limit=50', { headers: authHeader() });
      if (!res.ok) return null;
      const data = await res.json();
      const list = Array.isArray(data) ? data : data?.jobs || [];
      return list.filter((j) => (j.module || '').includes('interop')).slice(0, 5);
    })
      .then((filtered) => {
        if (filtered) setRecentJobs(filtered);
      })
      .catch((e) => console.error(e));
  }, [authHeader]);

  return (
    <div className="space-y-6 w-full">
      <PageHeader
        hero
        accent="teal"
        icon={<ArrowLeftRight className="w-5 h-5" />}
        title={t('interop.title', 'EMR-DHIS2 Tracker Interoperability')}
        subtitle={t(
          'interop.subtitle',
          'Extract, transform, validate, schedule, and sync maternal and neonatal data from OpenMRS 3 & Bahmni.'
        )}
        breadcrumbs={[
          { label: t('nav.overview', 'Overview'), to: '/' },
          { label: t('nav.interoperability', 'Pipelines'), to: '/interop' },
        ]}
      />

      {/* Hub Cards Grid */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4 sm:gap-5">
        {INTEROP_MODULES.map((item, idx) => (
          <HubModuleCard
            key={item.id}
            to={item.path}
            title={item.title}
            description={item.description}
            icon={item.icon}
            accent={['teal', 'blue', 'violet', 'emerald'][idx % 4]}
          />
        ))}
      </div>

      {/* Recent Module Jobs Table */}
      <OperationsTable
        jobs={recentJobs}
        title={t('interop.recentOps', 'Recent Interoperability Operations')}
        limit={5}
        showFilters={false}
      />
    </div>
  );
};

export default InteropIndex;
