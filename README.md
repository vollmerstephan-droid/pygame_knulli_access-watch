# Network Access Watch

Local access overview for the **Anbernic RG40XXV** (Knulli) — a Pygame app
that runs on the device itself and shows **when and how** someone accesses
the system via **SSH**, **SMB**, or **file changes in `/userdata`**.

The project consists of three small components, all running on the handheld:

| Component | File | Role |
|---|---|---|
| Watcher | `access_watch.py` | Monitors SSH/SMB connections + file changes, writes the status file |
| View | `access_view.py` | Pygame UI, reads the status file and renders it |
| Launcher | `access-view.pygame` | Thin wrapper (`runpy`), called by the Knulli menu |

## Features

- Shows the current status: `IDLE`, `SSH ACTIVE`, `SMB ACTIVE`, `SSH + SMB ACTIVE`.
- Counters for active SSH connections and SMB sessions.
- Scrollable list of recent accesses / changes (up to 100 events).
- **View-only lifecycle:** the watcher only runs while the view is open.
  No persistent background process → minimal CPU usage.
- **No sleep mode while the tool runs:** the extended stage (`SUSPEND`) is
  suppressed while the view is running. The idle stage (`DIM`) is still
  allowed — the tool keeps running (re-nice to 0 instead of -4, see below).
- Indigo-blue design (matches the case), 640×480, 30 FPS.

## How it works (short)

1. The Knulli menu starts `access-view.pygame`.
2. `access-view.pygame` starts `access_view.py` (via `runpy`).
3. The view starts `access_watch.py` as a **child process** and passes its
   own PID via the environment variable `ACCESS_WATCH_PARENT_PID`.
4. The watcher checks every tick (5 s) whether the view (parent) is still
   alive. If the view is gone, the watcher exits automatically.
5. The view reads `/tmp/hermes_access.log` (every 0.5 s) and renders the
   state.
6. When the view is closed (key / controller button), the watcher is
   explicitly stopped.

> **Note:** On first open, the event list is empty because the watcher sets
> its baseline on start. From the moment the view is open, new accesses /
> changes are captured.

## No sleep mode while the tool runs

While the access view is running, the Knulli must **not** go into sleep
mode:

- The **extended stage** (`SUSPEND`) is **not allowed** while the tool runs.
- The **idle stage** (`DIM`) is **allowed**: the display may be dimmed or
  switched off to save power.
- The tool must **keep running** during DIM (monitor active); only the
  display power consumption should go down.

### Target behavior

| State | Display | Tool / Watcher | Sleep |
|---|---|---|---|
| Tool running, active (input) | bright | running | no |
| > 300 s without input (idle) | dimmed | **keeps running** | no |
| > 900 s without input (extended) | dimmed | **keeps running** | **no (suppressed)** |
| Tool closed | normal | stopped | as usual (settings restored) |

### How it works on the Knulli

Idle management is handled by the daemon `/usr/bin/idlewatcher`
(init: `/etc/init.d/S96idlewatcher-daemon`, config:
`/etc/idlewatcher/idlewatcher.conf` → `idle=300`, `extended=900`,
`deadzone=25`). Idle is detected via `/dev/input` (input events).

The **idle hook** (`/etc/idlewatcher/idle.d/01idle-hooks`) reads
`system.batterysaver.mode` (e.g. `dim`) and executes:

- `dim` → `knulli-brightness dim` + optional mute + optional **aggressive**:
  pauses all processes with `nice == -4` (`kill -STOP`) and pauses the
  launcher.
- `dispoff` → `knulli-brightness dispoff` (+ optional mute, aggressive)
- `suspend` → `knulli-suspend`
- `shutdown` → `knulli-shutdown -s`

The **extended hook** (`/etc/idlewatcher/extended.d/01extended-hooks`)
reads `system.batterysaver.extendedmode` (e.g. `suspend`):

