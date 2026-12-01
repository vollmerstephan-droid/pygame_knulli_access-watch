# Feature: Kein Schlafmodus, solange das Tool läuft

**Status:** offen — zur Umsetzung
**Betrifft:** `access_view.py` + `access_watch.py`

## Anforderung

Solange die Access-View läuft, muss der Knulli **nicht** in den Schlafmodus
gehen. Konkret:

- Die **Extended-Stage** (`SUSPEND`) ist **nicht erlaubt**, solange das Tool
  läuft.
- Die **Idle-Stage** (`DIM`) ist **erlaubt**: Das Display darf abgedimmert
  oder ggf. abgeschaltet werden, um Strom zu sparen.
- Das Tool muss bei DIM **weiterlaufen** (Monitor aktiv), nur der
  Stromverbrauch des Displays soll sinken.

### Zielverhalten

| Zustand | Display | Tool / Watcher | Sleep |
|---|---|---|---|
| Tool läuft, aktiv (Input) | hell | läuft | nein |
| > 300 s ohne Input (Idle) | abgedimmt | **läuft weiter** | nein |
| > 900 s ohne Input (Extended) | abgedimmt | **läuft weiter** | **nein (unterdrückt)** |
| Tool beendet | normal | beendet | wie normal (Einstellungen wiederhergestellt) |

## Mechanismus auf dem Knulli (verifiziert 2026-12-01, scarab 20260511)

Idle-Verwaltung wird vom Daemon `/usr/bin/idlewatcher` umgesetzt
(Init: `/etc/init.d/S96idlewatcher-daemon`, Konfig:
`/etc/idlewatcher/idlewatcher.conf` → `idle=300`, `extended=900`,
`deadzone=25`). Idle wird über `/dev/input` (Eingabe-Events) erkannt.

**Idle-Hook** (`/etc/idlewatcher/idle.d/01idle-hooks`) liest
`system.batterysaver.mode` (aktuell `dim`) und führt aus:

- `dim` → `knulli-brightness dim` + optional Mute + optional **aggressiv**:
  pausiert alle Prozesse mit `nice == -4` (`kill -STOP`) und pausiert den
  Launcher.
- `dispoff` → `knulli-brightness dispoff` (+ optional Mute, aggressiv)
- `suspend` → `knulli-suspend`
- `shutdown` → `knulli-shutdown -s`

**Extended-Hook** (`/etc/idlewatcher/extended.d/01extended-hooks`) liest
`system.batterysaver.extendedmode` (aktuell `suspend`):

- `suspend` → `knulli-suspend`
- `shutdown` → `knulli-shutdown -s`
- `none` → nichts

Beide Hooks prüfen vor der Ausführung, ob unter `/var/run/battery-saver/`
eine `*.pause`-Datei existiert → wenn ja, wird die Aktion komplett
übersprungen. Wichtig: Diese Datei unterdrückt **beide** Stufen.

Einstellungen liegen in `/userdata/system/knulli.conf` (key=value),
lesbar/schreibbar über `knulli-settings-get` / `knulli-settings-set`. Die
Hooks lesen die Einstellungen **bei jedem Trigger** (live) — eine Änderung
wirkt also sofort beim nächsten Idle/Extended-Trigger.

Aktuelle Werte auf dem Gerät: `mode=dim`, `extendedmode=suspend`,
`aggressive=1`, `mute=1`.

**Wichtig:** Das Tool wird vom Launcher mit `nice -n -4 pygame <rom>`
gestartet → View- und Watcher-Prozess haben `nice == -4` und sind damit
Ziel der aggressiven Pause beim DIM.

## Lösung (zwei Teile)

### Teil 1 — Suspend unterdrücken (Extended-Stage)

Setze `system.batterysaver.extendedmode` während der Laufzeit auf `none` und
stelle den ursprünglichen Wert beim Beenden wiederher. Der Extended-Hook tut
bei `none` nichts → kein `knulli-suspend`. Die Idle-Stage (`dim`) ist
unbetroffen (anderer Schlüssel: `system.batterysaver.mode`).

- Verifiziert: `knulli-settings-set system.batterysaver.extendedmode none`
  → `knulli-settings-get` liefert sofort `none`; Rücksetzung auf `suspend`
  funktioniert (Roundtrip auf dem Gerät getestet).

### Teil 2 — Tool läuft bei DIM weiter (keine aggressive Pause)

Die aggressive Pause pausiert exakt Prozesse mit `nice == -4`. Das Tool muss
also nicht mehr `nice == -4` sein:

- Die View setzt beim Start — **vor** dem Watcher-Start, damit der
  Kind-Prozess den neuen Wert erbt — ihre eigene Nice-Wert auf `0` via
  `setpriority(PRIO_PROCESS, getpid(), 0)` (über `ctypes`).
- Der Watcher-Kind-Prozess erbt den Nice-Wert → wird ebenfalls nicht
  pausiert.
- Verifiziert: `setpriority(0, pid, -4)` → nice `-4`; `setpriority(0, pid, 0)`
  → nice `0` (rc=0). Der Aufruf läuft als root; die Erhöhung von `-4` auf
  `0` wäre auch ohne root erlaubt.

**Alternativen (abgelehnt):**

