/**
 * Integrated User Guide Data — Workspace, Overview, SmartCare Migration,
 * Server Management, and Settings/RBAC modules.
 */

export const GETTING_STARTED_MODULE = {
  id: 'getting-started',
  number: '1',
  title: 'Getting Started & Workspace Navigation',
  accent: 'teal',
  moduleKey: null,
  summary:
    'Sign in safely, navigate the workspace using the Sidebar or Command Palette (Ctrl+K), switch languages/themes, inspect server health, and use inline (i) field hints.',
  pages: [
    {
      id: 'login-session',
      title: 'Sign In, Password Rotation & Session Security',
      route: '/login',
      matchRoutes: ['/login'],
      badge: 'Access',
      purpose:
        'Authenticate with your IMNID Hub account and complete first-login password rotation when required by your administrator.',
      prerequisites: [
        'Your IMNID Hub username and initial password created by an Administrator in Settings → Users.',
        'Browser access to your local or hospital IMNID Hub URL (for example http://localhost:3000).',
      ],
      steps: [
        'Open the IMNID Hub login page and review the top-right controls if you want Light/Dark mode or English / አማርኛ (Amharic) interface language.',
        'Enter your Username and Password (use the eye icon inside the password box to verify spelling, and watch for Caps Lock warnings).',
        'Click Sign In. If your account is flagged for first-login password rotation, complete the two password fields (at least 8 characters and matching) and click Save Password & Continue.',
        'During work, inactive sessions warn you before the 10-minute idle timeout; click Stay Signed In to extend your session without losing unsaved form work.',
      ],
      fields: [
        {
          section: 'Login Form',
          name: 'Username',
          requirement: 'Required',
          whatToFill: 'Your assigned account username (case-sensitive, no leading/trailing spaces).',
          example: 'admin or mch_data_officer',
        },
        {
          section: 'Login Form',
          name: 'Password',
          requirement: 'Required',
          whatToFill: 'Your account password. Use the Show/Hide eye icon to inspect characters.',
          example: 'At least 8 characters',
        },
        {
          section: 'First-Login / Rotation Dialog',
          name: 'New Password & Confirm New Password',
          requirement: 'Conditional',
          whatToFill: 'Shown only when an admin requires a password change or when changing password from the Topbar menu. Must be >= 8 characters and match.',
          example: 'Strong hospital passphrase (>= 8 chars)',
        },
      ],
      outputs: [
        'Redirects to the Dashboard (or directly to your first permitted module if Dashboard access is restricted).',
      ],
      tips: [
        'Restarting or updating IMNID Hub refreshes active server versions cleanly; re-sign in if prompted after a server upgrade.',
        'Users only see modules granted View or Edit permission by an Administrator.',
      ],
    },
    {
      id: 'workspace-shell',
      title: 'Workspace Layout, Command Search & Inline Help',
      route: '/guide',
      matchRoutes: [],
      badge: 'Navigation',
      purpose:
        'Navigate quickly across modules, monitor live background jobs and external servers from the Topbar, search anything with Ctrl+K, and open contextual How-to-Use help on any screen.',
      prerequisites: ['Signed into any IMNID Hub role (Viewer, Custom, Operator, or Admin).'],
      steps: [
        'Use the left Sidebar to switch between modules; drag the vertical divider border to resize it or press [ to collapse/expand it.',
        'Press Ctrl+K (or click the Topbar search box) to open the Command Palette and jump straight to any tool, report, recent job, or User Guide topic.',
        'Click the Topbar Connected status pill anytime to see live reachability across OpenMRS 3, Bahmni, DHIS2 Online/Offline/MOH, REDCap, and FHIR SHR, or trigger Test All.',
        'Click the Activity Bell / Background Dock icon to watch running jobs or resume interrupted jobs from checkpoints.',
        'Hover or click the small (i) info icon next to any form label or toggle anywhere in IMNID Hub to pin its plain-language field explanation; click How to Use in any page header to inspect that page’s guide alongside your form.',
      ],
      fields: [
        {
          section: 'Topbar Controls',
          name: 'Search Bar (Ctrl+K)',
          requirement: 'Shortcut',
          whatToFill: 'Type any tool name, CM code (e.g. CM-18), job ID, action (theme/language), or "guide".',
          example: 'delivery register, db backup, bahmni',
        },
        {
          section: 'Topbar Controls',
          name: 'Connected Status Pill',
          requirement: 'Monitor',
          whatToFill: 'Click to inspect connection health details or run Test All endpoint pings.',
          example: '6/7 Connected',
        },
        {
          section: 'Topbar Controls',
          name: 'Language (EN / አማ) & Theme (Light / Dark)',
          requirement: 'Preference',
          whatToFill: 'Click to switch UI labels between English and Amharic, or toggle Dark/Light appearance.',
          example: 'EN / አማ',
        },
        {
          section: 'Page Header & Panels',
          name: 'How to Use Button & (i) Field Icons',
          requirement: 'Help',
          whatToFill: 'Click (i) to pin/close field tooltips (Esc closes); click How to Use in the header for the slide-over guide.',
          example: 'Opens guide without clearing unsaved inputs',
        },
      ],
      outputs: [
        'Fast single-click navigation, live SSE job notifications via toasts, and accessible inline documentation without leaving active forms.',
      ],
      tips: [
        'Press ? when not typing in a text field to view all global keyboard shortcuts (Ctrl+K, [, Esc, ?, Left/Right resize).',
        'View-only accounts can still preview reports, logs, schedules, and open this User Guide, while Sync/Execute/Save buttons stay safely disabled.',
      ],
    },
  ],
};

