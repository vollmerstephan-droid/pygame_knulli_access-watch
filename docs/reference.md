# Reference

Referenzen zu Dateien, Konstanten, dem Status-Datei-Format und den Farben.

## Dateien

### `access_watch.py`

Der Watcher. Monitore SSH- und SMB-Verbindungen sowie Dateiänderungen in
`/userdata` und schreibt die Status-Datei fortlaufend.

- **Start:** `python3 /userdata/tools/access_watch.py`
- **Umgebungsvariable:** `ACCESS_WATCH_PARENT_PID` — PID der View. Ist sie
  gesetzt und der Parent-Prozess stirbt, beendet sich der Watcher. Ist sie
  nicht gesetzt (manueller Start), läuft der Watcher endlos.
- **Hauptfunktion:** `main()` — Infinite Loop mit Takt.
- **Hilfsfunktionen:**
  - `_parent_alive(pid)` — prüft via `os.kill(pid, 0)`, ob der Parent lebt.
  - `run(cmd, timeout=10)` — führt einen Befehl aus, gibt gestripten stdout
    zurück, bei Fehler `""`.
  - `get_ssh_connections()` — aktive SSH-Verbindungen (Port 22) über `ss`.
  - `get_smb_clients()` — aktive SMB-Clients über `smbstatus` (Service-Sektion).
  - `scan_files()` — `{pfad: mtime}` für alle Dateien unter `/userdata` über `find`.
- **Klasse `Watcher`:**
  - `update_ssh()` / `update_smb()` / `update_files()` — aktualisieren die
    jeweiligen Mengen und erfassen Differenzen als Events.
  - `status()` — liefert `(status, ssh_count, smb_count)`.
  - `write_status()` — schreibt die Status-Datei atomar.
  - `primed` — Flag; erst nach dem ersten Scan werden Änderungen als Events
    erfasst (Sonst würde der komplette Bestand beim Start als „new“ gelistet).

### `access_view.py`

Die Pygame-View. Liest die Status-Datei und rendert sie. Startet und beendet
den Watcher.

- **Start:** wird über `access-view.pygame` (runpy) aufgerufen.
- **CLI-Argumente:**
  - `--shot <pfad>` — rendert ein einzelnes Frame, speichert den Screenshot und
    beendet sich. Nutzt sich zum Testen / für Thumbnails.
- **Hauptfunktion:** `main()`.
- **Hilfsfunktionen:**
  - `parse_status_file(path)` — liest die Status-Datei, gibt
    `(status, ssh_count, smb_count, events)`.
  - `render_truncated(font, text, color, max_width, ellipsis="...")` — rendert
    Text und kürzt bei Überschreitung von `max_width` mit Ellipsis (verhindert
    Overflow bei langen Pfaden).
  - `start_watcher()` — startet den Watcher als Kind-Prozess, setzt
    `ACCESS_WATCH_PARENT_PID` auf die eigene PID, gibt den `Popen`-Prozess
    zurück (oder `None` bei Fehler).

### `access-view.pygame`

Dünner Launcher. Enthält nur `runpy`-Aufruf auf `access_view.py`. Wird vom
Knulli-Menü ausgeführt (das Knulli führt `.pygame`-Dateien als Python-Skript
via `pygame <rom>` aus).

### `images/access-view.png`

Thumbnail für das Menü (640×480). Ein Screenshot der View im SSH-Status.

## Konfiguration (Konstanten)

### In `access_watch.py`

| Konstante | Wert | Bedeutung |
|---|---|---|
| `STATUS_FILE` | `/tmp/hermes_access.log` | Pfad der Status-Datei |
| `USERDATA_DIR` | `/userdata` | Verzeichnis, das gescannt wird |
| `SSH_PORT` | `22` | SSH-Port |
| `TICK_SECONDS` | `5` | Basis-Takt für SSH/SMB + Statusschreiben |
| `FILE_SCAN_EVERY` | `6` | Datei-Scan alle 6 Ticks (~30 s) |
| `EVENT_LIMIT` | `100` | Ringpuffer-Größe für Events |

### In `access_view.py`

