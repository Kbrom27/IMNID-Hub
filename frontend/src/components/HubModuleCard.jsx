import React from 'react';
import { Link } from 'react-router-dom';
import { ArrowRight } from 'lucide-react';

const ACCENT_MAP = {
  teal: {
    icon: 'from-teal-500/15 to-cyan-500/10 text-teal-600 dark:text-teal-400 border-teal-200/80 dark:border-teal-800/70',
    hoverBorder: 'hover:border-teal-400/80 dark:hover:border-teal-600/80',
    hoverTitle: 'group-hover:text-teal-700 dark:group-hover:text-teal-300',
    hoverArrow: 'group-hover:text-teal-600 dark:group-hover:text-teal-300 group-hover:bg-teal-50 dark:group-hover:bg-teal-950/60',
    topBar: 'group-hover:before:from-teal-400 group-hover:before:to-cyan-500',
    tag: 'bg-teal-50 dark:bg-teal-950/50 text-teal-700 dark:text-teal-300 border-teal-200/70 dark:border-teal-800/60',
  },
  blue: {
    icon: 'from-blue-500/15 to-indigo-500/10 text-blue-600 dark:text-blue-400 border-blue-200/80 dark:border-blue-800/70',
    hoverBorder: 'hover:border-blue-400/80 dark:hover:border-blue-600/80',
    hoverTitle: 'group-hover:text-blue-700 dark:group-hover:text-blue-300',
    hoverArrow: 'group-hover:text-blue-600 dark:group-hover:text-blue-300 group-hover:bg-blue-50 dark:group-hover:bg-blue-950/60',
    topBar: 'group-hover:before:from-blue-400 group-hover:before:to-indigo-500',
    tag: 'bg-blue-50 dark:bg-blue-950/50 text-blue-700 dark:text-blue-300 border-blue-200/70 dark:border-blue-800/60',
  },
  emerald: {
    icon: 'from-emerald-500/15 to-teal-500/10 text-emerald-600 dark:text-emerald-400 border-emerald-200/80 dark:border-emerald-800/70',
    hoverBorder: 'hover:border-emerald-400/80 dark:hover:border-emerald-600/80',
    hoverTitle: 'group-hover:text-emerald-700 dark:group-hover:text-emerald-300',
    hoverArrow: 'group-hover:text-emerald-600 dark:group-hover:text-emerald-300 group-hover:bg-emerald-50 dark:group-hover:bg-emerald-950/60',
    topBar: 'group-hover:before:from-emerald-400 group-hover:before:to-teal-500',
    tag: 'bg-emerald-50 dark:bg-emerald-950/50 text-emerald-700 dark:text-emerald-300 border-emerald-200/70 dark:border-emerald-800/60',
  },
  violet: {
    icon: 'from-violet-500/15 to-purple-500/10 text-violet-600 dark:text-violet-400 border-violet-200/80 dark:border-violet-800/70',
    hoverBorder: 'hover:border-violet-400/80 dark:hover:border-violet-600/80',
    hoverTitle: 'group-hover:text-violet-700 dark:group-hover:text-violet-300',
    hoverArrow: 'group-hover:text-violet-600 dark:group-hover:text-violet-300 group-hover:bg-violet-50 dark:group-hover:bg-violet-950/60',
    topBar: 'group-hover:before:from-violet-400 group-hover:before:to-purple-500',
    tag: 'bg-violet-50 dark:bg-violet-950/50 text-violet-700 dark:text-violet-300 border-violet-200/70 dark:border-violet-800/60',
  },
  amber: {
    icon: 'from-amber-500/15 to-orange-500/10 text-amber-600 dark:text-amber-400 border-amber-200/80 dark:border-amber-800/70',
    hoverBorder: 'hover:border-amber-400/80 dark:hover:border-amber-600/80',
    hoverTitle: 'group-hover:text-amber-700 dark:group-hover:text-amber-300',
    hoverArrow: 'group-hover:text-amber-600 dark:group-hover:text-amber-300 group-hover:bg-amber-50 dark:group-hover:bg-amber-950/60',
    topBar: 'group-hover:before:from-amber-400 group-hover:before:to-orange-500',
    tag: 'bg-amber-50 dark:bg-amber-950/50 text-amber-700 dark:text-amber-300 border-amber-200/70 dark:border-amber-800/60',
  },
  sky: {
    icon: 'from-sky-500/15 to-blue-500/10 text-sky-600 dark:text-sky-400 border-sky-200/80 dark:border-sky-800/70',
    hoverBorder: 'hover:border-sky-400/80 dark:hover:border-sky-600/80',
    hoverTitle: 'group-hover:text-sky-700 dark:group-hover:text-sky-300',
    hoverArrow: 'group-hover:text-sky-600 dark:group-hover:text-sky-300 group-hover:bg-sky-50 dark:group-hover:bg-sky-950/60',
    topBar: 'group-hover:before:from-sky-400 group-hover:before:to-blue-500',
    tag: 'bg-sky-50 dark:bg-sky-950/50 text-sky-700 dark:text-sky-300 border-sky-200/70 dark:border-sky-800/60',
  },
};

/**
 * HubModuleCard
 * Luminous domain-accented interactive tool card used across Data Management,
 * Interoperability, Concepts & Forms, and HMIS Reporting hub pages.
 */
const HubModuleCard = ({ to, title, description, icon: Icon, accent = 'teal', tag }) => {
  const theme = ACCENT_MAP[accent] || ACCENT_MAP.teal;
  return (
    <Link
      to={to}
      className="group block h-full focus:outline-none focus-visible:ring-2 focus-visible:ring-teal-500 rounded-2xl"
    >
      <div
        className={`relative overflow-hidden h-full p-5 sm:p-6 rounded-2xl border border-slate-200/80 dark:border-slate-800/90 bg-white dark:bg-[#0e1525] shadow-card hover:shadow-card-hover hover:-translate-y-0.5 transition-all duration-200 flex items-center justify-between gap-3.5 before:content-[''] before:absolute before:top-0 before:left-0 before:right-0 before:h-[2.5px] before:bg-gradient-to-r before:from-transparent before:to-transparent ${theme.topBar} ${theme.hoverBorder}`}
      >
        <div className="flex items-start gap-4 min-w-0">
          {Icon && (
            <div
              className={`w-11 h-11 rounded-xl bg-gradient-to-br flex items-center justify-center shrink-0 border shadow-2xs group-hover:scale-105 transition-transform mt-0.5 ${theme.icon}`}
            >
              <Icon className="w-5 h-5" />
            </div>
          )}
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <h3
                className={`text-[15.5px] font-bold text-slate-900 dark:text-white transition-colors leading-snug ${theme.hoverTitle}`}
              >
                {title}
              </h3>
              {tag && (
                <span className={`px-2 py-0.5 text-[10px] font-bold uppercase tracking-wider rounded-full border ${theme.tag}`}>
                  {tag}
                </span>
              )}
            </div>
            {description && (
              <p className="text-xs sm:text-[13.5px] text-slate-500 dark:text-slate-400 mt-1.5 line-clamp-2 leading-relaxed">
                {description}
              </p>
            )}
          </div>
        </div>
        <div
          className={`w-8 h-8 rounded-xl flex items-center justify-center text-slate-400 group-hover:translate-x-1 transition-all shrink-0 ${theme.hoverArrow}`}
        >
          <ArrowRight className="w-4 h-4" />
        </div>
      </div>
    </Link>
  );
};

export default HubModuleCard;