export const OVERVIEW_MODULE = {
  id: 'overview',
  number: '2',
  title: 'Overview & Job Monitor',
  accent: 'teal',
  moduleKey: 'dashboard',
  summary:
    'Monitor hospital data-sync KPIs, daily patient counts, pathway breakdowns, external server reachability, and inspect or resume every background job.',
  pages: [
    {
      id: 'dashboard',
      title: 'Dashboard & Sync Telemetry',
      route: '/',
      matchRoutes: ['/'],
      badge: 'Overview',
      permissionNote: 'View permission displays telemetry and logs; Edit permission enables live Test All endpoint checks and CSV export.',
      purpose:
        'Review total sync executions, newborn and mother sync counts across pipelines, daily trend charts, Quick Actions shortcuts, and live external system health.',
      prerequisites: ['Dashboard access enabled for your user account.'],
      steps: [
        'Review the 4 top KPI cards: Total Executions, Successful rate, Active Workers, and Configured Servers.',
        'Choose a Date Window preset (Today, 7D, 14D, 30D, 90D, All Time) or set custom Start/End dates, then pick Pipeline Scope (All Sources, OpenMRS 3, Bahmni, SmartCare → O3, Data Management) and Cohort Filter (Newborns, Mothers, All Patients).',
        'Inspect the Daily Sync Trend chart, Pathway Breakdown bar chart, and Transfer Method donut chart, or expand the Daily Sync Breakdown Ledger and click Export Daily CSV.',
        'Use Server Status cards to run Test all connections or ping an individual endpoint.',
        'Use Quick Actions cards to jump straight into common workflows such as Bahmni Sync, O3 Sync, RMH/NCH Reports, or Database Backup.',
      ],
      fields: [
        {
          section: 'Analytics Filter Bar',
          name: 'Date Window / Analytics Start & End Date',
          requirement: 'Optional',
          whatToFill: 'Click a quick preset button (Today .. All Time) or pick custom YYYY-MM-DD start and end dates.',
          example: '30D',
        },
        {
          section: 'Analytics Filter Bar',
          name: 'Pipeline Scope',
          requirement: 'Optional',
          whatToFill: 'Filter analytics charts by All Sources or isolate OpenMRS 3, Bahmni, SmartCare, or Data Management.',
          example: 'All Sources',
        },
        {
          section: 'Analytics Filter Bar',
          name: 'Filter Synced Cohort',
          requirement: 'Optional',
          whatToFill: 'Switch chart metrics between Newborns only, Mothers only, or All Patients.',
          example: 'All Patients',
        },
        {
          section: 'Ledger & Health',
          name: 'Show Zero Days Toggle / Search',
          requirement: 'Optional',
          whatToFill: 'Include days with zero synced records or keep only active sync days before clicking Export Daily CSV.',
          example: 'Unchecked for active days only',
        },
      ],
      outputs: [
        'Real-time visual telemetry plus optional daily_sync_ledger.csv download.',
      ],
      tips: [
        'On a fresh installation with zero jobs, a Quick Setup Guide banner appears at the top with a direct link to Settings & Connections.',
      ],
    },
    {
      id: 'job-monitor',
      title: 'Job Monitor & Checkpoint Resumption',
      route: '/jobs',
      matchRoutes: ['/jobs'],
      badge: 'Operations',
      permissionNote: 'View inspects job logs and downloads log files; Edit can Cancel running jobs and Resume interrupted jobs.',
      purpose:
        'Track every running, completed, failed, or canceled background job in real time, inspect live/historical logs, download logs, or resume interrupted imports/syncs from saved checkpoints.',
      prerequisites: ['Jobs permission (View or Edit) enabled in User Management.'],
      steps: [
        'Filter the execution ledger using status chips (All, Running, Completed, Failed, Cancelled), module filters, or search by job ID/message.',
        'Switch between Compact and Comfortable row density or click Refresh to update the list.',
        'Click a job row to open its full live LogViewer panel: search log text, filter by INFO / WARN / ERROR levels, or click Download Logs.',
        'If a bulk concept import or EMR sync stopped partway (for example after network outage or server restart), click Resume on the job or use Checkpoint Resume so execution continues from the last processed batch instead of starting from zero.',
        'To halt a long-running background task, click Cancel Job (Edit permission required).',
      ],
      fields: [
        {
          section: 'Filters',
          name: 'Status Chips & Module Filter',
          requirement: 'Optional',
          whatToFill: 'Click a status pill (e.g. Failed or Running) and/or select a specific module.',
          example: 'Running / All',
        },
        {
          section: 'Filters',
          name: 'Search Input',
          requirement: 'Optional',
          whatToFill: 'Enter a job ID prefix, facility name, or error keyword.',
          example: 'dbdec111 or bahmni',
        },
        {
          section: 'LogViewer Toolbar',
          name: 'Log Level & Search',
          requirement: 'Optional',
          whatToFill: 'Filter streamed terminal output to Errors/Warnings only or search for a patient MRN/concept name.',
          example: 'Level = ERROR',
        },
      ],
      outputs: [
        'Streaming SSE progress bar, downloadable .log diagnostics file, and newly resumed job execution when Resume is clicked.',
      ],
      tips: [
        'Long scheduled syncs and DB backups run in the background even if you close the browser tab; open Job Monitor later to inspect results.',
      ],
    },
  ],
};

