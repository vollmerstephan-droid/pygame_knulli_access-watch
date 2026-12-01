#!/usr/bin/env python3
"""
Network Access Watch - Pygame view for the Anbernic RG40XXV.

Reads only the local status file /tmp/hermes_access.log
(created by access_watch.py) and shows:
  * current status (IDLE / SSH / SMB / BOTH)
  * pulsing activity indicator while SSH or SMB is active
  * compact, scrollable event / access list (recent accesses / changed
    paths); scroll with up/down, close confirmation on any other key

The event list is stable while the tool is open: it does not clear or jump
when the status file is re-read. New events only appear at the top while
the cursor is on the newest event; otherwise the visible list is frozen and
the cursor keeps its position.

Close: close window, or press a controller button (mapped to keyboard
      events by evmapy: start/select/a/b/arrows). Up/Down scroll the
      event list; any other key shows a confirmation prompt ("Close?
      [A] Yes / [B] No"); No is the default, and waiting 10 s without an
      answer also cancels.

Additionally (normal mode only, not with --shot):
  * Suppresses the extended sleep (system.batterysaver.extendedmode=none)
    while running and restores the original value on exit.
    The idle stage (dim) stays allowed: the tool is re-niced to 0, so the
    aggressive pause (targets nice == -4) does not pause the tool.

Start:      python3 /userdata/tools/access_view.py
Screenshot: python3 /userdata/tools/access_view.py --shot /tmp/shot.png
"""

import os
import sys
import math
import signal
import subprocess
import time
import pygame
from contextlib import contextmanager, nullcontext

W, H = 640, 480
FPS = 30
# Seconds a "Close?" confirmation prompt is shown before auto-cancelling
# (No is the default).
CONFIRM_TIMEOUT = 10.0

STATUS_FILE   = "/tmp/hermes_access.log"
WATCHER_PATH  = "/userdata/tools/access_watch.py"

# --- Colors (Indigo-Blue-Theme, matching the case) ---------------------
BG         = (14, 20, 32)
BG_SOFT    = (21, 29, 46)
PANEL      = (17, 25, 40)
CURSOR_BG  = (34, 48, 80)   # distinctly lighter than PANEL (selected row)
ACCENT     = (53, 224, 200)   # cyan / teal
TEXT       = (232, 238, 247)
MUTED      = (147, 160, 180)
DIM        = (60, 74, 96)
RED        = (240, 90, 90)     # SSH
ORANGE     = (240, 160, 60)    # SMB
GREEN      = (90, 220, 120)    # file

STATUS_COLORS = {
    "IDLE": (120, 138, 168),
    "SSH": RED,
    "SMB": ORANGE,
    "BOTH": ACCENT,
}
STATUS_LABELS = {
    "IDLE": "IDLE",
    "SSH": "SSH ACTIVE",
    "SMB": "SMB ACTIVE",
    "BOTH": "SSH + SMB ACTIVE",
}
EVENT_COLORS = {
    "ssh": RED,
    "smb": ORANGE,
    "file": GREEN,
}


def parse_status_file(path):
    """Reads the status file. Returns (status, ssh_count, smb_count, events)."""
    status, ssh_count, smb_count, events = "IDLE", 0, 0, []
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            lines = f.read().splitlines()
    except OSError:
        return status, ssh_count, smb_count, events
    for line in lines:
        line = line.strip()
        if not line or line == "---":
            continue
        if line.startswith("STATUS="):
            status = line.split("=", 1)[1]
        elif line.startswith("SSH_COUNT="):
            try:
                ssh_count = int(line.split("=", 1)[1] or 0)
            except ValueError:
                pass
        elif line.startswith("SMB_COUNT="):
            try:
                smb_count = int(line.split("=", 1)[1] or 0)
            except ValueError:
                pass
        elif " | " in line:
            parts = line.split(" | ", 2)
            if len(parts) == 3:
                events.append((parts[0], parts[1], parts[2]))
    return status, ssh_count, smb_count, events


