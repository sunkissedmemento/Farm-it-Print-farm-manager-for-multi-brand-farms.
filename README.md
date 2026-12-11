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

## Current limitations and security

Farm-it is an early-stage alpha project, not a production-ready farm controller. The verified automatic AMS workflow targets supported single-filament `.gcode.3mf` jobs with conventional four-slot AMS units. Raw `.gcode` does not support guaranteed automatic AMS mapping. The current file importer selects the first matching sliced plate from a 3MF archive. Multi-filament and dual-nozzle workflows, automatic queue scheduling, and broad firmware compatibility are not yet fully validated or available.

Use only on a trusted local network. The prototype does not implement application authentication, stores printer access codes in the local database, and disables printer TLS certificate verification. Do not expose the service to the public internet, share the data directory, or start prints without verifying the machine and build plate in person.

## Contributing

Feedback, compatibility test results, bug reports, and suggestions for additional printer integrations are welcome through [GitHub Issues](https://github.com/sunkissedmemento/Farm-it-Print-farm-manager-for-multi-brand-farms./issues). Never include actual printer access codes or other credentials in reports.

---

**Farm-it — Built for the future of multi-brand 3D printing.**
