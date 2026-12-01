# Reference

References to files, constants, the status file format and the colors.

## Files

### `access_watch.py`

The watcher. Monitors SSH and SMB connections as well as file changes in
`/userdata` and continuously writes the status file.

- **Start:** `python3 /userdata/tools/access_watch.py`
- **Environment variable:** `ACCESS_WATCH_PARENT_PID` — PID of the view. If
  it is set and the parent process dies, the watcher exits. If it is not
  set (manual start), the watcher runs forever.
- **Main function:** `main()` — infinite loop with a tick.
- **Helper functions:**
  - `_parent_alive(pid)` — checks via `os.kill(pid, 0)` whether the parent
    is alive.
  - `run(cmd, timeout=10)` — runs a command, returns the stripped stdout,
    `""` on failure.
  - `get_ssh_connections()` — active SSH connections (port 22) via `ss`.
  - `get_smb_clients()` — active SMB clients via `smbstatus` (service
    section).
  - `scan_files()` — `{path: mtime}` for all files under `/userdata` via
    `find`.
- **Class `Watcher`:**
  - `update_ssh()` / `update_smb()` / `update_files()` — update the
    respective sets and capture differences as events.
  - `status()` — returns `(status, ssh_count, smb_count)`.
  - `write_status()` — writes the status file atomically.
  - `primed` — flag; only after the first scan are changes captured as
    events (otherwise the whole content would be listed as "new" on start).

### `access_view.py`

The Pygame view. Reads the status file and renders it. Starts and stops the
watcher.

- **Start:** invoked via `access-view.pygame` (runpy).
- **CLI arguments:**
  - `--shot <path>` — renders a single frame, saves the screenshot and
    exits. Useful for testing / thumbnails.
- **Main function:** `main()`.
- **Helper functions:**
  - `parse_status_file(path)` — reads the status file, returns
    `(status, ssh_count, smb_count, events)`.
  - `render_truncated(font, text, color, max_width, ellipsis="...")` —
    renders text and truncates with an ellipsis when `max_width` is
    exceeded (prevents overflow with long paths).
  - `start_watcher()` — starts the watcher as a child process, sets
    `ACCESS_WATCH_PARENT_PID` to the own PID, returns the `Popen` process
    (or `None` on failure).

### `access-view.pygame`

Thin launcher. Only contains the `runpy` call to `access_view.py`. Executed
by the Knulli menu (the Knulli runs `.pygame` files as Python scripts via
`pygame <rom>`).

### `images/access-view.png`

Menu thumbnail (640×480). A screenshot of the view in SSH status.

## Configuration (constants)

### In `access_watch.py`

| Constant | Value | Meaning |
|---|---|---|
| `STATUS_FILE` | `/tmp/hermes_access.log` | path of the status file |
| `USERDATA_DIR` | `/userdata` | directory that is scanned |
| `SSH_PORT` | `22` | SSH port |
| `TICK_SECONDS` | `5` | base tick for SSH/SMB + status writing |
| `FILE_SCAN_EVERY` | `6` | file scan every 6 ticks (~30 s) |
| `EVENT_LIMIT` | `100` | ring buffer size for events |

### In `access_view.py`

| Constant | Value | Meaning |
|---|---|---|
| `W, H` | `640, 480` | resolution |
| `FPS` | `30` | frame rate |
| `STATUS_FILE` | `/tmp/hermes_access.log` | path of the status file |
| `WATCHER_PATH` | `/userdata/tools/access_watch.py` | path of the watcher |
| `DETAIL_X` | `190` | x position of the event details |
| `MAX_DETAIL_W` | `(W-40) - DETAIL_X - 10` | max width of the details (no overflow) |

## Status file format

```
STATUS=BOTH
SSH_COUNT=1
SMB_COUNT=0
LAST_UPDATE=2026-12-01T12:28:42
---
2026-12-01T12:28:42 | ssh | new 192.168.178.61
2026-12-01T12:29:12 | file | modified /userdata/roms/pygame/foo.pygame
```

- **Header blocks** (lines with `=`):
  - `STATUS` — `IDLE`, `SSH`, `SMB`, `BOTH`.
  - `SSH_COUNT` — number of active SSH connections.
  - `SMB_COUNT` — number of active SMB sessions.
  - `LAST_UPDATE` — ISO-8601 timestamp of the last update.
- **Separator line:** `---`
- **Event lines:** `<timestamp> | <type> | <detail>`
  - `type` ∈ `{ssh, smb, file}`
  - `detail` ∈ `{new <ip>, closed <ip>, new <path>, modified <path>}`

## Colors (Indigo-Blue-Theme)

| Name | Value | Usage |
|---|---|---|
| `BG` | `(14, 20, 32)` | background |
| `BG_SOFT` | `(21, 29, 46)` | subtle background lines |
| `PANEL` | `(17, 25, 40)` | event list panel |
| `ACCENT` | `(53, 224, 200)` | cyan/teal (title, BOTH status, headings) |
| `TEXT` | `(232, 238, 247)` | main text |
| `MUTED` | `(147, 160, 180)` | secondary text, timestamps |
| `DIM` | `(60, 74, 96)` | footer / subtle |
| `RED` | `(240, 90, 90)` | SSH |
| `ORANGE` | `(240, 160, 60)` | SMB |
| `GREEN` | `(90, 220, 120)` | file events |

Status colors:
- `IDLE` → `(120, 138, 168)` (grey-blue)
- `SSH` → `RED`
- `SMB` → `ORANGE`
- `BOTH` → `ACCENT`

## View exit logic

The view exits on:
- `pygame.QUIT` (window closed),
- any `KEYDOWN` event (key pressed),
- any `JOYBUTTONDOWN` event (controller button).

After the loop ends: the watcher is stopped (`terminate` → `kill` as
fallback), then `pygame.quit()`.

## Known limitations & notes

- **`os.kill(pid, 0)` semantics:** only valid on Linux (target platform).
  On Windows it behaves differently — the parent check is therefore only
  valid for the Knulli.
- **File scan duration:** `find /userdata` takes ~3.2–3.5 s (25k+ files).
  Therefore the scan only runs every ~30 s (`FILE_SCAN_EVERY=6`).
- **`/userdata` is exFAT:** inotify works, but mtime polling is preferred
  for robustness.
- **Device goes to sleep:** after inactivity the Knulli goes to sleep;
  SSH/SCP fail with timeout.
- **fb0 conflict:** when the view and the EmulationStation launcher both
  access `/dev/fb0` at the same time, the launcher can end up in the `T`
  state. Solution: `kill -9 <launcher-pid>` → the wrapper restarts it.
- **SSH key auth:** does not work on the Knulli (`Permission denied`);
  must go through password / `SSH_ASKPASS`.
