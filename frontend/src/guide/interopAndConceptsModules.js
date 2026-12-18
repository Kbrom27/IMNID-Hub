/**
 * Integrated User Guide Data — Interoperability (EMR-DHIS2) and Concepts & Forms modules.
 */

export const INTEROP_MODULE = {
  id: 'interop',
  number: '5',
  title: 'EMR–DHIS2 Interoperability & Mediator',
  accent: 'teal',
  moduleKey: 'interop',
  summary:
    'Extract, transform, validate, and sync Maternal & Neonatal clinical data (including HL7 FHIR R4 bundles) from OpenMRS 3 and Bahmni into DHIS2 Tracker, schedule unattended syncs, edit Value Mappings, and manage checkpoints & eHIE governance.',
  pages: [
    {
      id: 'interop-overview',
      title: 'Interoperability Pipelines Overview',
      route: '/interop',
      matchRoutes: ['/interop'],
      badge: 'Overview',
      purpose:
        'Navigate between the OpenMRS 3 Pipeline, Bahmni Pipeline, Automated Sync Scheduler, and Mediator & Governance Control.',
      prerequisites: ['OpenMRS 3 / Bahmni and DHIS2 Online/Offline configured in Settings Vault.'],
      steps: [
        'Use Part 4 (Full Sync Pipeline) inside OpenMRS 3 or Bahmni for standard one-step facility sync.',
        'Use Parts 1 → 2 → 3 step-by-step only when you need offline JSON/CSV files or want to inspect transformed data before importing to DHIS2.',
        'Use Sync Scheduler to automate recurring unattended runs.',
      ],
      fields: [],
      outputs: ['Interactive launcher cards + Recent Interoperability Operations ledger.'],
      tips: [
        'When Discharge Summary (Maternal) or Discharge Careform (Neonatal) is filled, enrollments and stage events are automatically passed with COMPLETE status in DHIS2 Tracker; otherwise active.',
        'Delivery Summary eligibility (Maternal) and NICU Admission Careform eligibility (Neonatal) plus MCH-/NICU-prefixed form names are applied automatically.',
      ],
    },
    {
      id: 'openmrs3-pipeline',
      title: 'OpenMRS 3 Pipeline (O3 → DHIS2 & FHIR R4)',
      route: '/interop/o3',
      matchRoutes: ['/interop/o3'],
      badge: 'O3 Pipeline',
      permissionNote: 'Edit access required to extract, transform, dry-run, or execute live syncs to DHIS2.',
      purpose:
        'Extract visits & encounters from OpenMRS 3 (FHIR R4 and/or REST v1), transform with standard/custom mappings into DHIS2 Tracker JSON/CSV & HL7 FHIR R4 Transaction Bundles, and import to Offline or Online DHIS2.',
      prerequisites: [
        'OpenMRS 3.x and target DHIS2 (Online or Offline) configured in Settings Vault.',
      ],
      subSections: [
        {
          id: 'o3-parts',
          title: 'The 4 Pipeline Tabs (Top Stepper)',
          items: [
            '1. Export EMR Data: Extracts raw OpenMRS 3 visits/observations to file (.fhir.json, .fhir.ndjson.zip, or .csv) using Auto, FHIR R4 Only, or OpenMRS REST v1 Only.',
            '2. Transform to DHIS2: Converts an extracted JSON/CSV file into DHIS2 Tracker JSON + Companion CSV using System Mapping or custom Mapping/Dictionary/Value Mapping files.',
            '3. Import to DHIS2: Imports an already transformed DHIS2 file to Offline or Online DHIS2 with configurable Batch Size and Atomic Mode.',
            '4. Full Sync Pipeline (Most Common): Runs Extract + Transform + Import in one workflow with Incremental Delta Sync, optional Emit FHIR R4 Bundle, Push to External FHIR SHR, and dry-run validation.',
          ],
        },
        {
          id: 'o3-nid-rule',
          title: 'Conditional Neonatal Target (To NCF vs To NID)',
          items: [
            'When Target Facility is one of the 20 Phase 1 Learning Sites AND Visit Type is NICU / Neonatal / NCU, a Neonatal Sync Destination selector appears letting you target NCF or Newborn Inpatient Data (NID 2-Stage).',
          ],
        },
      ],
      steps: [
        'Choose tab 4. Full Sync Pipeline (or step sequentially through 1 → 2 → 3).',
        'In Step 1 (Source & Destination): pick DHIS2 Destination Instance (Online vs Offline), select Target Facility using Searchable Facility selector, choose Visit Type (click Reload from EMR if needed), and pick Neonatal Destination (NCF vs NID) if shown.',
        'In Step 2 (Date Range & Protocol): pick date presets or Start/End Date, and choose Extraction Protocol (Auto recommended uses FHIR R4 + REST v1 fallback).',
        'In Step 3 (Sync Options & Engine): toggle Incremental Delta Sync, Emit FHIR R4 Bundle (Recommended), or Push to External FHIR SHR, and expand Advanced Tracker Engine Options if adjusting Batch Size (1–200) or Atomic Mode (OBJECT vs ALL).',
        'Click Validate (Dry-Run) first to preview patient/event counts without writing to DHIS2, then click Run Full O3 Sync and confirm in the dialog.',
      ],
      fields: [
        {
          section: 'Step 1 (Sync / Export)',
          name: 'DHIS2 Destination Instance',
          requirement: 'Required',
          whatToFill: 'Pick Online DHIS2 (Central) or Offline DHIS2 (Local).',
          example: 'Offline DHIS2',
        },
        {
          section: 'Step 1',
          name: 'Target Facility',
          requirement: 'Required',
          whatToFill: 'Search facility by name or facility code (dropdown matches Settings/facility registry).',
          example: 'Adama Hospital Medical College (ADMT)',
        },
        {
          section: 'Step 1',
          name: 'Visit Type & Neonatal Destination',
          requirement: 'Required',
          whatToFill: 'Select Delivery or NICU; if a Phase 1 Learning Site + NICU is chosen, select To NCF or To NID.',
          example: 'Delivery (or NICU → NID)',
        },
        {
          section: 'Step 2',
          name: 'Start Date, End Date & Extraction Protocol',
          requirement: 'Required',
          whatToFill: 'Use presets (Last 30 Days / This Month / All Time) or YYYY-MM-DD bounds; leave Protocol as Auto.',
          example: 'Auto (FHIR R4 + OpenMRS REST v1)',
        },
        {
          section: 'Step 3 & Advanced Options',
          name: 'Incremental Delta Sync, Emit FHIR R4 Bundle, Batch Size, Atomic Mode',
          requirement: 'Optional',
          whatToFill: 'Keep Incremental Delta ON for fast repeat runs; Batch Size 1–200 (default ~50); Atomic Mode OBJECT isolates bad rows instead of failing the whole batch.',
          example: 'Incremental=ON · FHIR=ON · OBJECT',
        },
        {
          section: 'Parts 1–3 (When run separately)',
          name: 'Output Directory, Filename, Format & Input File',
          requirement: 'Conditional',
          whatToFill: 'Shown in Export / Transform / Import tabs for manual multi-step file handoff.',
          example: '/data/exports · .dhis2.json',
        },
      ],
      outputs: [
        'Live SSE progress in sticky JobPanel, synced TEIs/enrollments/events in DHIS2 (marked COMPLETE when Discharge Summary / Careform filled), plus optional FHIR R4 Bundle artifacts.',
      ],
      tips: [
        'If a sync is interrupted mid-way, open Mediator Control (or the JobPanel Resume button) to continue from the last saved patient checkpoint.',
      ],
    },
    {
      id: 'bahmni-pipeline',
      title: 'Bahmni Pipeline (Bahmni 0.93 → DHIS2)',
      route: '/interop/bahmni',
      matchRoutes: ['/interop/bahmni'],
      badge: 'Multi-Visit',
      permissionNote: 'Edit access required to run export/transform/import or live Bahmni sync.',
      purpose:
        'Extract visits from Bahmni 0.93 across one or multiple selected Visit Types (automatically deduplicating patients appearing in multiple visit types and combining all their forms), apply built-in IMNID & Bahmni Physicians/Lab/Partograph logic, and sync to DHIS2.',
      prerequisites: [
        'Bahmni 0.93 URL & credentials plus target DHIS2 Online/Offline configured in Settings Vault.',
      ],
      subSections: [
        {
          id: 'bahmni-special-features',
          title: 'Key Bahmni Pipeline Capabilities',
          items: [
            'Multi-Select Visit Type Merging: Select multiple visit types (for example Delivery AND Gyn). A mother appearing in both is synced only ONCE with her forms merged seamlessly.',
            'Built-in Clinical Stage Mapping: Physicians Medication Order, Diagnosis, and Laboratory stages automatically pull from Bahmni 0.93 built-in tables (and Neonatal Investigation Sheet pulls from Laboratory).',
            'Partograph / WHO LCG Support: Automatically detects and handles both custom hospital tabular partograph / WHO LCG forms and standard IMNID partograph forms.',
            'Form Name Flexibility & Eligibility: Handles both standard names (Physical Examination) and prefixed names (MCH Physical Examination, NICU Physical Examination), requires Delivery Summary (Maternal) or NICU Admission Careform (Neonatal), and sets COMPLETE status when Discharge forms are filled.',
            'Facility System Mappings: Click Facility Mappings or Verify Mapping to manage hospital-specific mappings stored per facility.',
          ],
        },
      ],
      steps: [
        'Pick 4. Full Sync Pipeline tab (or Parts 1 → 2 → 3 individually for offline file workflows).',
        'In Step 1 (Source & Destination): choose Online or Offline DHIS2, pick Target Facility, and in Visit Type check one or more Bahmni visit types (use Reload from EMR if needed). If Learning Site + NICU, pick To NCF or To NID.',
        'In Step 2 (Date Range & Mapping): choose Start/End Date presets and keep System Mapping (Built-in) selected (click Verify Mapping anytime to inspect rule counts), or switch to Custom Upload for custom Mapping/Data Dictionary/Value Mapping files.',
        'In Step 3: configure Incremental Delta Sync, Emit FHIR R4 Bundle, Push to FHIR SHR, and Advanced Engine Options (Batch Size, Atomic Mode).',
        'Review the RunSummaryBar, click Validate (Dry-Run) first, and then Start Full Bahmni Sync.',
      ],
      fields: [
        {
          section: 'Step 1',
          name: 'DHIS2 Destination, Target Facility & Multi-Select Visit Type',
          requirement: 'Required',
          whatToFill: 'Pick DHIS2 Online/Offline, Target Facility, and check one or more Visit Types (e.g. Delivery + Gyn).',
          example: 'Offline DHIS2 · Delivery, Gyn',
        },
        {
          section: 'Step 2',
          name: 'Start Date, End Date & Mapping Mode',
          requirement: 'Required',
          whatToFill: 'Set date window (or All Time) and leave Mapping Mode on System Mapping unless uploading hospital overrides.',
          example: 'Last 30 Days · System Mapping',
        },
        {
          section: 'Step 3 & Advanced',
          name: 'Incremental Delta, Emit FHIR R4, Push SHR, Batch Size, Atomic Mode',
          requirement: 'Optional',
          whatToFill: 'Incremental Delta avoids re-syncing unchanged visits; Batch Size 50 + Atomic Mode OBJECT recommended.',
          example: 'Incremental=ON · OBJECT',
        },
      ],
      outputs: [
        'Unified deduplicated patient enrollments & completed/active stage events in DHIS2 + FHIR R4 bundle & detailed job logs.',
      ],
      tips: [
        'Use Validate (Dry-Run) after editing Value Mappings or Facility System Mappings to verify zero unmapped option codes before committing live data.',
      ],
    },
    {
      id: 'sync-scheduler',
      title: 'EMR–DHIS2 Sync Scheduler',
      route: '/interop/scheduler',
      matchRoutes: ['/interop/scheduler', '/interop/schedules'],
      badge: 'Cron Scheduler',
      permissionNote: 'View lists configured schedules; Edit creates, pauses, triggers Run Now, or deletes schedules.',
      purpose:
        'Configure unattended recurring OpenMRS 3 or Bahmni → DHIS2 Tracker sync schedules with rolling lookback days, multi-visit selection, NCF vs NID targeting, and missed-run health tracking.',
      prerequisites: ['EMR (Bahmni or O3) and Target DHIS2 configured in Settings Vault.'],
      steps: [
        'Step 1 (Source, Target & Facility Scope): Enter Schedule Name, choose EMR System (Bahmni or OpenMRS 3.x), Target DHIS2 (Offline or Online), Target Facility, and Visit Type (supports multi-select for Bahmni; shows To NCF vs To NID automatically for Learning Site NICU).',
        'Step 2 (Sync Window & Mapping): Pick Window Mode (Rolling Lookback Days or All Time), Lookback Days (e.g. 120 or 7), Import Mode (Async vs Sync), Conflict Strategy, O3 Extraction Mode / Bahmni Mapping Mode, and OptionCards (Incremental Delta Sync, Emit FHIR R4 Bundle, Push to External SHR, Enable Schedule).',
        'Step 3 (Schedule Cadence & Advanced Engine): Pick frequency/time in Schedule Builder (runs on local server time), optionally expand Advanced Tracker Engine Options (Batch Size / Atomic Mode), and click Create Sync Schedule.',
        'Monitor Saved Schedules below: trigger Run Now for immediate testing, Pause/Resume, Edit, or Delete any schedule (deletion always succeeds even if facilities changed).',
      ],
      fields: [
        {
          section: 'Step 1',
          name: 'Schedule Name, EMR System & DHIS2 Target',
          requirement: 'Required',
          whatToFill: 'Friendly schedule label, source EMR (Bahmni or O3), and destination DHIS2 (Offline or Online).',
          example: 'Adama Nightly Delivery Sync · Bahmni → Offline',
        },
        {
          section: 'Step 1',
          name: 'Target Facility, Visit Type & Neonatal Target',
          requirement: 'Required',
          whatToFill: 'Facility and visit type(s); if Learning Site NICU, choose To NCF or To NID.',
          example: 'NICU · To NID',
        },
        {
          section: 'Step 2',
          name: 'Window Mode & Lookback Days',
          requirement: 'Required',
          whatToFill: 'Use Rolling Lookback Days (e.g. 7 for daily, 120 for catch-up) or All Time.',
          example: 'Rolling Lookback · 30 days',
        },
        {
          section: 'Step 2 & 3',
          name: 'Import Mode, Conflict Strategy, OptionCards & Cron Schedule',
          requirement: 'Required',
          whatToFill: 'Set cron time in Schedule Builder; keep Enable Schedule checked to activate unattended background execution.',
          example: 'Daily 01:00 AM · Incremental ON',
        },
      ],
      outputs: ['Automated background cron runs executed by the server scheduler without keeping any browser open, with Last Run / Status tracked per schedule.'],
      tips: [
        'Scheduled runs share the exact same sync & eligibility logic as manual Full Sync runs.',
        'Schedules execute in the server’s local timezone (Africa/Addis_Ababa by default in Docker).',
      ],
    },
    {
      id: 'mediator-control',
      title: 'Mediator, Checkpoints, Value Mappings & eHIE Governance',
      route: '/interop/mediator',
      matchRoutes: ['/interop/mediator'],
      badge: 'Governance',
      purpose:
        'Monitor embedded/microservice mediator health, resume interrupted sync checkpoints, inspect failed records, manage Value Mappings, and administer FHIR R4, Terminology/OCL, Facility Registry, PHI/Watermarks, and OpenHIM Alerting.',
      prerequisites: ['Interoperability access (Admin required for OpenHIM registration and facility RBAC scoping tab).'],
      subSections: [
        {
          id: 'mediator-sections',
          title: 'Panels Inside Mediator Control',
          items: [
            'Mediator Service Status & Checkpoints: Shows running/interrupted checkpoint state; click Resume Interrupted Sync to continue from exact stopping point without duplicating created TEIs.',
            'Audit & Failed Import Records: Search and page through rejected import payloads and OpenHIM audit trails.',
            'Value Mappings Editor (embedded/drawer): Edit exact EMR answer → DHIS2 option code CSV mappings by System (Bahmni / O3) and Program (Maternal / Neonatal), with automatic backup snapshots and one-click snapshot restore.',
            'Enterprise Governance Tabs: HL7 FHIR R4 & SHR (validate/download/push latest R4 bundle & NDJSON + CapabilityStatement), Analytics & Prometheus, Facility Registry (sync MFR & add facilities), Terminology / OCL & ConceptMap (add CIEL/SNOMED/LOINC/ICD bindings, sync OCL, import/export FHIR ConceptMap JSON), Delta Watermarks & PHI Protection, and Alerts & OpenHIM mTLS (register mediator, configure Webhook/Telegram/SMTP alert channels).',
          ],
        },
      ],
      steps: [
        'Verify Mediator Health and Refresh Status at the top of the page.',
        'If a large sync stops mid-batch, select Target DHIS2 (Online/Offline) and click Resume Interrupted Sync (or use per-job Resume in the checkpoints list).',
        'Scroll to National eHIE & Enterprise Standards Control Center tabs to validate/push FHIR R4 bundles, sync OCL terminology/ConceptMaps, update Facility Registry MFR codes, inspect Delta Watermarks, or register with OpenHIM Core.',
      ],
      fields: [
        {
          section: 'Checkpoint Resume',
          name: 'Resume DHIS2 Target',
          requirement: 'Required',
          whatToFill: 'Confirm Online or Offline DHIS2 matches the destination of the interrupted sync before resuming.',
          example: 'Online DHIS2',
        },
        {
          section: 'Governance → Facility Registry',
          name: 'MFR Server URL / Add Facility Fields',
          requirement: 'Optional',
          whatToFill: 'Enter MFR endpoint to import facilities, or add Facility Name, Code, OrgUnit UID, MFR Code manually.',
          example: 'Name=Adama, Code=ADMT, UID=...',
        },
        {
          section: 'Governance → Terminology / OCL',
          name: 'Code System, Source Code, Display, Data Element UID & OCL Fields',
          requirement: 'Conditional',
          whatToFill: 'Bind CIEL/SNOMED/LOINC/ICD codes to DHIS2 data elements, upload FHIR ConceptMap JSON, or pull from OCL Org/Source.',
          example: 'CIEL · 5085 · Systolic BP',
        },
        {
          section: 'Governance → Alerts & OpenHIM (Admin)',
          name: 'OpenHIM Core URL, Credentials & Alert Channels',
          requirement: 'Conditional',
          whatToFill: 'Enter OpenHIM Core URL & credentials to register mediator; add Webhook/Telegram/SMTP channel targets and error threshold.',
          example: 'https://openhim-core:8080 · threshold 0.2',
        },
      ],
      outputs: ['Resumed DHIS2 jobs, validated/pushed FHIR R4 bundles, persisted terminology/facility bindings, and OpenHIM alerts.'],
      tips: ['Always use Resume Interrupted Sync or Job Monitor Resume rather than restarting massive imports from scratch.'],
    },
  ],
};

