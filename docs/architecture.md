# Architecture

Dieses Dokument beschreibt im Detail, wie das Projekt aufgebaut ist, wie Daten
fließen und wie die Lebenszyklen der Komponenten gekoppelt sind. Ziel: Ein
AI-Assistent (oder ein Entwickler) kann daraus den Zustand, die Verantwortung
und die Kopplungen der Komponenten ableiten — ohne die Source-Code-Dateien
vollständig lesen zu müssen.

## Komponentenübersicht

```
┌───────────────────────────────────────────────────────────────┐
│  Knulli-Menü (EmulationStation)                               │
│   └─ startet:  access-view.pygame   (via ["pygame", rom])    │
│        └─ runpy → access_view.py                              │
│             ├─ startet: access_watch.py (Kind-Prozess)        │
│             │    └─ schreibt /tmp/hermes_access.log          │
│             └─ rendert /tmp/hermes_access.log (Pygame)        │
└───────────────────────────────────────────────────────────────┘
```

Drei Prozesse (maximal), zwei davon nur während die View offen sind:

1. **`access_view.py`** — die Pygame-App. Läuft nur, solange die View geöffnet ist.
   - Startet den Watcher als Kind-Prozess.
   - Liest die Status-Datei und rendert sie.
   - Beendet den Watcher beim eigenen Beenden.
2. **`access_watch.py`** — der Watcher. Läuft **nur, solange die View offen ist**.
   - Monitorisiert SSH, SMB und Dateiänderungen.
   - Schreibt die Status-Datei fortlaufend.
   - Beendet sich automatisch, wenn die View (Parent) stirbt.
3. **`access-view.pygame`** — ein dünn-wrapped Launcher. Enthält keinen eigenen
   Logik-Code, ruft nur `access_view.py` über `runpy` auf.

## Datenfluss

```
   System (ss / smbstatus / find)
            │
            ▼
   access_watch.py  ──(schreibt)──▶  /tmp/hermes_access.log
                                        │
                                        ▼ (liest alle 0,5 s)
                                   access_view.py
                                        │
                                        ▼
                                  Pygame-Display (640×480)
```

- **Watcher → Status-Datei:** Der Watcher berechnet den aktuellen Zustand
  (SSH/SMB-Verbindungen, geänderte Dateien) und schreibt ihn atomar
  (`os.replace` auf eine `.tmp`-Datei) nach `/tmp/hermes_access.log`.
- **Status-Datei → View:** Die View liest die Datei alle 0,5 s und rendert sie.
  Sie startet den Watcher niemals selbst direkt „für immer“ — nur als
  Kind-Prozess mit eigener Lebensdauer.
- **Kein direkter Prozess-Kommunikation:** Die beiden Prozesse kommunizieren
  ausschließlich über die Datei. Dadurch sind sie robust gegenüber
  Prozessstart-/Stopp-Reihenfolgen und es gibt keine Race-Conditions über
  IPC.

## Lebenszyklus (View-only)

Die zentrale Designentscheidung: **Der Watcher läuft nur, solange die View offen
ist.**

| Zeitpunkt | Watcher | Begründung |
|---|---|---|
| View wird geöffnet | startet | `start_watcher()` in `access_view.py` |
| View läuft | läuft | prüft jeden Takt, ob die View lebt |
| View wird geschlossen (normal) | wird von der View beendet | `watcher_proc.terminate()` / `kill()` |
| View wird gekillt (Signal) | beendet sich selbst | Parent-PID-Check im Watcher-Loop |

### Wie der Watcher den Tod der View erkennt

```python
parent_pid = os.environ.get("ACCESS_WATCH_PARENT_PID")   # PID der View
...
while True:
    if parent_pid is not None and not _parent_alive(parent_pid):
        break   # View ist weg → Watcher beendet sich
    ...
    time.sleep(TICK_SECONDS)
```

`_parent_alive(pid)` verwendet `os.kill(pid, 0)`:
- Process existiert → `True`
- Process nicht mehr vorhanden (`ProcessLookupError`) → `False`
- Kein Zugriff (`OSError`/`PermissionError`) → `True` (als lebendig behandeln)

> **Wichtig (Linux-Semantik):** Auf Linux wirft `os.kill(pid, 0)` genau dann
> `ProcessLookupError`, wenn der Process nicht mehr existiert. Auf Windows
> gilt das nicht — daher ist dieser Check nur für die Zielplattform (Linux/
> aarch64 auf dem Knulli) valid.

### Timing-Hinweis

Der Parent-Check findet **nur am Anfang jeder Loop-Iteration** statt. Normal
jeder Takt = 5 s. Wenn die View stirbt, während ein (langer) Datei-Scan
(`find /userdata`, ~3,5 s, Timeout 30 s) läuft, beendet sich der Watcher erst
bei der nächsten Iteration. In der Praxis ist das kein Problem, weil die View
den Watcher bei normalem Beenden ohnehin direkt tötet. Der Self-Termination-
Pfad ist nur der Fallback für den Fall, dass die View per Signal gekillt
wird.

## Warum View-only und nicht persistent?

- **CPU-Einsparung:** Ein persistenter Watcher läuft 24/7 (alle 5 s `ss`/`smbstatus`, alle ~30 s `find /userdata`). View-only spart diesen Dauerbetrieb.
- **Trade-off:** Die Event-Liste ist beim Ersten Öffnen leer (Baseline wird beim Watcher-Start gesetzt). Wer Zugriffe „rückwirkend“ sehen möchte, bräuchte einen persistenten Watcher.
- Diese Wahl wurde bewusst getroffen: weniger CPU im Alltag, akzeptierbare
  (leere) Startliste.

## Fehlerbehandlung & Robustheit

- **Watcher-Start fehlschlägt:** `start_watcher()` gibt `None` zurück und
  die View läuft weiter (zeigt nur den alten/leeren Status).
- **Status-Datei fehlt:** Die View gibt `IDLE` zurück, wenn die Datei nicht
  lesbar ist.
- **Unterlegene Befehle (`ss`, `smbstatus`, `find`):** laufen über eine
  `run()`-Hilfsfunktion mit `timeout`; bei Fehler wird leer zurückgegeben.
- **Datei-Schreiben:** atomar über `os.replace`, damit die View nie eine
  halbschreibende Datei liest.
- **Stale-PID:** Der Watcher wird nicht über eine PID-Datei verwaltet (das war
  im persistenten Design der Fall). Stattdessen ist er strikt ein Kind der
  View und hängt deren Lebensdauer ab.
