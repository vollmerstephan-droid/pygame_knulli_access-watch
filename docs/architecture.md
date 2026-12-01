# Architecture

This document describes in detail how the project is structured, how data
flows, and how the lifecycles of the components are coupled. Goal: an
AI-assistant (or a developer) can derive the state, responsibility and
coupling of the components — without having to read the source code files
completely.

## Component overview

```
┌───────────────────────────────────────────────────────────────┐
│  Knulli menu (EmulationStation)                               │
│   └─ starts:  access-view.pygame   (via ["pygame", rom])     │
│        └─ runpy → access_view.py                              │
│             ├─ starts: access_watch.py (child process)        │
│             │    └─ writes /tmp/hermes_access.log             │
│             └─ renders /tmp/hermes_access.log (Pygame)        │
└───────────────────────────────────────────────────────────────┘
```

Three processes (at most), two of them only while the view is open:

1. **`access_view.py`** — the Pygame app. Runs only while the view is open.
   - Starts the watcher as a child process.
   - Reads the status file and renders it.
   - Stops the watcher on its own exit.
2. **`access_watch.py`** — the watcher. Runs **only while the view is open**.
   - Monitors SSH, SMB and file changes.
   - Continuously writes the status file.
   - Exits automatically when the view (parent) dies.
3. **`access-view.pygame`** — a thin launcher wrapper. Contains no logic
   of its own, only calls `access_view.py` via `runpy`.

## Data flow

```
   System (ss / smbstatus / find)
            │
            ▼
   access_watch.py  ──(writes)──▶  /tmp/hermes_access.log
                                        │
                                        ▼ (read every 0.5 s)
                                   access_view.py
                                        │
                                        ▼
                                  Pygame display (640×480)
```

- **Watcher → status file:** the watcher computes the current state
  (SSH/SMB connections, changed files) and writes it atomically
  (`os.replace` onto a `.tmp` file) to `/tmp/hermes_access.log`.
- **Status file → view:** the view reads the file every 0.5 s and renders
  it. It never starts the watcher directly "forever" — only as a
  child process with a finite lifetime.
- **No direct process communication:** the two processes communicate
  exclusively through the file. This makes them robust against
  process start/stop ordering and there are no IPC race conditions.

## Lifecycle (view-only)

Central design decision: **the watcher only runs while the view is open.**

| Time | Watcher | Reason |
|---|---|---|
| View opened | starts | `start_watcher()` in `access_view.py` |
| View running | runs | checks every tick whether the view is alive |
| View closed (normal) | stopped by the view | `watcher_proc.terminate()` / `kill()` |
| View killed (signal) | exits by itself | parent PID check in the watcher loop |

### How the watcher detects the view's death

```python
parent_pid = os.environ.get("ACCESS_WATCH_PARENT_PID")   # view PID
...
while True:
    if parent_pid is not None and not _parent_alive(parent_pid):
        break   # view is gone → watcher exits
    ...
    time.sleep(TICK_SECONDS)
```

`_parent_alive(pid)` uses `os.kill(pid, 0)`:
- Process exists → `True`
- Process no longer present (`ProcessLookupError`) → `False`
- No access (`OSError`/`PermissionError`) → `True` (treat as alive)

> **Important (Linux semantics):** On Linux, `os.kill(pid, 0)` raises
> `ProcessLookupError` exactly when the process no longer exists. This is
> not the case on Windows — therefore this check is only valid for the
> target platform (Linux/aarch64 on the Knulli).

### Timing note

The parent check only runs **at the start of every loop iteration**.
Normally one tick = 5 s. If the view dies while a (long) file scan
(`find /userdata`, ~3.5 s, timeout 30 s) is running, the watcher only
exits at the next iteration. In practice this is not a problem, because
the view kills the watcher directly on clean exit anyway. The
self-termination path is only the fallback for the case where the view
is killed by a signal.

## Why view-only and not persistent?

- **CPU savings:** a persistent watcher runs 24/7 (`ss`/`smbstatus` every
  5 s, `find /userdata` every ~30 s). View-only saves this continuous
  operation.
- **Trade-off:** the event list is empty on first open (the baseline is
  set when the watcher starts). Anyone who wants to see accesses
  "retroactively" would need a persistent watcher.
- This choice was made deliberately: less CPU in daily use, acceptable
  (empty) start list.

## Error handling & robustness

- **Watcher start fails:** `start_watcher()` returns `None` and the view
  keeps running (only shows the stale/empty status).
- **Status file missing:** the view returns `IDLE` when the file is not
  readable.
- **Underlying commands (`ss`, `smbstatus`, `find`):** run via a `run()`
  helper with `timeout`; on failure an empty string is returned.
- **File writing:** atomic via `os.replace`, so the view never reads a
  half-written file.
- **Stale PID:** the watcher is not managed via a PID file (that was the
  case in the persistent design). Instead it is strictly a child of the
  view and depends on its lifetime.