- `*.pause`-Datei in `/var/run/battery-saver/`: würde auch DIM unterdrücken
  (Display bleibt hell) → widerspricht „DIM ist erlaubt“.
- `system.batterysaver.aggressive=0` setzen: systemweit, beeinflusst alle
  Spiele → zu invasiv.

## Integration im Code

### `access_view.py`

1. Neue Hilfsfunktionen:

   ```python
   def _get_setting(key):
       """Liest eine Knulli-Einstellung via knulli-settings-get."""
       try:
           out = subprocess.run(["knulli-settings-get", key],
                                capture_output=True, text=True, timeout=5)
           return out.stdout.strip()
       except Exception as e:
           print("[access_view] Settings lesen fehlgeschlagen: %s" % e)
           return None

   def _set_setting(key, value):
       """Setzt eine Knulli-Einstellung via knulli-settings-set."""
       try:
           subprocess.run(["knulli-settings-set", key, value],
                          capture_output=True, text=True, timeout=5)
           return True
       except Exception as e:
           print("[access_view] Settings setzen fehlgeschlagen: %s" % e)
           return False
   ```

2. Suspend-Guard (Context-Manager):

   ```python
   from contextlib import contextmanager

   @contextmanager
   def suspend_guard():
       """Unterdrückt den Extended-Sleep während der Laufzeit und stellt
       den ursprünglichen Wert danach wiederher."""
       original = _get_setting("system.batterysaver.extendedmode")
       _set_setting("system.batterysaver.extendedmode", "none")
       try:
           yield
       finally:
           if original:
               _set_setting("system.batterysaver.extendedmode", original)
   ```

3. Re-Nice (muss vor `start_watcher()` laufen):

   ```python
   def _set_own_nice(level):
       """Setzt den eigenen Nice-Wert (Tool läuft als root)."""
       try:
           import ctypes
           libc = ctypes.CDLL("libc.so.6")
           libc.setpriority(0, os.getpid(), level)
       except Exception as e:
           print("[access_view] Re-Nice fehlgeschlagen: %s" % e)
   ```

4. In `main()`:
   - Nur im Normal-Modus aktivieren (nicht bei `--shot`).
   - `_set_own_nice(0)` direkt am Anfang, **vor** `start_watcher()`.
   - `with suspend_guard():` um Loop + Cleanup wickeln.
   - Signal-Handler für `SIGTERM`/`SIGINT` setzen, der `running = False`
     setzt, damit der Cleanup- und Restore-Code läuft (statt Standard-Kill).
   - Cleanup in `finally`: Watcher beenden, `pygame.quit()`, Guard endet
     (Restore der Einstellung).
   - Watcher-Start: zusätzlich `ACCESS_WATCH_EXTENDEDMODE_ORIGINAL=<Wert>`
     in die Umgebung des Child-Prozesses setzen (siehe Watcher-Fallback).

### `access_watch.py` (Fallback für Crash / kill)

Wenn die View SIGKILL-t oder abstürzt, läuft der Restore der Einstellung
nicht. Fallback: Der Watcher stellt die Einstellung zurück, wenn er den Tod
der View erkennt (bestehender Parent-PID-Check im Loop):

- Umgebungsvariable `ACCESS_WATCH_EXTENDEDMODE_ORIGINAL` (gesetzt von der
  View beim Watcher-Start).
- Watcher: Wenn der Parent stirbt →
  `_set_setting("system.batterysaver.extendedmode", original)` (best-effort)
  → dann beenden.

## Randfälle & Fehlermodi

| Fall | Verhalten |
|---|---|
| Normales Beenden (Taste / QUIT) | Restore auf Originalwert |
| SIGTERM / SIGINT | Handler → normaler Exit → Restore |
| SIGKILL / Crash | Watcher-Fallback stellt Einstellung wiederher (~5 s, nächster Takt) |
| Reboot während der Laufzeit | `extendedmode=none` bleibt in `knulli.conf` → manuell zurücksetzen |
| `knulli-settings-get/set` nicht verfügbar (andere Firmware) | Warnung; Tool läuft weiter ohne Guard (wie bisher) |
| Originalwert war bereits `none` | Restore ist No-Op |
| `--shot`-Modus | Kein Guard, kein Re-Nice (kurzer Testlauf) |
| User ändert Einstellung während der Laufzeit | Beim Beenden wird der Wert vom Startzeitpunkt wiederhergestellt |

## Akzeptanzkriterien (Test auf dem Knulli)

1. Tool über den Launcher starten; > 300 s ohne Input → Display abgedimmt,
   **Tool-Prozess läuft** (`ps -eo pid,ni,stat` → kein `T`-Zustand),
   Status-Datei wird weiter aktualisiert.
2. > 900 s ohne Input → Gerät geht **nicht** in den Sleep (Tool-Prozess
   lebt, Display bleibt abgedimmt).
3. Tool normal beenden → `knulli-settings-get system.batterysaver.extendedmode`
   liefert den Originalwert (`suspend`) zurück.
4. Tool mit `kill -9` → innerhalb ~5 s wird die Einstellung wieder auf
   `suspend` gesetzt (Watcher-Fallback).
5. `--shot`-Modus: Einstellung wird nicht verändert.
