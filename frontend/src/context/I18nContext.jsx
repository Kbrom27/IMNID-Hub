import React, { createContext, useContext, useState, useEffect, useCallback } from 'react';

const TRANSLATIONS = {
  en: {
    'app.tagline': 'Interoperability Platform',
    'a11y.skipToMain': 'Skip to main content',
    'topbar.search': 'Search tools...',
    'topbar.connected': 'Connected',
    'topbar.checking': 'Checking...',
    'topbar.targetSystems': 'Target Systems',
    'topbar.switchLanguage': 'Switch language (English / አማርኛ)',
    'nav.overview': 'Overview',
    'nav.migration': 'Migration',
    'nav.dataManagement': 'Data Management',
    'nav.interoperability': 'Interoperability',
    'nav.conceptsForms': 'Concepts & Forms',
    'nav.reporting': 'Reporting',
    'nav.dashboard': 'Dashboard',
    'nav.jobMonitor': 'Job Monitor',
    'nav.settings': 'Settings & Connections',
    'nav.emrDhis2Pipelines': 'EMR-DHIS2 Pipelines',
    'nav.o3Pipeline': 'OpenMRS 3 Pipeline',
    'nav.bahmniPipeline': 'Bahmni Pipeline',
    'nav.mediatorControl': 'Mediator Control',
    'dashboard.title': 'Dashboard',
    'dashboard.testAll': 'Test all connections',
    'dashboard.testing': 'Testing Endpoints...',
    'dashboard.totalExecutions': 'Total Executions',
    'dashboard.successful': 'Successful',
    'dashboard.activeWorkers': 'Active Workers',
    'dashboard.configuredServers': 'Configured Servers',
    'dashboard.trendTitle': '14-Day Pipeline & Operations Trend',
    'dashboard.trendSubtitle': 'Daily completed vs. failed/cancelled jobs across all hub modules',
    'dashboard.outcomeTitle': 'Execution Outcome Ratio',
    'dashboard.outcomeSubtitle': 'Lifetime job reliability across pipelines',
    'dashboard.serverStatus': 'Server Status',
    'settings.title': 'Settings, Connections & Access Control',
    'settings.tabConnections': 'Server Connections & Credentials Vault',
    'settings.tabUsers': 'Users, Roles & Facility Access',
  },
  am: {
    'app.tagline': 'የጤና መረጃ ትስስር መድረክ',
    'a11y.skipToMain': 'ወደ ዋናው ይዘት ይዝለሉ',
    'topbar.search': 'መሳሪያዎችን ይፈልጉ...',
    'topbar.connected': 'ተገናኝቷል',
    'topbar.checking': 'በመፈተሽ ላይ...',
    'topbar.targetSystems': 'የተገናኙ ሲስተሞች',
    'topbar.switchLanguage': 'ቋንቋ ቀይር (English / አማርኛ)',
    'nav.overview': 'አጠቃላይ እይታ',
    'nav.migration': 'የመረጃ ሽግግር',
    'nav.dataManagement': 'የመረጃ አስተዳደር',
    'nav.interoperability': 'የሲስተም ትስስር',
    'nav.conceptsForms': 'ጽንሰ-ሐሳቦች እና ቅጾች',
    'nav.reporting': 'ሪፖርቶች',
    'nav.dashboard': 'ዳሽቦርድ',
    'nav.jobMonitor': 'የስራ ክትትል',
    'nav.settings': 'ቅንብሮች እና ግንኙነቶች',
    'nav.emrDhis2Pipelines': 'EMR-DHIS2 ቧንቧዎች',
    'nav.o3Pipeline': 'OpenMRS 3 ቧንቧ',
    'nav.bahmniPipeline': 'Bahmni ቧንቧ',
    'nav.mediatorControl': 'ሚዲዬተር መቆጣጠሪያ',
    'dashboard.title': 'ዳሽቦርድ',
    'dashboard.testAll': 'ሁሉንም ግንኙነቶች ፈትሽ',
    'dashboard.testing': 'በመፈተሽ ላይ...',
    'dashboard.totalExecutions': 'ጠቅላላ ስራዎች',
    'dashboard.successful': 'የተሳኩ',
    'dashboard.activeWorkers': 'በስራ ላይ ያሉ',
    'dashboard.configuredServers': 'የተገናኙ ሰርቨሮች',
    'dashboard.trendTitle': 'የ14 ቀን የስራ እና ትስስር አዝማሚያ',
    'dashboard.trendSubtitle': 'በየቀኑ የተሳኩ እና ያልተሳኩ ስራዎች ንጽጽር',
    'dashboard.outcomeTitle': 'የስራ ውጤት መጠን',
    'dashboard.outcomeSubtitle': 'አጠቃላይ የስራ አስተማማኝነት',
    'dashboard.serverStatus': 'የሰርቨሮች ሁኔታ',
    'settings.title': 'ቅንብሮች፣ ግንኙነቶች እና የተጠቃሚ ፈቃዶች',
    'settings.tabConnections': 'የሰርቨር ግንኙነቶች እና ሚስጥር ቁልፎች',
    'settings.tabUsers': 'ተጠቃሚዎች፣ ሚናዎች እና የተቋም ፈቃድ',
  },
};

const I18nContext = createContext({
  locale: 'en',
  setLocale: () => {},
  toggleLocale: () => {},
  t: (key, fallback) => fallback || key,
});

export const I18nProvider = ({ children }) => {
  const [locale, setLocaleState] = useState(() => {
    try {
      const saved = localStorage.getItem('imnid_locale');
      return saved === 'am' ? 'am' : 'en';
    } catch {
      return 'en';
    }
  });

  useEffect(() => {
    try {
      localStorage.setItem('imnid_locale', locale);
    } catch {
      // ignore storage errors in restricted environments
    }
    if (typeof document !== 'undefined') {
      document.documentElement.lang = locale;
    }
  }, [locale]);

  const setLocale = useCallback((next) => {
    setLocaleState(next === 'am' ? 'am' : 'en');
  }, []);

  const toggleLocale = useCallback(() => {
    setLocaleState((prev) => (prev === 'en' ? 'am' : 'en'));
  }, []);

  const t = useCallback(
    (key, fallback) => {
      const dict = TRANSLATIONS[locale] || TRANSLATIONS.en;
      return dict[key] || TRANSLATIONS.en[key] || fallback || key;
    },
    [locale]
  );

  return (
    <I18nContext.Provider value={{ locale, setLocale, toggleLocale, t }}>
      {children}
    </I18nContext.Provider>
  );
};

export const useI18n = () => useContext(I18nContext);

export default I18nContext;