export const CONCEPTS_MODULE = {
  id: 'concepts',
  number: '6',
  title: 'Concepts & Forms Management (CM-01 to CM-18)',
  accent: 'violet',
  moduleKey: 'concepts',
  summary:
    'Convert, validate, export, bulk-import, generate O3/Bahmni schemas with skip logic, merge hospital configs safely, and deploy interactive WHO Labour Care Guide (LCG) / tabular forms across OpenMRS 3.x and Bahmni 0.93.',
  pages: [
    {
      id: 'concepts-overview',
      title: 'Concepts & Forms Hub Overview',
      route: '/concepts',
      matchRoutes: ['/concepts'],
      badge: 'CM-01 .. CM-20',
      purpose:
        'Select between OpenMRS 3.x Tools (CM-01..CM-10, CM-14, CM-18, CM-19, CM-20) and Legacy 2.1 / Bahmni 0.93 Tools (CM-11..CM-13, CM-15..CM-17).',
      prerequisites: ['Configured OpenMRS 3.x or Bahmni / Bahmni SSH connections in Settings Vault for live API/SSH tools.'],
      steps: [
        'Choose OpenMRS 3.x Tools for FHIR/O3 JSON schemas, Initializer drug imports, and O3 Tabular Live Table (WHO LCG) deployment.',
        'Choose Legacy 2.1 Tools for Bahmni 0.93 concept exports, DD differences conversions, deterministic bulk imports, safe config merging, and Bahmni Tabular Form / LCG deployment.',
      ],
      fields: [],
      outputs: ['Recent Concepts & Forms Operations table + direct tool suite links.'],
      tips: ['Run a Dry-Run Simulation first in bulk importers (CM-05, CM-13, CM-17, CM-18) to verify server concept matches before writing.'],
    },
    {
      id: 'openmrs3x-tools',
      title: 'OpenMRS 3.x Tools Suite (CM-01 to CM-10, CM-14, CM-18, CM-19, CM-20)',
      route: '/concepts/3x',
      matchRoutes: ['/concepts/3x', '/concepts/openmrs-3x', '/concepts/3.x'],
      badge: '14 O3 Tools',
      permissionNote: 'Edit permission required to run Dry-Runs, Execute imports, or deploy SPA bundles via SSH.',
      purpose:
        'Full toolkit for OpenMRS 3.x concept conversion, JSON import/export, DHIS2-to-O3 schema generation with skip logic, Initializer drug formulation import, and live WHO LCG tabular form deployment.',
      prerequisites: [
        'OpenMRS 3.x REST URL & credentials saved in Settings Vault (for live server tools CM-02, CM-03, CM-05, CM-07, CM-09, CM-10, CM-14, CM-18).',
        'Optional SSH/Docker access configured when deploying the live O3 SPA table script in CM-18.',
      ],
      subSections: [
        {
          id: 'cm01-cm05',
          title: 'CM-01 to CM-05: Conversion & Concept Bulk Import',
          items: [
            'CM-01 Bahmni (CSV) → OpenMRS 3 (JSON): Upload Concepts CSV & Concept Sets CSV and pick Output Directory → generates O3 import-ready JSONs.',
            'CM-02 Import Concepts & Sets (JSON) to O3: Upload Concepts JSON & Concept Sets JSON and set Report Directory; click Pre-flight Check Classes first to validate classes/datatypes.',
            'CM-03 Export Concept Set (JSON) from O3: Click Search OpenMRS to locate a set by name/UUID, select it, and pick Output Directory.',
            'CM-04 DHIS2 Metadata → O3 Concept Converter: Pick Conversion Source (DHIS2 Metadata JSON or Data Dictionary Excel), select Program(s), and pick Output Directory → creates staged folders.',
            'CM-05 Bulk Folder Concept Importer to O3: Point to a staged Program Folder or Concept Archive (.zip), click Scan Folder to inspect hierarchy, set Report Directory, then Dry-Run / Execute.',
          ],
        },
        {
          id: 'cm06-cm14',
          title: 'CM-06 to CM-10 & CM-14: Schema Generators & Drugs',
          items: [
            'CM-06 DHIS2 → O3 Form Schema Generator: Provide Metadata JSON, Concepts CSV, select Program Stages, optionally check Use DHIS2 Data Dictionary (.xlsx) and Encounter Type UUID Override, pick Output Directory.',
            'CM-07 Export All Concepts from O3: Pick Export Format (CSV or JSON), Output Directory, and Output Filename.',
            'CM-08 Enhanced Form Schema Generator with Logic & Rules: Same inputs as CM-06 plus automatic translation of DHIS2 program rules/skip logic and validation ranges into O3 schema expressions.',
            'CM-09 Export Form Concepts (JSON) from O3: Point Forms Folder to form schema JSONs + Output Directory to extract referenced concepts.',
            'CM-10 Import Form Schemas (JSON) to O3: Enter/upload Forms Path containing O3 form schemas to validate and publish.',
            'CM-14 Import Concept Drug Formulations to O3: Choose File Format / Custom Server Path & Report Directory to create OpenMRS drug table records from Initializer CSVs.',
          ],
        },
        {
          id: 'cm18',
          title: 'CM-18 OpenMRS 3 Tabular Form & Live Table Importer (WHO LCG)',
          items: [
            'No prior concept export required for LCG! Select Import Scope (Full Import: Concepts + O3 Form + Live Table, or selective steps), upload Tabular Package ZIP (packaged WHO LCG bundle) or specify Package Path, and choose Output Directory.',
            'Keep Auto-Publish O3 Form and Auto-Enable Allow Decimal checked. By default Encounter Type resolves to Delivery Encounter so all delivery nurses see the LCG form automatically.',
            'To enable the live auto-updating LCG table inside the O3 form chart, keep Deploy Live In-Form Table to O3 SPA checked, choose O3 Host Platform (Ubuntu Linux Docker / Bare-Metal / Windows Docker Desktop), Container Name, SPA Directory, and SSH overrides if needed.',
            'If SSH is unreachable during import, CM-18 still creates concepts + publishes the form and puts imnid-tabular-o3.js + INSTALL_O3_LIVE_TABLE.txt inside the output ZIP for manual drop-in.',
          ],
        },
        {
          id: 'cm19',
          title: 'CM-19 OpenMRS 3 Careforms Bundle Importer (Concepts + UUID-Safe Schemas)',
          items: [
            'Two-step safe workflow matching Bahmni CM-13: (1) export target server concepts with CM-07 (JSON recommended, CSV also accepted), then (2) upload or point CM-19 to your combined Careforms folder/ZIP (e.g. IMNID Careforms containing concepts_import.json, concept_sets_import.json, and Form Builder .json schemas).',
            'Never modifies existing server concepts or ConvSets: equivalent concepts are REUSED (remapping source UUID -> target UUID), clashes (different datatype, different answer count/names, set vs non-set, N/A answer vs question) are created with deterministic suffixes (? / . / set), and broken placeholder ConvSets are skipped.',
            'Automatically rewrites copied form schemas (rewritten_forms/) — updating questionOptions.concept, answers[].concept, embedded UUIDs inside hideWhenExpression/validators/calculateExpression, and Maternal/Neonatal encounterType UUIDs (defaults to Delivery Encounter / NICU Encounter).',
            'Existing Form Policy controls differing forms (side_by_side copy [recommended], update_draft, or skip). Forms import as unpublished drafts unless explicitly checked in the Publish Forms Checklist.',
          ],
        },
        {
          id: 'cm20',
          title: 'CM-20 Update Existing O3 Form Schema (Rules Only — Zero Concept Changes)',
          items: [
            'Upload an updated Form Builder .json schema, folder, or .zip (e.g. Maternal History or NICU Admission Careform with new LNMP -> GA / EDD auto-calculation rules).',
            'Never creates or modifies concepts, never creates new forms, and always saves the server’s previous schema JSON under backups/ in the output ZIP for rollback.',
            'Rules & Calculations Only (recommended) keeps the live form’s structure, labels, answers, and concept UUIDs untouched while patching calculateExpression, validators, hide, readonly, and disabled rules.',
          ],
        },
      ],
      steps: [
        'Click one of the 12 tool tiles in the top grid (CM-01 through CM-18) to load its configuration form below.',
        'Fill the required source files/folders, select target formats or stages, and set the Output / Report Directory.',
        'Click Dry-Run Simulation when testing against a live server, inspect summary output, then click Execute.',
        'Follow live SSE output in JobPanel and download the generated bundle ZIP, JSON schemas, or audit reports.',
      ],
      fields: [
        {
          section: 'All Tools',
          name: 'Tool Selector Grid (CM-01 .. CM-18)',
          requirement: 'Required',
          whatToFill: 'Click the exact O3 tool card you want to run.',
          example: 'CM-18 OpenMRS 3 Tabular Form & Live Table Importer',
        },
        {
          section: 'CM-01..CM-14',
          name: 'Source CSV / JSON / Metadata / Folder / Archive & Output Directory',
          requirement: 'Required',
          whatToFill: 'Upload or pick server path for input files and choose Output/Report Directory for generated outputs.',
          example: '/data/exports/bahmni-concepts',
        },
        {
          section: 'CM-06 / CM-08',
          name: 'Use DHIS2 Data Dictionary (.xlsx) & Encounter Type UUID',
          requirement: 'Optional',
          whatToFill: 'Enable dictionary matching when generating schemas against NCF_DD.xlsx; override Encounter UUID if not Consultation.',
          example: '/data/uploads/NCF_DD.xlsx',
        },
        {
          section: 'CM-18 Tabular (LCG)',
          name: 'Import Scope, Tabular Package, Auto-Publish, Allow Decimal, SPA Live Table & Encounter Type',
          requirement: 'Required',
          whatToFill: 'Use Full Import + packaged WHO LCG ZIP + Auto-Publish + Allow Decimal + Deploy Live In-Form Table to O3 SPA; Encounter Type defaults to Delivery Encounter.',
          example: 'Full Import · Delivery Encounter · Ubuntu Docker',
        },
      ],
      outputs: [
        'Compiled O3 JSON concepts/forms, published OpenMRS 3 forms, live SPA live-table bundle (imnid-tabular-o3.js), and downloadable execution ZIPs.',
      ],
      tips: [
        'When re-importing CM-18 after edits, existing concepts/forms are updated cleanly without creating duplicate forms.',
      ],
    },
    {
      id: 'legacy21-tools',
      title: 'Legacy 2.1 / Bahmni 0.93 Tools Suite (CM-11 to CM-17)',
      route: '/concepts/legacy21',
      matchRoutes: ['/concepts/legacy21', '/concepts/legacy-21', '/concepts/legacy'],
      badge: '6 Legacy Tools',
      permissionNote: 'Edit permission required for live imports, config merges, SSH deployments, and rollbacks.',
      purpose:
        'Export server concepts from Bahmni 0.93 / OpenMRS 2.1, convert DHIS2/DD-Differences sheets to stage CSVs, run deterministic resumable bulk concept imports, safely merge & SSH-deploy Bahmni configs (app.json, formConditions.js, skipLogics.json), and install interactive tabular WHO LCG / Partograph forms.',
      prerequisites: [
        'Bahmni 0.93 REST connection (and optionally Bahmni SSH connection with Platform selected in Settings Vault) for live server tools.',
      ],
      subSections: [
        {
          id: 'cm11-cm12-cm15',
          title: 'CM-11, CM-12 & CM-15: Export & Concept Package Conversion',
          items: [
            'CM-11 Legacy 2.1 Concept Exporter: Exports live concepts CSV from Bahmni/OpenMRS 2.1 using Auto, Fast Read-Only DB, or Clinician-Safe REST. Expand Database & REST Throttling for container/DB name or Gentle Server (100 / 1000ms) rate limits.',
            'CM-12 Legacy 2.1 DHIS2 Concept Converter: Upload DHIS2 mapping Excel + pick Output Directory & Folder Name → builds stage/section concepts.csv & concept_sets.csv.',
            'CM-15 Legacy 2.1 DD Differences Converter: Upload NCF DD Differences ("Added New Only") Excel + CM-11 Concepts Snapshot CSV → outputs delta-only stage/section CSVs ready for CM-13.',
          ],
        },
        {
          id: 'cm13',
          title: 'CM-13 Legacy 2.1 Bulk Concept Importer (Resumable)',
          items: [
            'Provide a fresh CM-11 Concepts Snapshot CSV and Import Source (folder or ZIP), choose Dry-Run Plan or Live Apply, target Platform (CentOS / Ubuntu Docker / Windows Docker Desktop), and Output Directory.',
            'Check Add to Observation Templates and Deploy Configs via SSH to automatically register forms on Bahmni Clinical and merge/deploy app.json, formConditions.js, and skipLogics.json (for MoH customized Docker) with automatic backups.',
            'Resumption: If an import is interrupted mid-run (e.g. 975/1665 concepts), resuming that job continues strictly from the remaining uncreated records using cm13_import_state.jsonl instead of restarting from zero.',
          ],
        },
        {
          id: 'cm16',
          title: 'CM-16 Bahmni Config Merger & SSH Deployer',
          items: [
            'Safely fetch existing hospital app.json & formConditions.js via SSH, Saved Connection HTTPS, or manual Upload; merge with CM-13 generated configs preserving existing hospital rules; and deploy via SSH (with automatic timestamped backup + one-click Rollback to Backup button on failure/verification).',
          ],
        },
        {
          id: 'cm17',
          title: 'CM-17 Tabular Form & Dashboard Importer (Bahmni WHO LCG / Partograph)',
          items: [
            'Supports freshly generated or packaged WHO LCG / Tabular ZIPs or folders (even on clean VMs without prior CM-13 bulk import). Provide Form Package ZIP/folder, Concepts Snapshot (recommended), Output Directory.',
            'In Tabular View & Dashboard Placement: select Widget Mode Interactive Table Grid / WHO LCG + Forms 2.0 (Recommended) so the editable live-updating table renders right inside Consultation → Observations alongside obsToObsFlowSheet/dashboard views, choose Table Placement (Inside Consultation → Observations Only recommended, or Patient Dashboard Tabs), keep Auto-Enable Allow Decimal + Add to Observation Templates + Auto-Publish Forms 2.0 + Deploy Configs via SSH enabled.',
          ],
        },
      ],
      steps: [
        'Start by exporting a fresh CM-11 Concepts Snapshot CSV from the target Bahmni server before running CM-13 or CM-17 (unless importing standalone LCG on a clean box with CM-17).',
        'Pick your tool tile (CM-11 .. CM-17) at the top — full untruncated names appear clearly on every card.',
        'Set Platform mode (CentOS Bare-Metal, Ubuntu Docker, or Windows Docker Desktop) to match Settings → Bahmni SSH.',
        'Run Dry-Run first for CM-13 / CM-16 / CM-17, inspect config_rewrite_report.csv / plan summaries, then execute Live Apply / SSH Deploy.',
      ],
      fields: [
        {
          section: 'CM-11 Exporter',
          name: 'Export Mode, Server URL, Batch Size/Delay & Output Filename',
          requirement: 'Required',
          whatToFill: 'Keep Auto (Recommended), select Gentle Throttling on busy hospital servers, and save concepts.csv.',
          example: 'Auto · Standard (250 / 500ms) · concepts.csv',
        },
        {
          section: 'CM-13 Bulk Importer',
          name: 'Concepts Snapshot, Import Source, Add to Obs Templates, Deploy via SSH & Validation/Throttling',
          requirement: 'Required',
          whatToFill: 'Upload CM-11 concepts.csv + converted folder/ZIP; keep Add to Observation Templates & Deploy Configs via SSH checked.',
          example: 'API Mode · Dry-Run then Apply',
        },
        {
          section: 'CM-16 Config Merger',
          name: 'Source Mode (SSH/HTTPS/Upload), CM-13 Zip or Config JSON/JS & SSH Overrides',
          requirement: 'Required',
          whatToFill: 'Fetch hospital app.json & formConditions.js via SSH, merge CM-13 outputs, and deploy with auto-backup.',
          example: 'Bahmni SSH Saved Connection',
        },
        {
          section: 'CM-17 Tabular / LCG',
          name: 'Form Package, Widget Mode, Table Placement, Allow Decimal, Auto-Publish & SSH Deploy',
          requirement: 'Required',
          whatToFill: 'Upload LCG/Partograph ZIP; pick Interactive Table Grid + Inside Consultation Observations Only; enable Allow Decimal & Auto-Publish.',
          example: 'LCG ZIP · Interactive Table Grid · Observations',
        },
      ],
      outputs: [
        'Downloadable concepts CSV/ZIP packages, merged app.json/formConditions.js/skipLogics.json configs, backup archives, and live Rollback button when SSH deploy runs.',
      ],
      tips: [
        'On CM-13/CM-17 live applies, keep Concepts Snapshot current so existing concepts reuse UUIDs cleanly instead of creating duplicates.',
        'If SSH config deployment needs reverting, click Rollback to Backup right inside the job results card.',
      ],
    },
  ],
};