export const SMARTCARE_MODULE = {
  id: 'smartcare',
  number: '3',
  title: 'SmartCare to OpenMRS 3 Migration',
  accent: 'amber',
  moduleKey: 'smartcare',
  summary:
    'Migrate legacy SmartCare CSV extracts into OpenMRS 3.x with column mapping, Luhn check-digit MRN generation, RFC-4122 UUID normalization, dry-run auditing, and batch progress streaming.',
  pages: [
    {
      id: 'smartcare-migration',
      title: 'SmartCare to OpenMRS 3.x Wizard',
      route: '/smartcare',
      matchRoutes: ['/smartcare'],
      badge: '4-Step Wizard',
      permissionNote: 'View can inspect dry-runs and past migrations; Edit is required to upload files and trigger live patient migration.',
      purpose:
        'Convert legacy SmartCare patient CSV extracts into valid OpenMRS 3.x patient records with MRN formatting (\\d{6}-\\d Luhn digit) and normalized UUIDs.',
      prerequisites: [
        'Configure OpenMRS 3.x URL and REST credentials in Settings → Connections Vault and confirm status is Connected.',
        'Export your SmartCare patient table as a .csv file.',
      ],
      steps: [
        'Step 1 (CSV Data Source): Upload a SmartCare CSV via the dropzone or choose an already uploaded server preset file, then verify the live OpenMRS 3.x connection badge and click Next: Configure & Audit.',
        'Step 2 (Configure & Audit): Map your CSV columns to Primary ID (MRN), Sex/Gender, First/Middle/Last Name, and Date of Birth (either Single Date Column or Separate Year/Month/Day + Fallback Age). Expand Optional Contact & Address Details if migrating phone, Woreda, Zone, Region, Kebele, or House Number.',
        'Optionally set a Row Limit (e.g. 10) for safe testing and click Run Dry Run. Inspect the Records Preview, Issues & Warnings, and OpenMRS REST Payload tabs.',
        'Step 3 (Target Confirmation): Review target OpenMRS 3.x URL, DOB mode, Legacy GUID setting, and validated record count, then click Import to OpenMRS 3.x and confirm.',
        'Step 4 (Live Migration): Watch real-time SSE progress, error report download link, and completion summary.',
      ],
      fields: [
        {
          section: 'Step 1: CSV Data Source',
          name: 'CSV File Dropzone / Preset File',
          requirement: 'Required',
          whatToFill: 'Drag-and-drop your SmartCare export CSV or choose a pre-uploaded file from the Preset dropdown.',
          example: 'smartcare_patients_export.csv',
        },
        {
          section: 'Step 2: Controls',
          name: 'Row Limit',
          requirement: 'Optional',
          whatToFill: 'Leave blank/0 to process all rows, or enter a small number (e.g. 10 or 50) for pilot testing.',
          example: '25 for pilot test; blank for full migration',
        },
        {
          section: 'Step 2: Basic Patient Fields',
          name: 'Primary ID (MRN), Legacy ID, Sex / Gender',
          requirement: 'Required',
          whatToFill: 'Select the matching CSV header for patient MRN and gender; optionally map Legacy ID (32-char GUID).',
          example: 'PrimaryID → MRN, Sex → Sex',
        },
        {
          section: 'Step 2: Name & Birthdate',
          name: 'First / Middle / Last Name & Date of Birth Mode',
          requirement: 'Required',
          whatToFill: 'Map name columns; pick Single Date Column (map Birth Date Column) or Separate Day/Month/Year + Registration/Fallback Age.',
          example: 'Single Date Column → DOB',
        },
        {
          section: 'Step 2: Advanced Options (Expand)',
          name: 'Phone Number, Woreda, Zone, Region, Kebele, House Number',
          requirement: 'Optional',
          whatToFill: 'Expand Optional Contact & Address Details only if your CSV includes demographic address columns.',
          example: 'Leave unmapped if unavailable in CSV',
        },
      ],
      outputs: [
        'Dry-Run returns Records Preview table, Issues & Warnings list, and sample OpenMRS REST payloads; Live Migration creates patients in OpenMRS 3.x and generates an error report CSV if any rows fail.',
      ],
      tips: [
        'Always run a 10–25 row Dry Run first whenever migrating a new clinic SmartCare export so invalid dates or missing Sex codes are caught before writing to OpenMRS.',
      ],
    },
  ],
};

