# Farm-it

### Local Bambu Lab print farm manager with experimental multi-brand adapters

![Version](https://img.shields.io/badge/version-0.2.17.1--alpha-blue)
![Status](https://img.shields.io/badge/status-alpha-orange)
![Python](https://img.shields.io/badge/Python-3.12-blue)
![FastAPI](https://img.shields.io/badge/backend-FastAPI-009688)
![Deployment](https://img.shields.io/badge/deployment-local%20network-blue)

**Farm-it** is a local-first 3D print farm management platform designed to bring printers from different manufacturers into a single web dashboard. The goal is to simplify machine monitoring, print job distribution, filament management, and production workflows without switching between brand-specific applications.

> **Development status:** **v0.2.17.1-alpha**. Farm-it now includes native Bambu Lab, Creality, Snapmaker U1 and Anycubic integrations, plus experimental read-only Moonraker monitoring. Automatic AMS loading and active tray verification have been confirmed in operator hardware testing. Other integrations remain capability-dependent and require model-specific validation. Auto Harvest v0.2.16.3-alpha is a separate experimental preview, not the current backend version.

## Latest release — v0.2.17.1-alpha

Batch TLS certificate enrollment. Review all presented fingerprints, then enter YES ALL once. Existing changed pins require separate approval.

## Previous release — v0.2.17.0-alpha

Localhost-first access, single-admin authentication, encrypted printer credentials, explicit TLS certificate enrollment, MIT licensing and automated test workflow. See [SECURITY.md](SECURITY.md) before connecting printers or enabling LAN access.

## Previous release — v0.2.16.3-alpha

Optional filament weight is edited at the physical slot. Group printing displays safe available and sliced required grams; tracked spools are automatically checked before print start.

## Previous release — v0.2.16.0-alpha

Optional manual per-spool filament weight checks before printing or supported loading. See release notes below for compatibility and limitations.

## Previous release — v0.2.15.5-alpha

- Experimental Camera Wall and go2rtc streaming integration.
- Kobra X calibration preferences and passive report capture.
- Updated Anycubic and Camera Wall frontend assets and reported installer reference-detection hotfix.
- Current backend version verified in repository source; installer and physical operation validation remain pending.

See the release history below for earlier changes.

## Initial AMS automation milestone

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

## Current features

- **Live printer dashboard:** Connection status, print progress, temperatures, layer information, and estimated time remaining when reported by the printer.
- **Print controls:** Start compatible jobs, pause, resume, and stop printing over the local network.
- **Multi-printer distribution:** Send files to compatible printers, start prints in batches, configure startup delays, and optionally wait for the previous printer to finish heating.
- **File library:** Upload and manage sliced `.gcode.3mf` and `.gcode` files, read available metadata, and preview G-code layers.
- **Filament management:** View AMS and external spool information; update supported material and color settings and record filament brands.
- **Automatic AMS loading:** For supported single-filament 3MF jobs, select a compatible spool by material and color, load the selected tray if necessary, and verify the active tray before requesting print start.
- **Pre-print checks:** Check printer model, nozzle diameter when available, and filament compatibility; require the operator to confirm the build plate is clear.
- **Job safeguards:** Reduce concurrent requests with per-printer locking, avoid filament changes during upload-only operations, and report unconfirmed AMS loads as failures.
- **Local storage:** Store registered printers, filament brand information, and file metadata in SQLite, with uploaded files stored locally.

- **Workspace organization:** Printer and file renaming, tags, folders, search and sorting.
- **Calibration and collection:** Individual and group operations, independent calibration eligibility, and supervised clear-bed confirmation.
- **Multi-brand filament operations:** AMS, experimental K2-family CFS and Anycubic ACE controls; U1 toolhead and printer-reported RFID information where available.
- **Environment controls:** Lighting and fan controls on supported devices.
- **3D preview:** Interactive extrusion visualization with rotation, pan and zoom.
- **Camera Wall:** Experimental brand-grouped camera monitoring, filters, selection and collection/calibration actions using go2rtc streaming.

## Printer compatibility

| Brand / platform | Status |
| --- | --- |
| Bambu Lab | Initial LAN integration implemented; automatic AMS loading and verification confirmed in operator hardware tests. Broader model and firmware compatibility still require testing. |
| Creality | Native LAN monitoring and experimental dispatch/calibration; K2-family CFS operations. K1, K1 Max, K1C, K2, K2 Pro, K2 Plus, Hi and K3 are integration targets; Ender-3 V4 identification is provisional. |
| Anycubic | Experimental native LAN discovery, dispatch, ACE and collection controls; Kobra X calibration preferences and passive reports. |
| Snapmaker U1 | Experimental native monitoring, dispatch and printer-reported RFID/toolhead information. |
| Prusa | Proposed future integration |
| Klipper / Moonraker | Experimental read-only monitoring. |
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
| Additional printer interfaces | Native Creality WebSocket/HTTP, U1 Moonraker and native start, Anycubic native LAN |
| Camera streaming | go2rtc (experimental) |
| Current development environment | Windows PC / laptop |
| Target standalone deployment | Raspberry Pi 5 (planned) |

## Getting started (Windows)

Requirements: Python 3.12 (add it to PATH), Git, PowerShell, and a compatible printer reachable on your local network with LAN access enabled.

Clone the repository:

```powershell
git clone https://github.com/sunkissedmemento/Farm-it.git Farm-it
cd Farm-it
```

Start the development server:

```powershell
.\scripts\dev.ps1
```

The script creates a virtual environment, installs the backend dependencies, and launches the application. On first run, the console prints a generated admin password once (or set FARMIT_ADMIN_PASSWORD beforehand). Enroll printer certificates using the instructions in [SECURITY.md](SECURITY.md). Open **http://localhost:8080** in your browser. If PowerShell blocks the script, review your execution policy; for a trusted local script, the existing project suggests `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`.

To add a printer, select **Add printer**, then select the appropriate adapter and enter its local IP address and any required credentials or configuration. Bambu registration requires serial number and LAN access code; Creality supports IP-first identification; U1 uses its Moonraker settings; Anycubic registration requires the actual installed nozzle diameter. Once connected, upload a compatible sliced file, select one or more compatible printers, review the pre-print checks, and confirm the beds are clear before starting. For automatic AMS printing, use a sliced `.gcode.3mf` file and ensure the spool material and color settings are correct. Auto mode prioritizes compatible material and color; a single-printer job also allows a manual slot override.

To test Bambu printer communication independently, run from the repository root after setup (replace the example values):

```powershell
.\.venv\Scripts\python.exe scripts\spike.py 192.168.1.100 YOUR_SERIAL
```

## Configuration

| Environment variable | Default |
| --- | --- |
| `FARMIT_HOST` | `127.0.0.1` |
| `FARMIT_PORT` | `8080` |
| `FARMIT_DATA` | `data/` |
| `FARMIT_FRONTEND` | `frontend/` |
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
- [x] Multi-brand adapter architecture and initial Creality, Snapmaker U1 and Anycubic integrations
- [x] Individual/group calibration, filament operations and collection workflows (capability-dependent)
- [x] Environment controls and interactive 3D preview
- [x] Printer-reported RFID and experimental ACE integration
- [x] Experimental Camera Wall and Kobra X calibration preferences
- [ ] Cross-brand hardware validation and feature parity
- [ ] Kobra X connection, print-start, calibration and collection reliability
- [ ] U1 native operation and RFID validation
- [ ] Camera streaming reliability
- [ ] Auto Harvest hardware validation
- [ ] Centralized print queue and automated scheduling
- [ ] Validated multi-filament job support and multi-plate file selection
- [ ] Production history, utilization reports, and maintenance tracking
- [ ] Raspberry Pi deployment, automatic startup, and network setup
- [ ] Authentication, secure credential storage, and printer certificate validation

## v0.1.2-alpha — Workspace and Operational Improvements

Historical update (December 11, 2026; workspace changes subsequently present in repository source).

- Rename files in the library without changing their stored filenames, and rename registered printers.
- Print setup: searchable and sortable scrollable printer table; model/nozzle compatibility filtering; select available printers; preserve selections during filtering.
- Individual and batch finished-print collection, with operator confirmation of cleared beds. Collection acknowledgment is session-local and resets on backend restart.
- Sidebar alignment, icons, spacing, and visual refinements.

## Phased development timeline

| Phase | Focus | Status |
| --- | --- | --- |
| 1 | Core Bambu LAN integration | Implemented |
| 2 | AMS automation and batch printing | Implemented for supported workflows |
| 3 | Workspace UI and operations | Implemented; refinements ongoing |
| 4 | Multi-brand adapter architecture and integrations | Experimental integrations implemented; validation ongoing |
| 5 | Persistent production queue, scheduling and reporting | Planned |
| 6 | Farm-it Continuous Production (FCP) and ESP32 extraction | Deferred / planned |
| 7 | Raspberry Pi standalone deployment | Planned |
| 8 | Reliability, security and stable release | Planned |

No fixed release dates. Safety and security are prerequisites throughout development, not deferred until Phase 8.

### Phase 6 — Continuous Production and ESP32 Extraction

Planned: detect completion, verify cooldown and safe positions, request extraction from the assigned ESP32, independently verify a clear plate and extractor home position, record collection, and restart only after all safety checks pass. Repeat until the configured production target is reached. Include authenticated device communication, independent hardware interlocks, emergency stop, timeout and fault handling, persistent cycle tracking, and optional printer-specific G-code post-processing. Stop on uncertainty or failure. Neither physical extraction nor automatic repeat printing is implemented by this patch.

## Phase 4A — Moonraker monitoring (experimental)

A second adapter supports read-only polling of reachable Klipper/Moonraker servers on a trusted LAN. Register the actual vendor and model manually, IPv4 address, Moonraker HTTP port (default 7125), and optional API key. Creality models exposing a compatible Moonraker API may be tested through this adapter; not all Creality printers expose it.

The adapter normalizes printer state, progress, temperatures and file name into the Farm-it dashboard. It does not support print upload/start, pause/resume/stop, calibration, AMS or filament control. Model and G-code compatibility are not automatically verified for this adapter. Bambu LAN uses enrolled certificates for TLS transport. Physical printer validation is required. Do not expose Moonraker or Farm-it to the internet; HTTP traffic is not encrypted.

## Current limitations and security

Farm-it is an early-stage alpha project, not a production-ready farm controller. The verified automatic AMS workflow targets supported single-filament `.gcode.3mf` jobs with conventional four-slot AMS units. Raw `.gcode` does not support guaranteed automatic AMS mapping. The current file importer selects the first matching sliced plate from a 3MF archive. Multi-filament and dual-nozzle workflows, automatic queue scheduling, and broad firmware compatibility are not yet fully validated or available.

Camera streaming, native U1 and Anycubic operation, and Creality model-specific controls remain experimental. Use only on a trusted local network. Application authentication is enabled by default, access codes are encrypted at rest, and supported printer TLS endpoints require explicit certificate enrollment. Legacy plaintext LAN protocols remain unencrypted; Bambu RTSPS cameras are disabled until they can be pinned safely. See [SECURITY.md](SECURITY.md). Do not expose the service to the public internet, share the data directory, or start prints without verifying the machine and build plate in person.

## Contributing

Feedback, compatibility test results, bug reports, and suggestions for additional printer integrations are welcome through [GitHub Issues](https://github.com/sunkissedmemento/Farm-it/issues). Never include actual printer access codes or other credentials in reports.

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


## v0.2.11 series — Environment controls and workspace improvements

Repository checkpoint: **v0.2.11.5-alpha**. Earlier individual patch boundaries are not available in the reviewed commit history.

- Added shared printer lighting and fan controls, subject to reported capabilities.
- Improved printer list layout, brand identification and shared workspace presentation.
- Added interactive 3D G-code extrusion preview with rotation, pan and zoom.
- Added initial Snapmaker U1 IP registration and experimental toolhead monitoring, including material, color, nozzle, temperature and filament presence where reported.
- Existing calibration, filament operations and collection workflows retained.

## v0.2.12–v0.2.13 series — U1 and Anycubic integration development

Intermediate patches were consolidated into later repository commits. Development reports describe the following work; exact individual hotfix attribution and successful hardware operation are not independently verified.

- Developed U1 native file upload and print initiation, pause/resume/stop and printer-reported RFID information.
- Developed native Anycubic discovery, monitoring, print dispatch and ACE integration.
- Investigated file upload without print initiation, Kobra X failed-fetch errors and repeated collection loops.
- Continued printer status synchronization and capability-based operation checks.

## v0.2.14-alpha — Native Anycubic and U1 operations

- Added native Anycubic G-code storage and dispatch, discovery and explicit operation endpoints.
- Added ACE filament management, temperature controls and maintenance holds.
- Added native pause, resume and stop operations.
- Added per-completion collection keys to preserve acknowledgments across transient printer reports.
- Added experimental U1 native upload/start and upload-response parsing without automatic G-code command remapping.
- Added U1 native controls and printer-reported RFID/toolhead information.
- Successful upload alone does not confirm print initiation. Physical hardware validation remains required.

## v0.2.15 series — Camera Wall and Kobra X calibration

Repository checkpoint: **v0.2.15.5-alpha**.

- Added experimental centralized Camera Wall, brand grouping, status filters and camera selection.
- Integrated collection and calibration actions into Camera Wall.
- Added go2rtc executable for camera streaming.
- Added Kobra X vibration compensation and flow calibration preferences, local SQLite preference storage and passive calibration event tracing.
- Updated Anycubic adapter, dispatch and frontend assets.

## v0.2.15.5-alpha — Installer and integration hotfix

- Backend version and printer snapshots report 0.2.15.5-alpha; frontend Anycubic and Camera Wall assets use revision 02155.
- Development reports identify dynamic Anycubic script and Camera Wall reference-detection installer corrections; installer execution has not been independently verified.
- Retains previous calibration preferences and camera functionality.
- Kobra X communication, physical calibration, print initiation, collection and camera streaming require continued validation.

## v0.3.0-alpha — Auto Harvest preview (separate experimental track)
Automatic plate metadata/nominal lookup, forward sweep preview, experimental A1 generation with measured setup, download and Files upload. Other models preview only. Supervised cooling/clearance confirmation; no automatic clearance sensor. Original file retained.

## Release documentation policy

Every subsequent patch must include an updated application version, README release notes, feature and fix descriptions, compatibility changes, known limitations, hardware validation status and applicable installation or upgrade instructions. Preserve historical entries and distinguish code presence from verified physical behavior. Do not represent an experimental preview as a stable release.

**Current backend version:** v0.2.16.3-alpha  
**Status:** Active development / experimental alpha

## v0.2.15.6-alpha — Local Network Access

- Optional mDNS advertisement of `farmit.local` using Zeroconf.
- Dashboard LAN URL, copy control and direct IP fallback.
- Existing localhost access and printer adapters unchanged.
- Install the updated backend requirements and restart Farm-it.
- Use `http://farmit.local:8080` (or the configured port) on mDNS-capable clients on the same LAN. If resolution fails, use the dashboard IP URL.
- Allow TCP 8080 (or configured port) and UDP 5353 on trusted private networks only. No application authentication is added.
- Hostname advertisement is best effort; client resolution, firewall and physical LAN testing remain unverified. Restart after host IP changes.

## v0.2.15.7-alpha — Mixed-brand group calibration eligibility

- Removes the K2-only restriction on recognized Creality native bed-leveling candidates, including eligible Ender-3 V4 printers. Experimental native commands still require supervision and firmware validation.
- Group selection enables the union of available calibration routines; the server intersects the selected options with each printer's capability mask. Unsupported routines are reported per printer rather than blocking other eligible printers.
- Existing collection-independent calibration, staggered dispatch, and verified completion holds are retained. No release on idle alone.
- Snapmaker U1 standalone calibration remains disabled pending verification of the complete native startup and completion sequence. Multi-toolhead offset routines requiring physical intervention are excluded.
- Anycubic standalone calibration remains unavailable; pre-print preferences are unchanged.
- LAN access, Camera Wall and printer dispatch remain unchanged.
- Hardware validation pending.

## v0.2.15.8-alpha — U1 calibration diagnostics (read-only)

- Adds a read-only endpoint for installed U1 firmware calibration commands, machine state, mesh progress and resonance status when exposed.
- Retains v0.2.15.7 group calibration and existing LAN access. No motion commands, firmware modifications or automatic confirmation bypasses are added.
- Standalone U1 calibration remains disabled pending native startup sequence and completion verification. Multi-toolhead offset routines requiring manual cleaning or plate removal remain excluded.
- Physical hardware validation pending.

## v0.2.15.9-alpha — Experimental U1 automatic bed leveling

- Adds capability-checked U1 individual and mixed-group heated bed leveling using G28 and AUTO_BED_MESH_CALIBRATE, followed by bed heater shutdown on normal command completion.
- Requires native U1 identity, exposed commands, mesh progress telemetry and idle state.
- Requires fresh probing activity and completed mesh telemetry plus successful command response before releasing the persistent hold. Uncertain outcomes require local inspection and recovery; no retries.
- No multi-toolhead offset, vibration, flow or manual calibration routines are dispatched by this U1 patch.
- Retains LAN access and previous group calibration changes. Experimental; supervised hardware validation required.

## v0.2.15.9.1-alpha — U1 calibration capability hotfix

- Corrects the false requirement for standard G28 to appear in Klipper extended G-code help.
- Requires the native U1 identity, AUTO_BED_MESH_CALIBRATE macro and mesh progress telemetry.
- Displays the specific missing capability when calibration is unavailable.
- Retains actual G28 homing, clear-bed confirmation, idle checks, persistent calibration holds and fresh completion verification.
- No toolhead offset calibration or physical confirmation bypass. No new dependencies.
- Experimental: supervised hardware test required; macro execution and homing are not proven by command discovery.

## v0.2.15.10-alpha — Supervised U1 four-toolhead maintenance

- Adds /u1-offset/{printer_id}, a supervised native T0–T3 calibration workflow with persistent maintenance reservation and fresh idle/heater checks before operator-confirmed release.
- Retains automatic bed leveling and existing mixed-brand group calibration; does not dispatch offset macros or bypass native preparation.
- No firmware changes or extra dependencies. Hardware and full application integration remain untested.

## v0.2.16.0-alpha — Optional manual filament weight verification

- Before individual or batch print/start, optionally enter each resolved spool's gross scale weight, brand/variant and empty-spool tare. Type is supplied by the existing verified file/printer mapping.
- Safe printable grams = gross − empty spool − 15 g, per spool. Insufficient or unknown sliced gram estimates block checked jobs before start. No pooling or automatic substitution of weighed sources. Unchecked jobs use the existing workflow.
- Supports existing dispatch routes for Bambu Lab, Creality, Anycubic and Snapmaker U1 where a reliable mapping and explicit gram estimate exist. No new printer capabilities.
- Loading (existing supported Bambu AMS / Creality CFS) can optionally check positive safe filament remaining; no print estimate is available for loading. Re-enter measurements when printing.
- Presets are approximate and editable. Measure actual tare for unlisted or uncertain variants. No registration, inventory, RFID, sensors, or persistent weight records.
- Slicer estimates are not actual consumption; reweigh before each operation. No automatic deduction after print in this release.
- Requires v0.2.15.10-alpha. Stop the server, extract the patch ZIP, run `python apply_update.py <Farm-it root>`, restart and refresh. No dependencies or firmware upgrades. Installer, syntax and offline unit tests only; physical printer integration not yet tested.

## v0.2.16.3-alpha — Cumulative manual filament weight update

Supported direct upgrade: v0.2.15.10-alpha, v0.2.16.0-alpha, v0.2.16.1-alpha, or v0.2.16.2-alpha. This installation started at v0.2.16.0-alpha.

- Enter gross weight first in the existing Bambu filament-slot and Creality filament-information editors. U1 and supported single-box ACE cards expose local weight-only editing.
- Bambu Lab tare defaults: spool only 207 g; with carton 250 g. Other reference presets are editable. Safe printable weight = gross minus empty-spool tare minus a 15 g reserve per tracked spool.
- Current weight is saved per physical slot in the existing farm database; no spool registration, unique spool ID or inventory history.
- Group printing displays the **Filament Weight** column between Tags and Availability, safe available grams, required grams, and checked/unchecked/insufficient/unverified status per resolved source. Multi-tool jobs are checked independently; no pooling.
- Tracked slots are automatically checked for individual and group printing and supported loading; disabling tracking is optional. Insufficient or unknown required mass blocks checked prints; unchecked slots retain original eligibility.
- Dispatch revalidates and debits estimated consumption immediately before issuing a print-start command, not at upload time. Failed or uncertain starts are not automatically refunded; reweigh after such attempts, spool swaps, or printing outside Farm-it.
- Installation: stop the server, extract the full cumulative package, run apply_update.py in the existing project root (default current directory), restart and hard refresh. No new dependency or firmware changes. Source-anchor, offline and syntax tests only; physical printers and complete browser runtime not tested.


## License

Farm-it is distributed under the [MIT License](LICENSE).
