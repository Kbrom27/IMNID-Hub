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
    accent: 'emerald',
    iconClass: 'from-emerald-500/15 to-teal-500/10 text-emerald-600 dark:text-emerald-400 border-emerald-200/80 dark:border-emerald-800/70',
    icon: BarChart2,
    tools: [
      {
        id: 'rmh-report',
        title: 'HMIS RMH Report (01.2)',
        tag: 'MoH 01.2',
        description: 'Reproductive & Maternal Health monthly report with Excel-styled browser preview before saving.',
        icon: BarChart2,
        path: '/hmis/rmh-report',
      },
      {
        id: 'nch-report',
        title: 'HMIS NCH Report (04.2)',
        tag: 'MoH 04.2',
        description: 'Neonatal & Child Health NICU monthly indicators with live styled sheet preview before export.',
        icon: Baby,
        path: '/hmis/nch-report',
      },
      {
        id: 'moh-aggregate',
        title: 'MOH Aggregate Report Exporter',
        tag: 'Multi-Site',
        description: 'Pull and package multi-facility MOH DHIS2 aggregate datasets for national reporting.',
        icon: Layers,
        path: '/hmis/moh-aggregate',
      },
    ],
  },
  {
    id: 'registers',
    title: 'Inpatient Registers & Tallies',
    accent: 'teal',
    iconClass: 'from-teal-500/15 to-cyan-500/10 text-teal-600 dark:text-teal-400 border-teal-200/80 dark:border-teal-800/70',
    icon: BookOpen,
    tools: [
      {
        id: 'nicu-register',
        title: 'NICU Register (57-Column)',
        tag: '57 Cols',
        description: 'Newborn inpatient admission, intervention, and discharge tallies opened directly in styled browser view.',
        icon: BookOpen,
        path: '/hmis/nicu-register',
      },
      {
        id: 'delivery-register',
        title: 'Delivery Register (66-Column)',
        tag: '66 Cols',
        description: 'Maternal labor, delivery outcome, and obstetric tallies opened with full MoH Excel formatting.',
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
        hero
        accent="emerald"
        icon={<FileSpreadsheet className="w-5 h-5" />}
        title={t('hmis.title', 'HMIS Reporting & Analytics')}
        subtitle={t(
          'hmis.subtitle',
          'Generate, preview in full Excel color in your browser, and export monthly RMH/NCH HMIS reports and inpatient registers.'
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
              <div className="flex items-center gap-2.5 pb-2 border-b border-slate-200/80 dark:border-slate-800/90">
                <div className={`w-7 h-7 rounded-lg bg-gradient-to-br flex items-center justify-center border flex-shrink-0 ${group.iconClass}`}>
                  <GroupIcon className="w-4 h-4" />
                </div>
                <h2 className="text-base font-bold text-slate-900 dark:text-white tracking-tight">
                  {group.title}
                </h2>
              </div>

              <div className={group.tools.length === 2 ? 'grid grid-cols-1 md:grid-cols-2 gap-4 sm:gap-5' : 'grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4 sm:gap-5'}>
                {group.tools.map((item) => (
                  <HubModuleCard
                    key={item.id}
                    to={item.path}
                    title={item.title}
                    tag={item.tag}
                    description={item.description}
                    icon={item.icon}
                    accent={group.accent}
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
