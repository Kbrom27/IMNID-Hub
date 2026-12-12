import React, { useState, useEffect } from 'react';
import { FileSpreadsheet, Baby, Layers, BarChart2, BookOpen } from 'lucide-react';
import { PageHeader, OperationsTable } from '../../ui';
import HubModuleCard from '../../components/HubModuleCard';
import { useI18n } from '../../context/I18nContext';
import { useAuth } from '../../context/AuthContext';
import { fetchWithCache, readQueryCache } from '../../utils/queryCache';

const HMIS_GROUPS = [
  {
    id: 'reports',
    title: 'Monthly Aggregate Reports',
    icon: BarChart2,
    tools: [
      {
        id: 'rmh-report',
        title: 'HMIS RMH Report (01.2)',
        description: 'Reproductive & Maternal Health monthly report with on-screen preview and Excel/DHIS2 export.',
        icon: BarChart2,
        path: '/hmis/rmh-report',
      },
      {
        id: 'nch-report',
        title: 'HMIS NCH Report (04.2)',
        description: 'Neonatal & Child Health NICU monthly indicators with live sheet preview before saving.',
        icon: Baby,
        path: '/hmis/nch-report',
      },
      {
        id: 'moh-aggregate',
        title: 'MOH Aggregate Report Exporter',
        description: 'Pull and package multi-facility MOH DHIS2 aggregate datasets for national reporting.',
        icon: Layers,
        path: '/hmis/moh-aggregate',
      },
    ],
  },
  {
    id: 'registers',
    title: 'Inpatient Registers & Tallies',
    icon: BookOpen,
    tools: [
      {
        id: 'nicu-register',
        title: 'NICU Register (26-Column)',
        description: 'Newborn inpatient admission, intervention, and discharge tallies with pre-save table preview.',
        icon: BookOpen,
        path: '/hmis/nicu-register',
      },
      {
        id: 'delivery-register',
        title: 'Delivery Register (34-Column)',
        description: 'Maternal labor, delivery outcome, and obstetric tallies inspectable before local export.',
        icon: FileSpreadsheet,
        path: '/hmis/delivery-register',
      },
    ],
  },
];

const HmisIndex = () => {
  const { t } = useI18n();
  const { authHeader } = useAuth();
  const [recentJobs, setRecentJobs] = useState(() => readQueryCache('jobs:hmis') || []);

  useEffect(() => {
    fetchWithCache('jobs:hmis', async () => {
      const res = await fetch('/api/jobs?limit=50', { headers: authHeader() });
      if (!res.ok) return null;
      const data = await res.json();
      const list = Array.isArray(data) ? data : data?.jobs || [];
      return list
        .filter((j) => (j.module || '').includes('hmis') || (j.action || '').includes('hmis'))
        .slice(0, 5);
    })
      .then((filtered) => {
        if (filtered) setRecentJobs(filtered);
      })
      .catch((e) => console.error(e));
  }, [authHeader]);

  return (
    <div className="space-y-6 w-full">
      <PageHeader
        title={t('hmis.title', 'HMIS Reporting & Analytics')}
        subtitle={t(
          'hmis.subtitle',
          'Generate, preview on-screen, and export monthly RMH/NCH HMIS reports and inpatient registers.'
        )}
        breadcrumbs={[
          { label: t('nav.overview', 'Overview'), to: '/' },
          { label: t('nav.hmisReporting', 'HMIS Reporting'), to: '/hmis' },
        ]}
      />

      {/* HMIS Tool Groups */}
      <div className="space-y-8">
        {HMIS_GROUPS.map((group) => {
          const GroupIcon = group.icon;
          return (
            <div key={group.id} className="space-y-4">
              <div className="flex items-center gap-2.5 pb-2 border-b border-slate-200 dark:border-slate-800">
                <div className="w-7 h-7 rounded-lg bg-teal-50 dark:bg-teal-950/60 flex items-center justify-center text-teal-600 dark:text-teal-400 border border-teal-200/60 dark:border-teal-800/60 flex-shrink-0">
                  <GroupIcon className="w-4 h-4" />
                </div>
                <h2 className="text-base font-bold text-slate-900 dark:text-slate-100 tracking-tight">
                  {group.title}
                </h2>
              </div>

              <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4 sm:gap-5">
                {group.tools.map((item) => (
                  <HubModuleCard
                    key={item.id}
                    to={item.path}
                    title={item.title}
                    description={item.description}
                    icon={item.icon}
                  />
                ))}
              </div>
            </div>
          );
        })}
      </div>

      {/* Recent Operations */}
      <OperationsTable
        jobs={recentJobs}
        title={t('hmis.recentOps', 'Recent HMIS Reporting Operations')}
        limit={5}
        showFilters={false}
      />
    </div>
  );
};

export default HmisIndex;