| Konstante | Wert | Bedeutung |
|---|---|---|
| `W, H` | `640, 480` | Auflösung |
| `FPS` | `30` | Bildwiederholungsrate |
| `STATUS_FILE` | `/tmp/hermes_access.log` | Pfad der Status-Datei |
| `WATCHER_PATH` | `/userdata/tools/access_watch.py` | Pfad des Watchers |
| `DETAIL_X` | `190` | x-Position der Event-Details |
| `MAX_DETAIL_W` | `(W-40) - DETAIL_X - 10` | Max. Breite der Details (keine Overflow) |

## Status-Datei-Format

```
STATUS=BOTH
SSH_COUNT=1
SMB_COUNT=0
LAST_UPDATE=2026-12-01T12:28:42
---
2026-12-01T12:28:42 | ssh | new 192.168.178.61
2026-12-01T12:29:12 | file | modified /userdata/roms/pygame/foo.pygame
```

- **Header-Blöcke** (Zeilen mit `=`):
  - `STATUS` — `IDLE`, `SSH`, `SMB`, `BOTH`.
  - `SSH_COUNT` — Anzahl aktiver SSH-Verbindungen.
  - `SMB_COUNT` — Anzahl aktiver SMB-Sessionen.
  - `LAST_UPDATE` — ISO-8601-Timestamp der letzten Aktualisierung.
- **Trennzeile:** `---`
- **Event-Zeilen:** `<timestamp> | <typ> | <detail>`
  - `typ` ∈ `{ssh, smb, file}`
  - `detail` ∈ `{new <ip>, closed <ip>, new <pfad>, modified <pfad>}`

## Farben (Indigo-Blue-Theme)

| Name | Wert | Verwendung |
|---|---|---|
| `BG` | `(14, 20, 32)` | Hintergrund |
| `BG_SOFT` | `(21, 29, 46)` | dezente Hintergrundlinien |
| `PANEL` | `(17, 25, 40)` | Event-Listen-Panel |
| `ACCENT` | `(53, 224, 200)` | Cyan/Teal (Titel, BOTH-Status, Überschriften) |
| `TEXT` | `(232, 238, 247)` | Haupttext |
| `MUTED` | `(147, 160, 180)` | Sekundärtext, Zeitstempel |
| `DIM` | `(60, 74, 96)` | Footer / dezent |
| `RED` | `(240, 90, 90)` | SSH |
| `ORANGE` | `(240, 160, 60)` | SMB |
| `GREEN` | `(90, 220, 120)` | Datei-Events |

Status-Farben:
- `IDLE` → `(120, 138, 168)` (grau-blau)
- `SSH` → `RED`
- `SMB` → `ORANGE`
- `BOTH` → `ACCENT`

## Beendigungs-Logik der View

Die View beendet sich bei:
- `pygame.QUIT` (Fenster geschlossen),
- jeder `KEYDOWN`-Event (Taste gedrückt),
- jeder `JOYBUTTONDOWN`-Event (Controller-Button).

Nach dem Beenden des Loops: Watcher wird beendet (`terminate` → `kill` als
Fallback), dann `pygame.quit()`.

## Bekannte Einschränkungen & Hinweise

- **`os.kill(pid, 0)`-Semantik:** Nur auf Linux gültig (Zielplattform). Auf
  Windows verhält es sich anders — der Parent-Check ist daher nur für den
  Knulli valid.
- **Datei-Scan-Dauer:** `find /userdata` dauert ~3,2–3,5 s (25k+ Dateien).
  Deshalb wird der Scan nur alle ~30 s durchgeführt (`FILE_SCAN_EVERY=6`).
- **`/userdata` ist exFAT:** inotify funktioniert, aber mtime-Polling wird
  bevorzugt für Robustheit.
- **Gerät schläft aus:** Bei Inaktivität geht der Knulli in den Sleep; SSH/SCP
  scheitern mit Timeout.
- **fb0-Konflikt:** Wenn die View und der EmulationStation-Launcher gleichzeitig
  auf `/dev/fb0` zugreifen, kann der Launcher in den `T`-Zustand kommen.
  Lösung: `kill -9 <launcher-pid>` → Wrapper startet ihn neu.
- **SSH key-Auth:** Funktioniert nicht auf dem Knulli (`Permission denied`);
  muss über Passwort / `SSH_ASKPASS` geschehen.
