#!/usr/bin/env python3
"""
Hermes Access View - Pygame-Anzeige für den Anbernic RG40XXV.

Liest ausschließlich die lokale Status-Datei /tmp/hermes_access.log
(vom access_watch.py erzeugt) und zeigt:
  * aktuellen Status (IDLE / SSH / SMB / BOTH)
  * pulsierenden Aktivitäts-Indikator, solange SSH oder SMB aktiv ist
  * kompakte Event-/Zugriffsliste (letzte Zugriffe / geänderte Pfade)

Beenden: ESC, Fenster schließen, oder jede Controller-Taste (via evmapy
        als Tastatur-Events abgebildet: Start/Select/A/B/Pfeile).

Start:      python3 /userdata/tools/access_view.py
Screenshot: python3 /userdata/tools/access_view.py --shot /tmp/shot.png
"""

import os
import sys
import math
import subprocess
import time
import pygame

W, H = 640, 480
FPS = 30

STATUS_FILE   = "/tmp/hermes_access.log"
WATCHER_PATH  = "/userdata/tools/access_watch.py"

# --- Farben (Indigo-Blue-Theme, passend zum Gehäuse) ---------------------
BG         = (14, 20, 32)
BG_SOFT    = (21, 29, 46)
PANEL      = (17, 25, 40)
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
    """Liest die Status-Datei. Gibt (status, ssh_count, smb_count, events)."""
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
    """Rendert Text und kürzt bei Überschreitung von max_width mit Ellipsis."""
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


def start_watcher():
    """Startet den Watcher als Kind-Prozess der View.

    Der Watcher beendet sich automatisch, wenn die View stirbt
    (über ACCESS_WATCH_PARENT_PID). Gibt den Popen-Prozess zurück.
    """
    env = os.environ.copy()
    env["ACCESS_WATCH_PARENT_PID"] = str(os.getpid())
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
        print("[access_view] Watcher-Start fehlgeschlagen: %s" % e)
        return None


def main():
    shot_path = None
    if "--shot" in sys.argv:
        idx = sys.argv.index("--shot")
        if idx + 1 < len(sys.argv):
            shot_path = sys.argv[idx + 1]

    watcher_proc = start_watcher()

    pygame.init()
    screen = pygame.display.set_mode((W, H))
    pygame.display.set_caption("Hermes Access Watch")
    clock = pygame.time.Clock()

    font_title = pygame.font.Font(None, 40)
    font_sub   = pygame.font.Font(None, 20)
    font_status = pygame.font.Font(None, 44)
    font_label = pygame.font.Font(None, 22)
    font_spec  = pygame.font.Font(None, 18)
    font_foot  = pygame.font.Font(None, 18)

    # Layout-Konstanten
    PANEL_TOP = 240
    PANEL_H   = 210
    LINE_H    = 22
    MAX_LINES = (PANEL_H - 12 - 8) // LINE_H
    # Event-Zeilen: Zeitstempel (x=56) + Detail (x=DETAIL_X), Detail wird
    # so abgeschnitten, dass es nicht die Panel-Rechteck-Right edge verlässt.
    DETAIL_X   = 190
    # Panel rechte Kante = 40 + (W - 80) = W - 40 = 600
    MAX_DETAIL_W = (W - 40) - DETAIL_X - 10

    last_read = 0.0
    status, ssh_count, smb_count, events = "IDLE", 0, 0, []
    tick = 0
    running = True

    while running:
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                running = False
            elif event.type == pygame.KEYDOWN:
                # Robust: jede Taste/Controller-Button beendet das Programm
                # (evmapy mappt den Controller auf Tastatur-Events).
                running = False
            elif event.type == pygame.JOYBUTTONDOWN:
                running = False

        tick += 1

        # Status-Datei (max. alle 0,5 s) neu lesen
        now = time.time()
        if now - last_read > 0.5:
            status, ssh_count, smb_count, events = parse_status_file(STATUS_FILE)
            last_read = now

        screen.fill(BG)

        # --- dezente Hintergrundlinien ---
        for i in range(0, W, 48):
            pygame.draw.rect(screen, BG_SOFT, (i, 0, 2, H))

        # --- Titel ---
        title = font_title.render("Hermes Access Watch", True, TEXT)
        screen.blit(title, title.get_rect(center=(W // 2, 40)))
        sub = font_sub.render("Zugriff auf Knulli (SSH / SMB / Dateien)", True, MUTED)
        screen.blit(sub, sub.get_rect(center=(W // 2, 68)))

        # --- Status ---
        status_color = STATUS_COLORS.get(status, STATUS_COLORS["IDLE"])
        label = STATUS_LABELS.get(status, status)
        status_text = font_status.render(label, True, status_color)
        screen.blit(status_text, (60, 100))

        # Pulsierender Aktivitäts-Indikator (rechts)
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

        # --- Zähler ---
        ssh_line = font_label.render("SSH: %d Verbindung(en)" % ssh_count, True,
                                     RED if ssh_count else MUTED)
        smb_line = font_label.render("SMB: %d Session(s)" % smb_count, True,
                                     ORANGE if smb_count else MUTED)
        screen.blit(ssh_line, (60, 170))
        screen.blit(smb_line, (60, 198))

        # --- Event-Liste ---
        list_title = font_label.render("Letzte Zugriffe / Änderungen", True, ACCENT)
        screen.blit(list_title, (60, 222))

        pygame.draw.rect(screen, PANEL, (40, PANEL_TOP, W - 80, PANEL_H),
                         border_radius=8)

        lines_to_show = list(events)[-MAX_LINES:][::-1]  # neueste oben
        for i, (ts, etype, detail) in enumerate(lines_to_show):
            y = PANEL_TOP + 14 + i * LINE_H
            color = EVENT_COLORS.get(etype, MUTED)
            ts_text = font_spec.render(ts, True, MUTED)
            detail_text = render_truncated(font_spec, detail, color, MAX_DETAIL_W)
            screen.blit(ts_text, (56, y))
            screen.blit(detail_text, (DETAIL_X, y))

        # Footer
        foot = font_foot.render("Taste / Controller-Button zum Beenden", True, DIM)
        screen.blit(foot, foot.get_rect(center=(W // 2, H - 22)))

        pygame.display.flip()
        clock.tick(FPS)

        if shot_path is not None:
            pygame.image.save(screen, shot_path)
            print("[access_view] Screenshot gespeichert nach: %s" % shot_path)
            running = False

    # Watcher sauber beenden (er beendet sich auch selbst, wenn die View stirbt)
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


if __name__ == "__main__":
    main()