export const SERVER_MANAGEMENT_MODULE = {
  id: 'server-management',
  number: '8',
  title: 'Server Management (Backup & Restore)',
  accent: 'sky',
  moduleKey: 'server_management',
  summary:
    'Browse any folder on the computer running IMNID Hub, automate compressed (.sql.gz) or plain (.sql) backups for OpenMRS 3 & Bahmni (Docker or Bare-Metal, Local or SSH), manage retention/catch-up, and safely restore databases with automatic pre-restore snapshots.',
  pages: [
    {
      id: 'server-management-overview',
      title: 'Server Management Hub',
      route: '/server-management',
      matchRoutes: ['/server-management'],
      badge: 'Overview',
      purpose:
        'View live OpenMRS 3 container health metrics, backup directory disk usage, and launch Database Backup or Database Restore.',
      prerequisites: ['Server Management permission enabled.'],
      steps: [
        'Inspect the top Server & Container Telemetry cards to confirm database container detection and available disk space.',
        'Click Database Backup to configure manual/scheduled backups or inspect existing dump archives.',
        'Click Database Restore when recovering or cloning a database from a backup archive or uploaded .sql/.sql.gz file.',
      ],
      fields: [],
      outputs: ['Recent server backup & restore job ledger at the bottom of the hub page.'],
      tips: ['Database Backup and Database Restore are separated into distinct workflows to prevent accidental overwrites.'],
    },
    {
      id: 'db-backup',
      title: 'Database Backup (Manual & Scheduled)',
      route: '/server-management/db-backup',
      matchRoutes: ['/server-management/db-backup', '/server-management/backup', '/server-management/backups'],
      badge: 'Backup',
      permissionNote: 'View inspects existing backups and schedules; Edit creates/triggers backups, schedules, and file deletions.',
      purpose:
        'Run immediate or cron-scheduled MariaDB/MySQL backups for OpenMRS 3 (Docker) or Bahmni 0.93/2.x (CentOS Bare-Metal or Docker) directly onto any writable folder on the IMNID Hub host computer.',
      prerequisites: [
        'For Local Docker backups on Linux, ensure IMNID Hub backend has Docker socket access (DOCKER_GID configured in .env) and host filesystem mount (/host) active.',
        'For Remote SSH backups, either configure Bahmni SSH in Settings Vault or enter SSH Host, Port, Username, and Password.',
      ],
      steps: [
        'Step 1 (Target EMR Database): Choose EMR System (OpenMRS 3 or Bahmni), Bahmni Deployment (Auto-detect, Bare-Metal, or Docker), Server Location (Local Server vs Remote Linux SSH), and Backup File Format (.sql.gz recommended or .sql).',
        'Click Test DB Connection (or Test SSH & DB) to confirm credentials and container/database auto-detection. Open Advanced Container & Database Overrides only if you need a custom container name, DB name, or manual MySQL credentials.',
        'Step 2 (Backup Destination & Retention): In Backup Folder, type any path on the IMNID Hub host computer, pick a quick preset, or click Browse Local... to open the Host Folder Browser (navigate folders/drives across the host and create new folders with + New Folder).',
        'Set Filename Prefix (for example openmrs-backup or bahmni-backup) and Keep Last Backups retention count (0 keeps all backups).',
        'Click Backup Now to run immediately, OR configure Step 3 (Automatic Schedule): enter Schedule Name, check Catch up missed backups on startup & Enabled, choose frequency/time in Schedule Builder, and click Save Automatic Schedule.',
        'Manage existing schedules (Run Now, Pause/Enable, Edit, Delete) and saved archive files (Download, Delete) in the tables below.',
      ],
      fields: [
        {
          section: 'Step 1: Target EMR Database',
          name: 'EMR System',
          requirement: 'Required',
          whatToFill: 'Select OpenMRS 3 (Docker MariaDB/MySQL) or Bahmni 0.93 / 2.x.',
          example: 'OpenMRS 3 or Bahmni',
        },
        {
          section: 'Step 1: Target EMR Database',
          name: 'Bahmni Deployment',
          requirement: 'Conditional',
          whatToFill: 'Shown for Bahmni. Choose Auto-detect, CentOS/Linux Bare-Metal MySQL, or Bahmni Docker.',
          example: 'Auto-detect',
        },
        {
          section: 'Step 1: Target EMR Database',
          name: 'Server Location',
          requirement: 'Required',
          whatToFill: 'Choose Local Server (Same Machine) when EMR runs on this host, or Remote Linux Server (via SSH) when EMR is on another server.',
          example: 'Local Server / Remote SSH',
        },
        {
          section: 'Step 1: Target EMR Database',
          name: 'Backup File Format',
          requirement: 'Required',
          whatToFill: 'Select Compressed SQL (.sql.gz, ~10x smaller) or Plain SQL (.sql).',
          example: '.sql.gz',
        },
        {
          section: 'Step 1: Remote SSH (when SSH)',
          name: 'Use saved Bahmni SSH connection / SSH Host, Port, Username, Password, Use sudo',
          requirement: 'Conditional',
          whatToFill: 'For Bahmni SSH you can reuse Settings Vault SSH credentials or enter Host IP, Port (22), Username, Password, and enable sudo if required.',
          example: '172.16.75.128, port 22, root/bmh',
        },
        {
          section: 'Step 1: Advanced Overrides',
          name: 'DB Container Name, Database Name, Override MySQL Credentials',
          requirement: 'Optional',
          whatToFill: 'Leave blank for auto-detection from running container/.env/runtime.properties; set manually only when auto-detect cannot determine DB user/password.',
          example: 'DB Container: openmrs-production-db-1, DB: openmrs',
        },
        {
          section: 'Step 2: Destination & Retention',
          name: 'Backup Folder',
          requirement: 'Required',
          whatToFill: 'Absolute folder path on the computer running IMNID Hub (Linux/macOS /path or ~/folder; Windows C:\\IMNID-Backups or D:\\Backups). Use Browse Local... to navigate host drives/folders or create a folder. Note: browser-only [Local Folder] tokens are blocked for background schedules.',
          example: '/home/backup or D:\\HospitalBackups',
        },
        {
          section: 'Step 2: Destination & Retention',
          name: 'Filename Prefix & Keep Last Backups',
          requirement: 'Optional',
          whatToFill: 'Prefix added before timestamp (<prefix>-YYYYMMDD-HHMMSS.sql.gz). Keep Last Backups prunes older matching files after success (default 30; 0 keeps all).',
          example: 'openmrs-backup · Keep 30',
        },
        {
          section: 'Step 3: Automatic Schedule',
          name: 'Schedule Name, Catch up missed backups, Enabled, Cron Schedule',
          requirement: 'Conditional',
          whatToFill: 'Required when saving an automatic schedule. Keep Enabled checked so timer runs; check Catch-up so hospital PCs powered off overnight still run missed backups on boot.',
          example: 'Nightly OpenMRS 3 DB Backup · Daily 02:00',
        },
      ],
      outputs: [
        'Verified atomic backup archive (<prefix>-YYYYMMDD-HHMMSS.sql.gz or .sql) written directly to the selected host folder, listed in Existing Backup Files with Download and Delete actions.',
      ],
      tips: [
        'Why DB Container Name is inside Advanced Options: IMNID Hub auto-detects MariaDB/MySQL containers (such as openmrs-production-db-1 or openmrsdb) and reads their credentials automatically.',
        'Deleting a schedule or missing backup row succeeds cleanly even if the folder or files on disk were deleted externally.',
        'On Windows/remote computers, backups save to the computer where IMNID Hub itself is installed.',
      ],
    },
    {
      id: 'db-restore',
      title: 'Database Restore (Safe Recovery)',
      route: '/server-management/db-restore',
      matchRoutes: ['/server-management/db-restore', '/server-management/restore'],
      badge: 'High-Impact',
      permissionNote: 'Requires Edit permission in Server Management to execute a database restore.',
      purpose:
        'Restore a saved host `.sql`/`.sql.gz` archive or uploaded dump file back into OpenMRS 3 or Bahmni with automatic pre-restore safety snapshot, service pause/restart, post-restore table verification, and typed confirmation.',
      prerequisites: [
        'Valid .sql or .sql.gz backup dump created by MariaDB/MySQL dump.',
        'Target database running and reachable locally or via SSH.',
      ],
      steps: [
        'Select Target EMR System (OpenMRS 3 or Bahmni), Bahmni Deployment Type, and Server Location (Local or Remote SSH), then click Test Target DB (or Test SSH & DB).',
        'Expand Advanced Container & Database Overrides only if restoring into a non-standard container name, database name, or custom credentials.',
        'Under Source Backup File, choose either Saved Backup File on Host (browse host folder and select an archive from the list) or Upload .sql / .sql.gz File from Browser (upload via dropzone).',
        'Configure Safety & Application Restart Options: keep Take automatic pre-restore safety backup first (Recommended) enabled and verify the safety snapshot folder; keep Pause & restart application service enabled to avoid hibernate/cache locks.',
        'Type the exact word RESTORE in the confirmation box to unlock the Restore Database button, submit, and monitor live restore + table verification logs.',
      ],
      fields: [
        {
          section: 'Target Database',
          name: 'Target EMR System, Deployment Type & Server Location',
          requirement: 'Required',
          whatToFill: 'Match the EMR database being overwritten (OpenMRS 3 vs Bahmni; Local vs Remote SSH).',
          example: 'OpenMRS 3 · Local',
        },
        {
          section: 'Source Backup File',
          name: 'Backup Source Mode',
          requirement: 'Required',
          whatToFill: 'Pick Saved Backup File (select Backup Folder via Browse Local... and click a file) or Upload File from Browser (.sql/.sql.gz).',
          example: 'openmrs-backup-20261215-020001.sql.gz',
        },
        {
          section: 'Safety Guards',
          name: 'Take automatic pre-restore safety backup first',
          requirement: 'Recommended',
          whatToFill: 'Keep checked so IMNID Hub creates a timestamped pre-restore-<emr>-*.sql.gz snapshot before touching live data.',
          example: 'Checked (saves to safety folder)',
        },
        {
          section: 'Safety Guards',
          name: 'Pause & restart application service during restore',
          requirement: 'Recommended',
          whatToFill: 'Temporarily stops sibling OpenMRS/Bahmni backend container (or bare-metal service) during SQL streaming and restarts it automatically even if an error occurs.',
          example: 'Checked',
        },
        {
          section: 'Confirmation',
          name: 'Type "RESTORE" to unlock',
          requirement: 'Required',
          whatToFill: 'Type RESTORE in uppercase to explicitly acknowledge database replacement.',
          example: 'RESTORE',
        },
      ],
      outputs: [
        'Pre-restore safety backup file (when enabled), live SQL import progress log, post-restore table count verification, and automatic app restart.',
      ],
      tips: [
        'If IMNID Hub runs inside Docker and the Bahmni host is a separate CentOS bare-metal VM/server, select Remote Linux Server (via SSH) mode so service stop/start executes cleanly over SSH.',
      ],
    },
  ],
};