def render_truncated(font, text, color, max_width, ellipsis="..."):
    """Renders text and truncates with ellipsis when max_width is exceeded."""
    if font.size(text)[0] <= max_width:
        return font.render(text, True, color)
    ell_w = font.size(ellipsis)[0]
    avail = max_width - ell_w
    if avail <= 0:
        return font.render(ellipsis, True, color)
    i = len(text)
    while i > 0 and font.size(text[:i] + ellipsis)[0] > max_width:
        i -= 1
    return font.render(text[:i] + ellipsis, True, color)


def _render_close_prompt(screen, font_title, font_label, font_foot):
    """Renders the "Close?" confirmation prompt (A = Yes, B = No, No focused)."""
    overlay = pygame.Surface((W, H), pygame.SRCALPHA)
    overlay.fill((0, 0, 0, 128))
    screen.blit(overlay, (0, 0))
    panel_w, panel_h = 400, 160
    px = (W - panel_w) // 2
    py = (H - panel_h) // 2
    pygame.draw.rect(screen, PANEL, (px, py, panel_w, panel_h), border_radius=10)
    pygame.draw.rect(screen, ACCENT, (px, py, panel_w, panel_h), width=2, border_radius=10)
    title = font_title.render("Close?", True, TEXT)
    screen.blit(title, title.get_rect(center=(W // 2, py + 36)))
    yes = font_label.render("[A] Yes", True, MUTED)
    screen.blit(yes, yes.get_rect(center=(W // 2 - 80, py + 85)))
    no = font_label.render("[B] No", True, ACCENT)
    screen.blit(no, no.get_rect(center=(W // 2 + 80, py + 85)))
    hint = font_foot.render("no answer for 10 s -> No", True, DIM)
    screen.blit(hint, hint.get_rect(center=(W // 2, py + 125)))


# --- Event list navigation (stable, scrollable) ------------------------

def _find_cursor_index(events, cursor_key):
    """Returns the chronological index of cursor_key in events, or -1 if the
    event was not found (e.g. it was dropped from the ring buffer)."""
    for i, e in enumerate(events):
        if e == cursor_key:
            return i
    return -1


def _navigate_key(events, cursor_key, direction):
    """Returns the cursor event after navigating the list.

    direction: -1 = up (towards newer events), +1 = down (towards older).
    The cursor is clamped to the ends of the list. If cursor_key is None
    (no event selected yet), nothing happens.
    """
    if not events or cursor_key is None:
        return cursor_key
    n = len(events)
    idx = _find_cursor_index(events, cursor_key)
    if idx == -1:
        idx = n - 1
    if direction < 0:
        return events[idx + 1] if idx < n - 1 else cursor_key
    return events[idx - 1] if idx > 0 else cursor_key


def _update_event_cursor(events, prev_events, cursor_key, cursor_idx,
                         start_display, max_lines):
    """Updates the event list cursor and scroll position after the status
    file was re-read. The visible list stays stable: new events only appear
    at the top while the cursor is on the newest event, otherwise the user's
    position is frozen.

    Returns (cursor_key, cursor_idx, start_display).
    """
    n = len(events)
    if n == 0:
        return None, 0, 0
    if cursor_key is None:
        # First load: start on the newest event.
        return events[-1], n - 1, 0
    if n > len(prev_events):
        # New event(s) arrived: only follow if the cursor was on the
        # previous newest; otherwise freeze the visible list.
        was_following = (cursor_key == prev_events[-1])
        if was_following:
            cursor_key = events[-1]
            start_display = 0
        else:
            start_display = min(start_display + (n - len(prev_events)),
                                max(0, n - max_lines))
    cursor_idx = _find_cursor_index(events, cursor_key)
    if cursor_idx == -1:
        # The cursor event was dropped (ring buffer rotated).
        return events[-1], n - 1, 0
    cursor_display = n - 1 - cursor_idx
    if cursor_display < start_display:
        start_display = cursor_display
    elif cursor_display > start_display + max_lines - 1:
        start_display = cursor_display - (max_lines - 1)
    start_display = max(0, min(start_display, max(0, n - max_lines)))
    return cursor_key, cursor_idx, start_display


# --- Suspend guard & re-nice (no sleep mode while the tool is running) ---

def _get_setting(key):
    """Reads a Knulli setting via knulli-settings-get."""
    try:
        out = subprocess.run(["knulli-settings-get", key],
                             capture_output=True, text=True, timeout=5)
        return out.stdout.strip()
    except Exception as e:
        print("[access_view] Failed to read setting: %s" % e)
        return None


def _set_setting(key, value):
    """Sets a Knulli setting via knulli-settings-set."""
    try:
        subprocess.run(["knulli-settings-set", key, value],
                       capture_output=True, text=True, timeout=5)
        return True
    except Exception as e:
        print("[access_view] Failed to set setting: %s" % e)
        return False


@contextmanager
def suspend_guard():
    """Suppresses the extended sleep while running and restores the
    original value afterwards.

    The extended hook does nothing with system.batterysaver.extendedmode=none
    (no knulli-suspend). The idle stage (dim) is unaffected, since it reads a
    different key (system.batterysaver.mode).
    """
    original = _get_setting("system.batterysaver.extendedmode")
    if original is None:
        print("[access_view] system.batterysaver.extendedmode not readable "
              "(knulli-settings-get not available) - continuing without "
              "suspend guard.")
        yield
        return
    _set_setting("system.batterysaver.extendedmode", "none")
    try:
        yield
    finally:
        _set_setting("system.batterysaver.extendedmode", original)


def _set_own_nice(level):
    """Sets the own nice value (the tool runs as root).

    The aggressive idle pause pauses exactly the processes with
    nice == -4 (the value the launcher starts the game with). Re-nicing to
    0 (inherited by the watcher child process) keeps the tool from being
    paused during the allowed DIM stage.
    """
    try:
        import ctypes
        libc = ctypes.CDLL("libc.so.6")
        libc.setpriority(0, os.getpid(), level)
    except Exception as e:
        print("[access_view] Re-nice failed: %s" % e)


def start_watcher(original_extendedmode=None):
    """Starts the watcher as a child process of the view.

    The watcher exits automatically when the view dies
    (via ACCESS_WATCH_PARENT_PID). If original_extendedmode is passed, it
    ends up in the child process environment as ACCESS_WATCH_EXTENDEDMODE_ORIGINAL
    (watcher fallback: restores the setting when the view crashed or was
    killed). Returns the Popen process.
    """
    env = os.environ.copy()
    env["ACCESS_WATCH_PARENT_PID"] = str(os.getpid())
    if original_extendedmode is not None:
        env["ACCESS_WATCH_EXTENDEDMODE_ORIGINAL"] = original_extendedmode
    try:
        proc = subprocess.Popen(
            [sys.executable, WATCHER_PATH],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
            env=env,
        )
        return proc
    except Exception as e:
        print("[access_view] Watcher start failed: %s" % e)
        return None


def main():
    shot_path = None
    if "--shot" in sys.argv:
        idx = sys.argv.index("--shot")
        if idx + 1 < len(sys.argv):
            shot_path = sys.argv[idx + 1]

    if shot_path is None:
        # Normal mode:
        # 1. Re-nice first (before starting the watcher, so the child
        #    process inherits the new value).
        _set_own_nice(0)
        # 2. Read the original extendedmode (guard + watcher fallback).
        original_extendedmode = _get_setting("system.batterysaver.extendedmode")
        watcher_proc = start_watcher(original_extendedmode=original_extendedmode)
    else:
        # --shot: short test run - no guard, no re-nice.
        watcher_proc = start_watcher()

    pygame.init()
    screen = pygame.display.set_mode((W, H))
    pygame.display.set_caption("Network Access Watch")
    clock = pygame.time.Clock()

    font_title = pygame.font.Font(None, 40)
    font_sub   = pygame.font.Font(None, 20)
    font_status = pygame.font.Font(None, 44)
    font_label = pygame.font.Font(None, 22)
    font_spec  = pygame.font.Font(None, 18)
    font_foot  = pygame.font.Font(None, 18)

    # Layout constants
    PANEL_TOP = 240
    PANEL_H   = 210
    LINE_H    = 22
    MAX_LINES = (PANEL_H - 12 - 8) // LINE_H
    # Event lines: timestamp (x=56) + detail (x=DETAIL_X); the detail is
    # truncated so it does not leave the panel right edge.
    DETAIL_X   = 190
    # Panel right edge = 40 + (W - 80) = W - 40 = 600
    MAX_DETAIL_W = (W - 40) - DETAIL_X - 10

    last_read = 0.0
    status, ssh_count, smb_count, events = "IDLE", 0, 0, []
    tick = 0
    running = True
    confirming = False   # close prompt is shown
    confirm_start = 0.0  # when the close prompt was shown
    # Event list navigation state (stable, scrollable list).
    #   cursor_key    -> (ts, etype, detail) of the highlighted event
    #                     (None before the first event is known).
    #   cursor_idx    -> chronological index of the cursor event (0 = oldest).
    #   start_display -> display row (0 = newest) of the topmost visible
    #                     event in the panel.
    #   prev_events   -> events list from the previous frame (used to detect
    #                     new events and keep the visible list stable).
    cursor_key = None
    cursor_idx = 0
    start_display = 0
    prev_events = []

    def _on_signal(signum, frame):
        """SIGTERM/SIGINT: clean exit (with restoring the setting)."""
        nonlocal running
        running = False
        try:
            pygame.event.post(pygame.event.Event(pygame.QUIT))
        except Exception:
            pass

    if shot_path is None:
        signal.signal(signal.SIGTERM, _on_signal)
        signal.signal(signal.SIGINT, _on_signal)

    # The guard suppresses the extended sleep while the tool is running.
    # In --shot mode it stays off (settings are not changed).
    guard = suspend_guard() if shot_path is None else nullcontext()

    with guard:
        try:
            while running:
                for event in pygame.event.get():
                    if event.type == pygame.QUIT:
                        running = False
                    elif event.type == pygame.KEYDOWN:
                        # evmapy maps the controller to keyboard events.
                        # Up/Down scroll the event list; any other key asks
                        # to close the program. While the prompt is shown:
                        # A = Yes (close), any other key = No (keep running).
                        if confirming:
                            if event.key == pygame.K_a:
                                running = False
                            else:
                                confirming = False
                        elif event.key == pygame.K_UP:
                            cursor_key = _navigate_key(events, cursor_key, -1)
                        elif event.key == pygame.K_DOWN:
                            cursor_key = _navigate_key(events, cursor_key, 1)
                        else:
                            confirming = True
                            confirm_start = time.time()

                # Auto-cancel the close prompt after CONFIRM_TIMEOUT seconds
                # (No is the default).
                if confirming and time.time() - confirm_start > CONFIRM_TIMEOUT:
                    confirming = False

                tick += 1

                # Re-read the status file (at most every 0.5 s)
                now = time.time()
                if now - last_read > 0.5:
                    status, ssh_count, smb_count, events = parse_status_file(STATUS_FILE)
                    last_read = now
                    cursor_key, cursor_idx, start_display = _update_event_cursor(
                        events, prev_events, cursor_key, cursor_idx, start_display,
                        MAX_LINES)
                    prev_events = events

                screen.fill(BG)

                # --- subtle background lines ---
                for i in range(0, W, 48):
                    pygame.draw.rect(screen, BG_SOFT, (i, 0, 2, H))

                # --- title ---
                title = font_title.render("Network Access Watch", True, TEXT)
                screen.blit(title, title.get_rect(center=(W // 2, 40)))
                sub = font_sub.render("SSH / SMB / file access on Knulli", True, MUTED)
                screen.blit(sub, sub.get_rect(center=(W // 2, 68)))

                # --- status ---
                status_color = STATUS_COLORS.get(status, STATUS_COLORS["IDLE"])
                label = STATUS_LABELS.get(status, status)
                status_text = font_status.render(label, True, status_color)
                screen.blit(status_text, (60, 100))

                # Pulsing activity indicator (right)
                active = status in ("SSH", "SMB", "BOTH")
                pulse = 0.5 + 0.5 * math.sin(tick * 0.15)
                ind_x, ind_y = W - 80, 118
                if active:
                    r = int(10 + 8 * pulse)
                    pygame.draw.circle(screen, status_color, (ind_x, ind_y), r)
                    ring_r = int(r + 6 * (1 - pulse))
                    if ring_r > 2:
                        ring = pygame.Surface((ring_r * 2, ring_r * 2), pygame.SRCALPHA)
                        pygame.draw.circle(ring, status_color, (ring_r, ring_r), ring_r, width=2)
                        ring.set_alpha(int(120 * pulse))
                        screen.blit(ring, (ind_x - ring_r, ind_y - ring_r))
                else:
                    pygame.draw.circle(screen, (50, 60, 80), (ind_x, ind_y), 10)

                # --- counters ---
                ssh_line = font_label.render("SSH: %d connection(s)" % ssh_count, True,
                                             RED if ssh_count else MUTED)
                smb_line = font_label.render("SMB: %d session(s)" % smb_count, True,
                                             ORANGE if smb_count else MUTED)
                screen.blit(ssh_line, (60, 170))
                screen.blit(smb_line, (60, 198))

                # --- event list (stable, scrollable) ---
                list_title = font_label.render("Recent access / changes", True, ACCENT)
                screen.blit(list_title, (60, 222))

                pygame.draw.rect(screen, PANEL, (40, PANEL_TOP, W - 80, PANEL_H),
                                 border_radius=8)

                if events:
                    for i in range(MAX_LINES):
                        display_row = start_display + i
                        if display_row >= len(events):
                            break
                        chron_idx = len(events) - 1 - display_row
                        ts, etype, detail = events[chron_idx]
                        y = PANEL_TOP + 14 + i * LINE_H
                        color = EVENT_COLORS.get(etype, MUTED)
                        is_cursor = (display_row == len(events) - 1 - cursor_idx)
                        if is_cursor:
                            pygame.draw.rect(screen, CURSOR_BG, (44, y - 2,
                                                                W - 88, LINE_H - 2),
                                             border_radius=4)
                            pygame.draw.rect(screen, ACCENT, (44, y - 2, 4, LINE_H - 2),
                                             border_radius=2)
                        ts_text = font_spec.render(ts, True, TEXT if is_cursor else MUTED)
                        detail_text = render_truncated(font_spec, detail, color, MAX_DETAIL_W)
                        screen.blit(ts_text, (56, y))
                        screen.blit(detail_text, (DETAIL_X, y))
                else:
                    empty = font_spec.render("No events yet", True, DIM)
                    screen.blit(empty, (60, PANEL_TOP + 30))

                # Footer
                foot = font_foot.render("Up/Down: scroll events   Any other key: close", True, DIM)
                screen.blit(foot, foot.get_rect(center=(W // 2, H - 22)))

                if confirming:
                    _render_close_prompt(screen, font_status, font_label, font_foot)

                pygame.display.flip()
                clock.tick(FPS)

                if shot_path is not None:
                    pygame.image.save(screen, shot_path)
                    print("[access_view] Screenshot saved to: %s" % shot_path)
                    running = False
        finally:
            # Stop the watcher cleanly (it also exits on its own if the view dies)
            if watcher_proc is not None:
                try:
                    watcher_proc.terminate()
                    watcher_proc.wait(timeout=3)
                except Exception:
                    try:
                        watcher_proc.kill()
                    except Exception:
                        pass
            pygame.quit()
            # The guard exits here: restores the original setting.


if __name__ == "__main__":
    main()