- `suspend` → `knulli-suspend`
- `shutdown` → `knulli-shutdown -s`
- `none` → nothing

Both hooks first check whether a `*.pause` file exists in
`/var/run/battery-saver/` → if so, the action is skipped completely.
This file suppresses **both** stages.

Settings live in `/userdata/system/knulli.conf` (key=value) and can be
read/written via `knulli-settings-get` / `knulli-settings-set`. The hooks
read the settings **live on every trigger** — a change takes effect on the
next idle/extended trigger.

**Important:** the launcher starts the tool with `nice -n -4 pygame <rom>`
→ the view and watcher processes have `nice == -4` and are therefore the
target of the aggressive pause during DIM.

### Solution (two parts)

1. **Suppress suspend (extended stage):** the view sets
   `system.batterysaver.extendedmode` to `none` while running and restores
   the original value on exit (context manager `suspend_guard()` in
   `access_view.py`). The extended hook does nothing with `none` → no
   `knulli-suspend`. The idle stage (`dim`) is unaffected, since it reads a
   different key (`system.batterysaver.mode`).
2. **Tool keeps running during DIM (no aggressive pause):** the aggressive
   pause pauses exactly the processes with `nice == -4`. The view sets its
   own nice value to `0` on start — **before** starting the watcher, so the
   child process inherits the new value (`setpriority(PRIO_PROCESS, getpid(), 0)`
   via `ctypes`). The watcher and view are therefore not paused.

**Alternatives (rejected):**

- `*.pause` file in `/var/run/battery-saver/`: would suppress DIM as well
  (display stays bright) → contradicts "DIM is allowed".
- Setting `system.batterysaver.aggressive=0`: system-wide, affects all
  games → too invasive.

### Edge cases & failure modes

| Case | Behavior |
|---|---|
| Normal exit (key / QUIT) | restore to original value |
| SIGTERM / SIGINT | handler → clean exit → restore |
| SIGKILL / crash | watcher fallback restores the setting (~5 s, next tick) |
| Reboot while running | `extendedmode=none` remains in `knulli.conf` → reset manually |
| `knulli-settings-get/set` not available (different firmware) | warning; tool continues without the guard (as before) |
| Original value was already `none` | restore is a no-op |
| `--shot` mode | no guard, no re-nice (short test run) |
| User changes the setting while running | the value from start time is restored on exit |

### Acceptance criteria (tested on the Knulli)

1. Start the tool from the launcher; > 300 s without input → display
   dimmed, **tool process runs** (`ps -eo pid,ni,stat` → no `T` state),
   status file is kept updating.
2. > 900 s without input → the device does **not** go to sleep (tool
   process alive, display stays dimmed).
3. Close the tool normally → `knulli-settings-get
   system.batterysaver.extendedmode` returns the original value (`suspend`).
4. Kill the tool with `kill -9` → the setting is restored to `suspend`
   within ~5 s (watcher fallback).
5. `--shot` mode: settings are not changed.

## File structure

```
access-watch/
├── access_watch.py           # Watcher (SSH/SMB/file monitor), writes /tmp/hermes_access.log
├── access_view.py            # Pygame view (reads status file, starts watcher)
├── access-view.pygame        # Launcher (runpy) – executed by the Knulli menu
├── images/
│   └── access-view.png       # Menu thumbnail (640×480)
├── docs/
│   ├── architecture.md       # Architecture and data flow in detail
│   ├── installation.md       # Installation & deployment on the Knulli
│   └── reference.md          # File reference, configuration, status format
├── README.md
└── .gitignore
```

## Quick start (installation)

See [`docs/installation.md`](docs/installation.md) for the step-by-step
guide.

## Further documentation

- [Architecture](docs/architecture.md) — components, data flow, lifecycle.
- [Installation](docs/installation.md) — deployment on the Knulli.
- [Reference](docs/reference.md) — configuration, status format, colors, troubleshooting.