export const SETTINGS_MODULE = {
  id: 'settings',
  number: '9',
  title: 'Settings, Connections, Users & Security',
  accent: 'teal',
  moduleKey: 'settings',
  summary:
    'Manage encrypted server credentials in the Vault, TLS/CA overrides, granular per-module View/Edit & facility-scoped user accounts (Admin), and the Security Audit Trail.',
  pages: [
    {
      id: 'settings-connections',
      title: 'Server Connections & Credentials Vault',
      route: '/settings',
      matchRoutes: ['/settings'],
      badge: 'Vault',
      permissionNote: 'View displays configured URLs cleanly without revealing secrets; Edit updates URLs, usernames, passwords/tokens, and TLS settings.',
      purpose:
        'Store encrypted base URLs, credentials, SSH deployment targets, API tokens, and custom TLS certificates centrally so every pipeline, report, and backup job uses verified connections automatically.',
      prerequisites: ['Server URLs and service account credentials for connected clinical/DHIS2/REDCap servers.'],
      steps: [
        'Open Settings → Server Connections Vault. Notice each connection card shows Effective URL, source badge (Vault or Env), and last connection test result.',
        'For any external server (DHIS2 Online, DHIS2 Offline, DHIS2 MOH, OpenMRS 3.x, Bahmni 0.93, REDCap, FHIR SHR, Mediator), update Base URL, Username, and click Change Secret to set a new encrypted password or API token.',
        'For Bahmni Server (SSH), select the target Platform toggle first: CentOS Bare-Metal, Ubuntu/Linux Docker, or Windows Docker Desktop, then enter SSH host/user/password (or local Windows Docker info).',
        'Expand Advanced TLS & Certificate Options only when connecting to self-signed HTTPS servers (disable strict TLS verification or paste a custom PEM CA certificate).',
        'Click Save Changes and then Test Connection on each card to verify green OK status before running pipelines.',
      ],
      subSections: [
        {
          id: 'vault-systems',
          title: 'All 9 Vault Systems Covered',
          items: [
            'DHIS2 Online (Central Server) & DHIS2 Offline (Local Instance): Used by Interop pipelines, Data Management Direct Sync, Schedulers, Data Dictionary, and HMIS.',
            'DHIS2 MOH (National Aggregate Server): Used by MOH Aggregate Report Exporter.',
            'OpenMRS 3.x: Used by SmartCare Migration, OpenMRS 3 Pipeline, Concepts CM-02..CM-18, and HMIS OpenMRS 3 reports/registers.',
            'Bahmni 0.93: Used by Bahmni Pipeline, Concept Tools (CM-11..CM-17), and HMIS Bahmni reports/registers.',
            'Bahmni Server (SSH): Used for automated SSH deployment of app.json / formConditions.js / skipLogics.json / dashboard.json (CM-13, CM-16, CM-17), OpenMRS 3 O3 SPA deploy (CM-18), and Remote SSH Database Backup/Restore.',
            'REDCap: API URL + API Token used by DHIS to REDCap Sync and Data Management Scheduler.',
            'FHIR R4 Server / Shared Health Record (SHR) & Mediator: Optional external SHR push endpoint and mediator service URL.',
          ],
        },
      ],
      fields: [
        {
          section: 'Connection Card',
          name: 'Server Base URL',
          requirement: 'Required',
          whatToFill: 'Full HTTP/HTTPS URL (without trailing slash) for REST APIs, or ssh://host:port/path for Bahmni SSH.',
          example: 'https://imnid.aau.edu.et/dhis or http://localhost/openmrs',
        },
        {
          section: 'Connection Card',
          name: 'Username / Account & Secret / Password / Token',
          requirement: 'Required',
          whatToFill: 'Service username (or REDCap API token secret). Stored AES-encrypted on save; existing secrets remain unchanged unless Change Secret is clicked.',
          example: 'admin / API token',
        },
        {
          section: 'Bahmni SSH Card',
          name: 'Target Platform Toggle',
          requirement: 'Conditional',
          whatToFill: 'Pick CentOS Bare-Metal, Ubuntu Docker, or Windows Docker Desktop so SSH paths and container commands auto-format properly.',
          example: 'Ubuntu Docker',
        },
        {
          section: 'Advanced TLS & Certificate Options',
          name: 'Verify HTTPS/TLS certificates & Custom CA Certificate',
          requirement: 'Optional',
          whatToFill: 'Disable verification only on trusted internal LAN self-signed certs, or paste your facility root CA PEM block.',
          example: '-----BEGIN CERTIFICATE-----...',
        },
      ],
      outputs: [
        'Encrypted vault entries in SQLite and instant endpoint health verification badges synced across the Topbar status pill.',
      ],
      tips: [
        'If IMNID Hub navigates away while you have unsaved edits in Settings, an Unsaved Changes guard prompts before discarding changes.',
      ],
    },
    {
      id: 'user-management',
      title: 'User Management & Facility-Scoped RBAC',
      route: '/settings?tab=users',
      matchRoutes: ['/settings?tab=users'],
      badge: 'Admin Only',
      permissionNote: 'Visible and editable strictly by Administrator accounts.',
      purpose:
        'Create user accounts, apply curated Role Presets or granular per-module None / View / Edit permissions, restrict users to specific facilities, and trigger forced password resets.',
      prerequisites: ['Logged in as an Administrator (admin role).'],
      steps: [
        'Open Settings → User Management tab (Admin only) and use Search users to locate an account.',
        'Click Create User to open the full account dialog.',
        'Enter Username and Initial Password (min 8 chars), choose Assigned Role (Administrator, Full Operator, Custom Module Access, or Viewer), or click a quick Role Preset (Data Sync Officer, HMIS/M&E Officer, Forms & Concepts Engineer, Full Operator).',
        'Fine-tune the Module Access & Privileges matrix: assign No Access, View (inspect/preview/download), or Edit / Sync (run jobs/schedules/saves) per module.',
        'Under Facility Access Scope, leave * (All Facilities) or pick specific hospital codes/names so non-admin users only act within their authorized facilities.',
        'Optionally keep Change on First Login enabled so the user sets their own private password at first sign-in.',
      ],
      fields: [
        {
          section: 'Create / Edit User Modal',
          name: 'Username & Initial Password',
          requirement: 'Required',
          whatToFill: 'Unique username and >= 8-character password (optional New Password when editing an existing user).',
          example: 'leku_hmis / StrongTempPass1!',
        },
        {
          section: 'Role & Presets',
          name: 'Assigned Role & Role Presets',
          requirement: 'Required',
          whatToFill: 'Choose Admin, Full Operator, Custom, or Viewer, or click a Role Preset card to populate all 9 modules in one click.',
          example: 'HMIS / M&E Officer preset',
        },
        {
          section: 'Permission Matrix',
          name: 'Per-Module Access (None / View / Edit)',
          requirement: 'Required',
          whatToFill: 'Set None (hidden from Sidebar), View (read-only notice & disabled writes), or Edit / Sync per module.',
          example: 'Dashboard=View, HMIS=Edit, Settings=None',
        },
        {
          section: 'Facility Scope Picker',
          name: 'Allowed Facilities',
          requirement: 'Optional',
          whatToFill: 'Search facilities and toggle allowed hospitals, or enter a Custom facility code.',
          example: '["*"] or ["ADMT", "HWS"]',
        },
      ],
      outputs: [
        'Immediately updates user permissions, Sidebar visibility, API route guards, and records an audit event.',
      ],
      tips: [
        'Granting Dashboard = View alongside HMIS = Edit lets M&E staff monitor KPIs and run monthly RMH/NCH reports without accessing Concept Tools or Server Backups.',
      ],
    },
    {
      id: 'security-audit-log',
      title: 'Security Audit Trail',
      route: '/settings?tab=audit',
      matchRoutes: ['/settings?tab=audit'],
      badge: 'Admin Only',
      permissionNote: 'Admin-only compliance ledger recording logins, RBAC edits, vault updates, and job executions.',
      purpose:
        'Audit who signed in, changed credentials, edited users/permissions, or triggered/canceled jobs across the platform and export filtered audit logs to CSV.',
      prerequisites: ['Logged in as an Administrator.'],
      steps: [
        'Open Settings → Security Audit Trail.',
        'Filter by Category chips (All Events, Auth, Users, Connections, Jobs) and type any actor username, target, or detail text in Search.',
        'Click any column header to sort ascending/descending or toggle Compact / Comfortable density.',
        'Click Export CSV to download the filtered security audit trail for compliance reporting.',
      ],
      fields: [
        {
          section: 'Audit Filter Toolbar',
          name: 'Audit Category Filter',
          requirement: 'Optional',
          whatToFill: 'Narrow events to Auth logins, User RBAC edits, Server Connections updates, or Job actions.',
          example: 'Auth or Users',
        },
        {
          section: 'Audit Filter Toolbar',
          name: 'Search Audit Events',
          requirement: 'Optional',
          whatToFill: 'Filter by actor username, action name, target resource, or status.',
          example: 'password or failed',
        },
      ],
      outputs: [
        'Sortable on-screen security table and downloadable security_audit_logs.csv.',
      ],
      tips: [
        'Filter by Category = Auth and search "failed" to spot repeated failed login attempts quickly.',
      ],
    },
  ],
};
