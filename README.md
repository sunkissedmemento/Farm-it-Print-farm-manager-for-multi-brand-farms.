# Farm-it

### One platform. Multiple brands. Smarter printing.

![Status](https://img.shields.io/badge/status-alpha-orange)
![Python](https://img.shields.io/badge/Python-3.12-blue)
![FastAPI](https://img.shields.io/badge/backend-FastAPI-009688)
![Deployment](https://img.shields.io/badge/deployment-local%20network-blue)

**Farm-it** is a local-first 3D print farm management platform designed to bring printers from different manufacturers into a single web dashboard. The goal is to simplify machine monitoring, print job distribution, filament management, and production workflows without switching between brand-specific applications.

> **Development status:** The current alpha focuses on Bambu Lab LAN communication. Automatic AMS filament loading and active filament verification have been confirmed working in operator hardware testing. Multi-brand support, automated job scheduling, and Raspberry Pi packaging are planned, not yet available. The current application interface is still named Bambu Farm.

## Latest patch update

### v0.1.1-alpha — AMS Automation & Multi-Printer Management

**Date:** December 10, 2026

#### Added

- Automatic AMS filament selection and physical loading for single-filament sliced `.gcode.3mf` jobs.
- Material and color matching, with a fallback to an available spool of the same material when a matching color is unavailable.
- Active AMS tray verification before sending the print-start command.
- Physical spool detection using AMS tray availability telemetry.
- Multi-printer file distribution, upload-only mode, and print-start controls.
- Configurable staggered printer startup and optional sequential heating.
- Per-printer upload and print-start progress reporting.
- Expanded filament brand and color palettes.
- Printer and file search, sorting, and filtering.

#### Improved

- MQTT communication for Bambu Lab P1-series printers, using printer telemetry rather than requiring a broker delivery acknowledgment for AMS loading.
- Print-start commands with legacy and newer AMS mapping formats for conventional four-slot AMS units.
- Per-printer job locking to reduce conflicting upload and print-start requests.
- Printer diagnostics, error reporting, and failed-print acknowledgment.
- External spool detection on printers without an AMS, when supported by reported sensor data.

#### Fixed

- Filament selection without physical loading for supported single-filament 3MF jobs.
- False AMS load failures caused by missing MQTT delivery confirmation.
- Print-start requests proceeding without confirming the selected AMS tray is active.
- Selection of slots reported empty despite previously saved filament information.
- Unintended AMS loading during upload-only operations.

#### Validation and known limitations

- Automatic AMS loading and active filament verification: **confirmed working in operator hardware tests**.
- AMS busy-state handling may still require an operator to wait and retry on the current repository version.
- Exact-color prioritization and batch compatibility display remain areas for refinement.
- Raw `.gcode` jobs are not supported for automatic AMS mapping; use sliced `.gcode.3mf` files instead.
- Multi-filament, dual-nozzle, and broader model/firmware compatibility require further validation.

## Features available in the prototype

- **Live printer dashboard:** Connection status, print progress, temperatures, layer information, and estimated time remaining when reported by the printer.
- **Print controls:** Start compatible jobs, pause, resume, and stop printing over the local network.
- **Multi-printer distribution:** Send files to compatible printers, start prints in batches, configure startup delays, and optionally wait for the previous printer to finish heating.
- **File library:** Upload and manage sliced `.gcode.3mf` and `.gcode` files, read available metadata, and preview G-code layers.
- **Filament management:** View AMS and external spool information; update supported material and color settings and record filament brands.
- **Automatic AMS loading:** For supported single-filament 3MF jobs, select a compatible spool by material and color, load the selected tray if necessary, and verify the active tray before requesting print start.
- **Pre-print checks:** Check printer model, nozzle diameter when available, and filament compatibility; require the operator to confirm the build plate is clear.
- **Job safeguards:** Reduce concurrent requests with per-printer locking, avoid filament changes during upload-only operations, and report unconfirmed AMS loads as failures.
- **Local storage:** Store registered printers, filament brand information, and file metadata in SQLite, with uploaded files stored locally.

## Printer compatibility

| Brand / platform | Status |
| --- | --- |
| Bambu Lab | Initial LAN integration implemented; automatic AMS loading and verification confirmed in operator hardware tests. Broader model and firmware compatibility still require testing. |
| Creality | Proposed future integration |
| Anycubic | Proposed future integration |
| Prusa | Proposed future integration |
| Klipper / Moonraker | Proposed future integration |
| OctoPrint-compatible printers | Proposed future integration |

The objective is to use brand-specific integrations behind a common dashboard. Available controls will depend on each printer's supported interfaces and firmware.

## Technology stack

| Component | Technology |
| --- | --- |
| Backend | Python 3.12, FastAPI, Uvicorn |
| Frontend | HTML, CSS, JavaScript (no Node.js required) |
| Live updates | WebSocket |
| Bambu communication | MQTT over TLS and implicit FTPS |
| Database | SQLite |
| Current development environment | Windows PC / laptop |
| Target standalone deployment | Raspberry Pi 5 (planned) |

## Getting started (Windows)

Requirements: Python 3.12 (add it to PATH), Git, PowerShell, and a compatible Bambu Lab printer reachable on your local network with LAN mode enabled.

Clone the repository:

```powershell
git clone https://github.com/sunkissedmemento/Farm-it-Print-farm-manager-for-multi-brand-farms..git Farm-it
cd Farm-it
```

Start the development server:

```powershell
.\scripts\dev.ps1
```

The script creates a virtual environment, installs the backend dependencies, and launches the application. Open **http://localhost:8080** in your browser. If PowerShell blocks the script, review your execution policy; for a trusted local script, the existing project suggests `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`.

To add a printer, select **Add printer**, then enter its name, local IP address, serial number, and LAN access code. Once connected, upload a compatible sliced file, select one or more compatible printers, review the pre-print checks, and confirm the beds are clear before starting. For automatic AMS printing, use a sliced `.gcode.3mf` file and ensure the spool material and color settings are correct. Auto mode prioritizes compatible material and color; a single-printer job also allows a manual slot override.

To test printer communication independently, run from the repository root after setup (replace the example values):

```powershell
.\.venv\Scripts\python.exe scripts\spike.py 192.168.1.100 YOUR_SERIAL YOUR_LAN_CODE
```

## Configuration

| Environment variable | Default |
| --- | --- |
| `BAMBUFARM_HOST` | `0.0.0.0` |
| `BAMBUFARM_PORT` | `8080` |
| `BAMBUFARM_DATA` | `data/` |
| `BAMBUFARM_FRONTEND` | `frontend/` |
| `BAMBUFARM_SENSOR_BLOCKS` | `1` (external spool sensor check enabled) |

## Project structure

```text
Farm-it/
├── backend/     # API, printer communication, G-code processing
├── frontend/    # Web dashboard
├── data/        # Local database and uploaded files (ignored by Git)
├── platform/    # Planned Raspberry Pi deployment packaging
├── scripts/     # Development and printer communication tests
└── README.md
```

## Development roadmap

- [x] Initial Bambu Lab LAN connectivity
- [x] Live web dashboard and basic print controls
- [x] Sliced file library and G-code layer preview
- [x] AMS/external spool settings and pre-print checks
- [x] Automatic filament matching and physical spool detection
- [x] Automatic AMS loading and active tray verification for supported single-filament 3MF jobs
- [x] Multi-printer file distribution and batch print initiation
- [x] Staggered startup and optional sequential heating
- [x] Per-printer upload and print-start progress reporting
- [ ] AMS busy-state handling and further color matching refinements
- [ ] Broader Bambu Lab model and firmware validation
- [ ] Multi-brand printer adapter architecture and additional integrations
- [ ] Centralized print queue and automated scheduling
- [ ] Validated multi-filament job support and multi-plate file selection
- [ ] Production history, utilization reports, and maintenance tracking
- [ ] Raspberry Pi deployment, automatic startup, and network setup
- [ ] Authentication, secure credential storage, and printer certificate validation

## v0.1.2-alpha — Workspace and Operational Improvements

Proposed update (December 11, 2026; local integration and hardware validation pending).

- Rename files in the library without changing their stored filenames, and rename registered printers.
- Print setup: searchable and sortable scrollable printer table; model/nozzle compatibility filtering; select available printers; preserve selections during filtering.
- Individual and batch finished-print collection, with operator confirmation of cleared beds. Collection acknowledgment is session-local and resets on backend restart.
- Sidebar alignment, icons, spacing, and visual refinements.

## Phased development timeline

| Phase | Focus | Status |
| --- | --- | --- |
| 1 | Core Bambu LAN integration | Implemented |
| 2 | AMS automation and batch printing | Implemented for supported workflows |
| 3 | Workspace UI and operations | In development |
| 4 | Multi-brand adapter architecture and integrations | Planned / foundation under development |
| 5 | Persistent production queue, scheduling and reporting | Planned |
| 6 | Farm-it Continuous Production (FCP) and ESP32 extraction | Deferred / planned |
| 7 | Raspberry Pi standalone deployment | Planned |
| 8 | Reliability, security and stable release | Planned |

No fixed release dates. Safety and security are prerequisites throughout development, not deferred until Phase 8.

### Phase 6 — Continuous Production and ESP32 Extraction

Planned: detect completion, verify cooldown and safe positions, request extraction from the assigned ESP32, independently verify a clear plate and extractor home position, record collection, and restart only after all safety checks pass. Repeat until the configured production target is reached. Include authenticated device communication, independent hardware interlocks, emergency stop, timeout and fault handling, persistent cycle tracking, and optional printer-specific G-code post-processing. Stop on uncertainty or failure. Neither physical extraction nor automatic repeat printing is implemented by this patch.

## Phase 4A — Moonraker monitoring (experimental)

A second adapter supports read-only polling of reachable Klipper/Moonraker servers on a trusted LAN. Register the actual vendor and model manually, IPv4 address, Moonraker HTTP port (default 7125), and optional API key. Creality models exposing a compatible Moonraker API may be tested through this adapter; not all Creality printers expose it.

The adapter normalizes printer state, progress, temperatures and file name into the Farm-it dashboard. It does not support print upload/start, pause/resume/stop, calibration, AMS or filament control. Model and G-code compatibility are not automatically verified for this adapter. Bambu LAN remains unchanged. Physical printer validation is required. Do not expose Moonraker or Farm-it to the internet; HTTP traffic is not encrypted.

## Current limitations and security

Farm-it is an early-stage alpha project, not a production-ready farm controller. The verified automatic AMS workflow targets supported single-filament `.gcode.3mf` jobs with conventional four-slot AMS units. Raw `.gcode` does not support guaranteed automatic AMS mapping. The current file importer selects the first matching sliced plate from a 3MF archive. Multi-filament and dual-nozzle workflows, automatic queue scheduling, and broad firmware compatibility are not yet fully validated or available.

Use only on a trusted local network. The prototype does not implement application authentication, stores printer access codes in the local database, and disables printer TLS certificate verification. Do not expose the service to the public internet, share the data directory, or start prints without verifying the machine and build plate in person.

## Contributing

Feedback, compatibility test results, bug reports, and suggestions for additional printer integrations are welcome through [GitHub Issues](https://github.com/sunkissedmemento/Farm-it-Print-farm-manager-for-multi-brand-farms./issues). Never include actual printer access codes or other credentials in reports.

---

**Farm-it — Built for the future of multi-brand 3D printing.**

## v0.2.0-alpha — Native Creality monitoring
Experimental stock LAN WebSocket port 9999, operator-selected K1, K1 Max, K1C, K2, K2 Pro, K2 Plus, Hi and K3 models. Live telemetry and diagnostic export where firmware supports them. Physical validation pending; Creality print, motion, calibration and filament controls remain disabled. Existing Bambu and Moonraker foundations retained. Generic Klipper development deferred. Use a trusted isolated LAN.

## v0.2.1-alpha — Creality automatic identification
Detect supported printer models via IP using read-only HTTP /info and WebSocket telemetry. Display reported identity fields, keep manual fallback and existing hardware command restrictions. Unknown model codes are not guessed. Physical verification pending.


## v0.2.1.1-alpha - Creality model identification hotfix
Expanded model code lookup and hostname inference, including observed F009 / Ender-3 V4 hostname pairing (not a verified code mapping). Separate display and printer firmware, retain conflict detection and monitoring-only restrictions. Hardware validation pending.


## v0.2.1.2-alpha - IP-first registration
Detect Creality by IP before selecting brand, autofill model and hostname, preserve manual Bambu registration and credentials. Refresh cached identity script. Hardware validation pending.


## v0.2.2-alpha - Creality filament monitoring
Read-only CFS and external spool telemetry in the existing filament display. Material, color, vendor, selected slot and remaining percentage are displayed when reported. Unknown presence remains unknown; local annotations are stored in Farm-it only and never sent to printers. Existing Bambu AMS behavior retained. Hardware validation pending; Creality remote printing and filament actuation remain disabled.


## v0.2.3-alpha - Experimental Creality printing and Bambu discovery
IP-first Bambu discovery listens for local SSDP announcements; LAN code is still required. Experimental single-printer external-spool raw G-code upload/start and pause/resume/stop are opt-in per IP, with compatibility and state checks. Not hardware validated. CFS actuation, calibration, batch printing and full parity remain roadmap items. No generic Klipper changes.


## v0.2.4-alpha - Unified print dispatch (experimental)
Creality uses the existing single-printer Send Print dialog with opt-in supervision, verified model/nozzle/material, external spool only, and explicit color substitution consent. CFS candidate ranking is read-only. CFS mapping, batch dispatch, heating sequencing and calibration remain disabled pending hardware validation. Shared printer list tracks align AMS/CFS cells. Bambu routes and discovery retained.


## v0.2.4.1-alpha - Creality dispatch corrections (experimental)
Single sliced plate .gcode.3mf extraction, manual installed-nozzle confirmation if telemetry is missing, same-material ranking, supervised K2-family single-filament CFS mapping and printer file-list verification. Matching Creality printers appear in batch qualification with a single-print shortcut; unattended and batch Creality starts remain disabled. Shared AMS/CFS layout and labels. Hardware validation pending.


## v0.2.6.2-alpha - Local-source recovery and telemetry-first printing
Consolidates the missing v0.2.5 settings layer with v0.2.6 nozzle normalization. Native Creality telemetry takes priority; manual nozzle configuration is a fallback only. Persistent supervised single-printer enablement replaces START-TEST. Bambu code retained. Creality CFS mapping remains experimental; batch starts, calibration and independent CFS loading confirmation remain pending.

## v0.2.7-alpha — Experimental Creality batch dispatch
- Creality now participates in the shared qualification, upload-only and batch start workflow.
- Missing nozzle telemetry defaults to 0.4 mm; live readings and explicit overrides take precedence. Conflicting telemetry blocks printing. Verify physical nozzles before dispatch.
- Printing and same-material color substitution default on for Creality devices without saved preferences; explicit saved choices remain effective.
- Batch uses existing stagger and heating wait logic. Upload sessions are in memory, expire after one hour and are consumed before start. Restart requires reupload.
- Single-filament K2-family CFS mapping remains experimental; no automatic retry, independent load confirmation, or multi-color support. Bed preparation follows the native self-test/file behavior. Hardware validation pending.


## v0.2.8-alpha - Calibration eligibility and UI

- Calibration uses its own readiness and capability checks, independent of print eligibility.
- Group selection adds search, sorting, status reasons and persistent selections while filtering.
- Bambu calibration retains its existing command and staggered dispatch.
- Native Creality standalone calibration remains disabled until its LAN command and firmware behavior are verified.


## v0.2.9-alpha — Creality capability-checked calibration

- Shared individual/group calibration for native Creality LAN printers that expose G28 and BED_MESH_CALIBRATE and/or SHAPER_CALIBRATE in their read-only command help. Probes HTTP ports 80, 7125 and 4408; no root access or generic Moonraker control adapter required. Uses the existing native WebSocket gcodeCmd channel to dispatch a single fixed script.
- Unsupported operations are disabled; motor noise cancellation remains Bambu-only. Mixed groups use the common supported options.
- Creality calibration dispatch is experimental: exposed commands do not prove physical behavior or acceptance of multi-line scripts. No SAVE_CONFIG or automatic retries. Confirm completion locally and clear the persistent Farm-it hold before printing. No claim of saved calibration results.
- Live hardware and full integration testing are pending. Stock firmware that hides command help remains unavailable.

## v0.2.9.1-alpha — Native calibration fallback

- Recognized Creality printers can attempt supervised individual native bed leveling (`autoLevel: 1`) when command discovery is unavailable. This command is reverse-engineered from K2 Plus firmware, not verified for every model. No automatic retries. Group fallback remains blocked; confirmed command-list capabilities retain group support. Verify completion physically and clear the existing calibration hold.
- Corrected calibration tooltip and printer detail identity/nozzle fallback labels.

## v0.2.9.2-alpha - Calibration lifecycle

Calibration no longer requires print collection. Group calibration includes capability-checked Creality native leveling. Pending calibration blocks dispatch; fresh verified completion releases the hold. Known Bambu maintenance files do not require collection. Creality automatic release requires explicit success telemetry; firmware without it needs local recovery confirmation. Existing pending holds without lifecycle evidence require recovery. Hardware testing pending.

## v0.2.9.3-alpha — Calibration eligibility hotfix
- Accepts v0.2.9.1 or v0.2.9.2 source files; restores collection-independent calibration.
- Backend publishes individual and group eligibility; tested K2 native leveling may join groups. Other unverified native fallback models remain individual-only.
- Calibration dialog reports UI and server versions; root HTML is not cached.
- Printing, paused, offline, failed or unverified calibration states remain blocked. A clear bed is required. Completion still requires verified telemetry or manual recovery.

## v0.2.10-alpha - Filament operations and group collection
- Shared individual/group AMS and experimental K2-family CFS load/unload using reported hardware slot identifiers.
- Creality feed/retract requires supervised physical verification; persistent maintenance hold prevents print dispatch until resolved. No automatic retries. External spool and other models remain unsupported for remote filament motion until validated.
- Selective collection of finished and failed prints, with clear-bed confirmation; recognized calibration jobs excluded.
- Retains v0.2.9.3 calibration logic.


## v0.3.0-alpha — Auto Harvest preview
Automatic plate metadata/nominal lookup, forward sweep preview, experimental A1 generation with measured setup, download and Files upload. Other models preview only. Supervised cooling/clearance confirmation; no automatic clearance sensor. Original file retained.
