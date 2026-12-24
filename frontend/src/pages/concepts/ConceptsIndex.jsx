import React, { useState, useEffect } from 'react';
import { Layers, Server, Wand2 } from 'lucide-react';
import { PageHeader, OperationsTable } from '../../ui';
import HubModuleCard from '../../components/HubModuleCard';
import { useI18n } from '../../context/I18nContext';
import { useAuth } from '../../context/AuthContext';
import { fetchWithCache, readQueryCache } from '../../utils/queryCache';

const CONCEPTS_MODULES = [
  {
    id: 'openmrs-3x',
    title: 'OpenMRS 3.x Tools',
    description: 'Export O3 concepts, manage form JSON schemas, and run bulk O3 metadata packaging.',
    icon: Server,
    path: '/concepts/3x',
  },
  {
    id: 'legacy-21',
    title: 'Legacy 2.1 Tools',
    description: 'Bulk concept importer, Bahmni Forms 1.0/2.0 & LCG builders, skip rules, and SSH deployment.',
    icon: Layers,
    path: '/concepts/legacy21',
  },
  {
    id: 'form-designer',
    title: 'Form Designer & Rule Studio',
    description: 'Design forms, set field behaviors (dropdown, multi-select, mandatory, repeating), and apply skip rules to OpenMRS 3.x & Bahmni.',
    icon: Wand2,
    path: '/concepts/designer',
  },
];

const ConceptsIndex = () => {
  const { t } = useI18n();
  const { authHeader } = useAuth();
  const [recentJobs, setRecentJobs] = useState(() => readQueryCache('jobs:concepts') || []);

  useEffect(() => {
    fetchWithCache('jobs:concepts', async () => {
      const res = await fetch('/api/jobs?limit=50', { headers: authHeader() });
      if (!res.ok) return null;
      const data = await res.json();
      const list = Array.isArray(data) ? data : data?.jobs || [];
      return list.filter((j) => (j.module || '').includes('concept')).slice(0, 5);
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
        accent="violet"
        icon={<Layers className="w-5 h-5" />}
        title={t('concepts.title', 'Concepts & Forms')}
        subtitle={t(
          'concepts.subtitle',
          'Manage OpenMRS 3.x and Legacy Bahmni form schemas, concept sets, skip rules, and SSH config bundles.'
        )}
        breadcrumbs={[
          { label: t('nav.overview', 'Overview'), to: '/' },
          { label: t('concepts.title', 'Concepts & Forms'), to: '/concepts' },
        ]}
      />

      {/* Balanced 3-Column Standard Card Grid */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-4 sm:gap-5">
        {CONCEPTS_MODULES.map((item, idx) => (
          <HubModuleCard
            key={item.id}
            to={item.path}
            title={item.title}
            description={item.description}
            icon={item.icon}
            accent={idx === 0 ? 'violet' : idx === 1 ? 'amber' : 'teal'}
          />
        ))}
      </div>

      {/* Recent Module Jobs Table */}
      <OperationsTable
        jobs={recentJobs}
        title={t('concepts.recentOps', 'Recent Concepts & Forms Operations')}
        limit={8}
        showFilters={false}
      />
    </div>
  );
};

export default ConceptsIndex;
