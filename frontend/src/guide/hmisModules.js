/**
 * Integrated User Guide Data — HMIS Reporting & Inpatient Registers module.
 */

export const HMIS_MODULE = {
  id: 'hmis',
  number: '7',
  title: 'HMIS Reporting & Inpatient Registers',
  accent: 'emerald',
  moduleKey: 'hmis',
  summary:
    'Generate Monthly RMH (01.2) and NCH (04.2) HMIS aggregate reports, 57-column NICU Registers, 66-column Delivery Registers, and multi-facility MOH DHIS2 aggregate exports with automatic styled browser preview before downloading.',
  pages: [
    {
      id: 'hmis-overview',
      title: 'HMIS Reporting Hub Overview',
      route: '/hmis',
      matchRoutes: ['/hmis'],
      badge: 'Overview',
      purpose:
        'Understand Ethiopian HMIS 21st-to-20th reporting periods, eligibility filtering, styled browser previews, and choose between reports and line-listed registers.',
      prerequisites: [
        'Configure source server credentials (DHIS2 Online/Offline, OpenMRS 3, Bahmni, or DHIS2 MOH) in Settings Vault unless uploading CSV extracts.',
      ],
      steps: [
        'Choose Monthly Aggregate Reports (RMH 01.2, NCH 04.2, or MOH Aggregate Exporter) for summarized MoH indicator tallies.',
        'Choose Inpatient Registers (NICU Register or Delivery Register) for patient-level line-listed Excel sheets.',
        'After generation finishes, every report/register opens automatically in an interactive Excel-colored browser view where you inspect cells first and click Download / Save to Local Computer to pick your own folder and filename.',
      ],
      fields: [],
      outputs: ['Central launchpad + Recent HMIS Reporting Operations ledger.'],
      tips: [
        'Ethiopian HMIS reporting months run from the 21st of the prior Ethiopian month to the 20th of the selected Ethiopian month (e.g., Hidar covers Oct 21 – Nov 20 in Ethiopian calendar mapping / Gregorian equivalent window shown live in the blue period preview pill).',
      ],
    },
    {
      id: 'hmis-rmh-report',
      title: 'HMIS RMH Report (01.2 — Reproductive & Maternal Health)',
      route: '/hmis/rmh-report',
      matchRoutes: ['/hmis/rmh-report', '/hmis/rmh'],
      badge: 'MoH 01.2',
      permissionNote: 'View can inspect previews; Edit is required to run report generation.',
      purpose:
        'Compute MoH Reproductive & Maternal Health (RMH 01.2) monthly tallies directly from DHIS2 Tracker, live/CSV OpenMRS 3, or live/CSV Bahmni (supporting both original and MCH-prefixed forms and enforcing Delivery Summary eligibility), preview the colored Excel workbook in browser, and save locally.',
      prerequisites: [
        'Configured DHIS2 Online/Offline, OpenMRS 3, or Bahmni connection in Settings (unless using CSV Upload mode).',
      ],
      steps: [
        'Select your Data Source tab at the top: DHIS2 Tracker, OpenMRS 3, or Bahmni.',
        'For DHIS2 Tracker: pick Offline or Online DHIS2, optionally filter and choose Target Org Unit, and select Scope Mode (Descendants, Selected Only, All Accessible).',
        'For OpenMRS 3 or Bahmni: pick Live Server (plus Visit Type for Bahmni) or switch to CSV Upload and drop an exported encounter CSV.',
        'In Step 2 (Reporting Period): use Reporting Period (Ethiopian) and pick Ethiopian Year & Month (check the verified date window badge right beside it), or switch to Custom Period (Date Range) and pick Start/End Dates.',
        'Click Generate RMH Report. Once ready, the interactive Excel-colored preview opens automatically in a new browser tab/viewer; review tallies and click Save Workbook to Local Computer to choose filename & directory.',
      ],
      fields: [
        {
          section: 'Source Tab: DHIS2 / O3 / Bahmni',
          name: 'Source Server / Mode Toggle (Live vs CSV)',
          requirement: 'Required',
          whatToFill: 'Select Live Server to pull directly via API, or CSV Upload to process an offline CSV extract.',
          example: 'Bahmni · Live Server',
        },
        {
          section: 'DHIS2 Mode',
          name: 'Target Org Unit & Scope Mode',
          requirement: 'Optional',
          whatToFill: 'Leave All Accessible Units for multi-facility or pick one hospital; Descendants includes child clinics, Selected Only restricts strictly to the chosen unit.',
          example: 'Adama Hospital Medical College (Descendants)',
        },
        {
          section: 'Bahmni Mode',
          name: 'Visit Type',
          requirement: 'Required (Bahmni)',
          whatToFill: 'Select Delivery (or click Reload to load custom hospital visit types like Labour/Maternity).',
          example: 'Delivery',
        },
        {
          section: 'Step 2: Reporting Period',
          name: 'Ethiopian Year & Month (or Custom Start/End Date)',
          requirement: 'Required',
          whatToFill: 'Pick Year (e.g. 2018 E.C.) and Month; confirm the Gregorian date window shown next to it, or switch to Custom Period.',
          example: '2018 E.C. · Hidar (21st-to-20th window)',
        },
      ],
      outputs: [
        'Opens styled HTML/Excel preview automatically in a new browser tab; interactive preview card also lets you filter All/Computed/Unavailable indicators and save .xlsx anywhere on your computer.',
      ],
      tips: [
        'Only deliveries with filled Delivery Summary eligibility requirements are counted in maternal RMH indicators, matching DHIS2 sync eligibility.',
        'Both standard form names (e.g. Delivery summary) and MCH-prefixed names (e.g. MCH Delivery summary) are recognized automatically.',
      ],
    },
    {
      id: 'hmis-nch-report',
      title: 'HMIS NCH Report (04.2 — Neonatal & Child Health)',
      route: '/hmis/nch-report',
      matchRoutes: ['/hmis/nch-report', '/hmis/nh-report', '/hmis/nh'],
      badge: 'MoH 04.2',
      permissionNote: 'View can inspect previews; Edit is required to generate new reports.',
      purpose:
        'Generate MoH Neonatal & Child Health (NCH 04.2) NICU monthly aggregate reports from DHIS2 Tracker, OpenMRS 3, or Bahmni with NICU Admission Careform eligibility enforcement, supporting both original and NICU-prefixed form names.',
      prerequisites: [
        'Configured DHIS2, OpenMRS 3, or Bahmni connection (or exported CSV extract for offline mode).',
      ],
      steps: [
        'Choose source tab: DHIS2 Tracker, OpenMRS 3, or Bahmni.',
        'Configure source scope: pick DHIS2 instance & Target Org Unit (with Descendants/Selected Mode), or OpenMRS/Bahmni Live vs CSV (selecting NICU Visit Type for Bahmni).',
        'Choose Ethiopian Year & Month (or Custom Start/End Date) and verify the displayed 21st-to-20th period window.',
        'Click Generate NCH Report. Review the colored Excel preview that opens automatically in browser view, then download/save the .xlsx file with your chosen name and folder.',
      ],
      fields: [
        {
          section: 'Source Tab',
          name: 'DHIS2 Org Unit / OpenMRS Mode / Bahmni Visit Type',
          requirement: 'Required',
          whatToFill: 'Pick target DHIS2 facility (only units your user can access are listed), or select Bahmni NICU visit type / CSV upload.',
          example: 'Visit Type = NICU',
        },
        {
          section: 'Step 2: Reporting Period',
          name: 'Ethiopian Year & Month / Custom Dates',
          requirement: 'Required',
          whatToFill: 'Pick Ethiopian reporting period or exact Start/End dates.',
          example: '2018 E.C. · Tahsas',
        },
      ],
      outputs: [
        'Interactive styled MoH 04.2 workbook preview in browser + downloadable .xlsx file.',
      ],
      tips: [
        'Only newborns meeting NICU Admission Careform requirements are included, and both original and NICU-prefixed form names (e.g. NICU Physical Examination) are matched seamlessly.',
      ],
    },
    {
      id: 'nicu-register',
      title: 'NICU Register (57-Column Inpatient Register)',
      route: '/hmis/nicu-register',
      matchRoutes: ['/hmis/nicu-register', '/hmis/nicu'],
      badge: '57 Columns',
      purpose:
        'Generate the official 57-column MoH NICU Inpatient Register from DHIS2 Tracker, OpenMRS 3, Bahmni, or a Tracker CSV extract, render the full Excel-colored HTML register in browser, and export to Excel.',
      prerequisites: [
        'Access to source DHIS2 / OpenMRS 3 / Bahmni or a downloaded long-format Tracker CSV file.',
      ],
      steps: [
        'Select one of the 4 source tabs: DHIS2 Tracker, OpenMRS 3, Bahmni, or CSV Extract.',
        'Set source scope: Org Unit & Scope Mode for DHIS2, Live/CSV (+ Visit Type = NICU) for EMRs, or CSV dropzone + optional Facility/Region header metadata for CSV Extract.',
        'In Step 2 (Reporting Period & Format): choose Ethiopian Period or Custom Date Range, and check Split by Facility if you want each hospital in a separate Excel worksheet tab.',
        'Click Generate NICU Register. The colored HTML register opens automatically in a new browser tab; click Save Workbook to save the .xlsx file locally.',
      ],
      fields: [
        {
          section: 'Source Tab',
          name: 'Org Unit / Visit Type / CSV File',
          requirement: 'Required',
          whatToFill: 'Pick facility/instance or upload CSV extract depending on selected tab.',
          example: 'Bahmni · Visit Type = NICU',
        },
        {
          section: 'CSV Extract Tab',
          name: 'Facility & Region Header Metadata',
          requirement: 'Optional',
          whatToFill: 'Optional facility/region label printed into the register header rows.',
          example: 'Facility: Ayder · Region: Tigray',
        },
        {
          section: 'Step 2: Period & Format',
          name: 'Ethiopian Period / Custom Dates & Split by Facility',
          requirement: 'Required (Period)',
          whatToFill: 'Select Year/Month (21st-to-20th period) or Start/End date; enable Split by Facility when exporting multi-hospital cohorts.',
          example: 'Checked for multi-hospital workbooks',
        },
      ],
      outputs: [
        'Color-formatted 57-column NICU Register HTML view opened automatically in a new tab, plus downloadable .xlsx workbook.',
      ],
      tips: [
        'Both browser HTML view and exported Excel preserve the official MoH header colors and column grouping.',
      ],
    },
    {
      id: 'delivery-register',
      title: 'Delivery Register (66-Column Maternal Register)',
      route: '/hmis/delivery-register',
      matchRoutes: ['/hmis/delivery-register', '/hmis/delivery'],
      badge: '66 Columns',
      purpose:
        'Generate the 66-column MoH Maternal Delivery Register from DHIS2 Tracker, OpenMRS 3, Bahmni, or CSV Extract, open the styled colored table in a browser tab automatically, and download to your chosen folder.',
      prerequisites: [
        'Access to source DHIS2 / OpenMRS 3 / Bahmni or a downloaded Delivery CSV file.',
      ],
      steps: [
        'Pick source tab: DHIS2 Tracker, OpenMRS 3, Bahmni, or CSV Extract.',
        'Specify facility scope, Live vs CSV mode (with Delivery Visit Type in Bahmni), or upload a CSV with optional Facility/Region header fields.',
        'Set Ethiopian Reporting Period or Custom Period dates and toggle Split by Facility if exporting multiple facilities.',
        'Click Generate Delivery Register. Inspect the auto-opened browser view and click Download / Save Workbook when ready.',
      ],
      fields: [
        {
          section: 'Source Tab',
          name: 'Org Unit / Visit Type / Delivery CSV',
          requirement: 'Required',
          whatToFill: 'Choose target server/facility or upload Delivery CSV extract.',
          example: 'Delivery (or Labour)',
        },
        {
          section: 'CSV Extract Tab',
          name: 'Facility & Region',
          requirement: 'Optional',
          whatToFill: 'Optional header label filter written at the top of the register.',
          example: 'Amhara / Adama Hospital',
        },
        {
          section: 'Step 2: Period & Format',
          name: 'Ethiopian Period / Custom Dates & Split by Facility',
          requirement: 'Required (Period)',
          whatToFill: 'Pick reporting month (verified in the preview pill) and check Split by Facility for per-hospital tabs.',
          example: '2018 E.C. · Meskerem',
        },
      ],
      outputs: [
        'Color-formatted 66-column Delivery Register HTML preview in new tab + downloadable .xlsx workbook.',
      ],
      tips: [
        'If your hospital uses custom visit types like Labour or Gyn for deliveries alongside Delivery, select the appropriate visit type or run via DHIS2 Tracker after syncing multi-visit encounters.',
      ],
    },
    {
      id: 'moh-aggregate',
      title: 'MOH Aggregate Report Exporter',
      route: '/hmis/moh-aggregate',
      matchRoutes: ['/hmis/moh-aggregate'],
      badge: 'Multi-Site',
      purpose:
        'Extract national DHIS2 MOH aggregate indicator values across either the 99 IMNID facilities or all facilities across selected Ethiopian years and multi-month grids.',
      prerequisites: [
        'Configure DHIS2 MOH (dhis2_moh) URL and credentials in Settings → Server Connections Vault.',
      ],
      steps: [
        'Step 1 (Indicator & Facility Scope): Search and select the DHIS2 Data Element from MOH DHIS2.',
        'Pick Facility Scope: IMNID Facilities (uses packaged 99-facility mapping; optionally click Custom file? to override or Download Template) or All Facilities.',
        'Step 2 (Reporting Periods): Pick Target Year (or use Quick Select 2017/2018/2019/2025/2026) and click individual month tiles (01–12) or All Months.',
        'Step 3 (Output Destination): Choose Output Directory and Workbook Name, then click Start Export.',
      ],
      fields: [
        {
          section: 'Step 1',
          name: 'Data Element (Search & Select)',
          requirement: 'Required',
          whatToFill: 'Type part of an indicator name/UID in the search input and pick the matching DHIS2 MOH data element.',
          example: 'N_NICU admissions',
        },
        {
          section: 'Step 1',
          name: 'Facility Scope & Custom Mapping',
          requirement: 'Required',
          whatToFill: 'Pick IMNID Facilities (99 mapped hospitals) or All Facilities; expand Custom file? only if overriding Maternal aggregate.xlsx.',
          example: 'IMNID Facilities',
        },
        {
          section: 'Step 2',
          name: 'Year & Month Tiles (01–12)',
          requirement: 'Required',
          whatToFill: 'Select Ethiopian Year and click months to include in columns.',
          example: '2018 · Months 01–06',
        },
        {
          section: 'Step 3',
          name: 'Output Directory & Workbook Name',
          requirement: 'Required',
          whatToFill: 'Choose destination directory and Excel workbook base name.',
          example: 'N_NICU_admissions_imnid_only',
        },
      ],
      outputs: [
        'Formatted multi-month MOH Aggregate Excel workbook (.xlsx) saved to your Output Directory.',
      ],
      tips: [
        'Switching between IMNID Facilities and All Facilities automatically updates the default workbook filename unless you already entered a custom filename.',
      ],
    },
  ],
};
