# Hermes Access Watch

Lokaler Zugriff-Überblick für den **Anbernic RG40XXV** (Knulli) — eine
Pygame-App, die auf dem Gerät selbst anzeigt, **wann und wie** jemand das
System per **SSH**, **SMB** oder über **Dateiänderungen in `/userdata`**
zugreift.

Das Projekt besteht aus drei kleinen Bausteinen, die lokal auf dem Handheld
laufen:

| Komponente | Datei | Rolle |
|---|---|---|
| Watcher | `access_watch.py` | Monitore SSH/SMB-Verbindungen + Dateiänderungen, schreibt die Status-Datei |
| View | `access_view.py` | Pygame-UI, liest die Status-Datei und rendert sie |
| Launcher | `access-view.pygame` | Dünn-Wrapper (`runpy`), den das Knulli-Menü aufruft |

## Features

- Zeigt den aktuellen Status: `IDLE`, `SSH ACTIVE`, `SMB ACTIVE`, `SSH + SMB ACTIVE`.
- Zähler für aktive SSH-Verbindungen und SMB-Sessionen.
- Scrollbare Liste der letzten Zugriffe / Änderungen (bis zu 100 Events).
- **View-only-Lifecycle:** Der Watcher läuft nur, während die View offen ist.
  Kein dauerhafter Hintergrundprozess → minimaler CPU-Verbrauch.
- **Kein Schlafmodus, solange das Tool läuft:** Die Extended-Stage (`SUSPEND`) wird
  unterdrückt, während die View läuft. Die Idle-Stage (`DIM`) bleibt erlaubt —
  das Tool läuft dabei weiter (Re-Nice auf 0 statt -4, siehe unten).
- Indigo-Blue-Design (passt zum Gehäuse), 640×480, 30 FPS.

## Wie es funktioniert (Kurz)

1. Das Knulli-Menü startet `access-view.pygame`.
2. `access-view.pygame` startet `access_view.py` (via `runpy`).
3. Die View startet `access_watch.py` als **Kind-Prozess** und gibt ihre eigene PID über die Umgebungsvariable `ACCESS_WATCH_PARENT_PID` weiter.
4. Der Watcher prüft jeden Takt (5 s), ob die View (Parent) noch lebt. Ist die View weg, beendet sich der Watcher automatisch.
5. Die View liest `/tmp/hermes_access.log` (alle 0,5 s) und rendert den Stand.
6. Beim Beenden der View (Taste / Controller-Button) wird der Watcher explizit beendet.

> **Konsequenz:** Bei einem ersten Öffnen ist die Event-Liste leer, weil der
> Watcher erst beim Start die Baseline setzt. Ab dem Zeitpunkt, in dem die View
> offen ist, werden neue Zugriffe/Änderungen erfasst.

## Kein Schlafmodus, solange das Tool läuft

Solange die Access-View läuft, muss der Knulli **nicht** in den Schlafmodus
gehen:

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

### Mechanismus auf dem Knulli

Idle-Verwaltung wird vom Daemon `/usr/bin/idlewatcher` umgesetzt
(Init: `/etc/init.d/S96idlewatcher-daemon`, Konfig:
`/etc/idlewatcher/idlewatcher.conf` → `idle=300`, `extended=900`,
`deadzone=25`). Idle wird über `/dev/input` (Eingabe-Events) erkannt.

**Idle-Hook** (`/etc/idlewatcher/idle.d/01idle-hooks`) liest
`system.batterysaver.mode` (z. B. `dim`) und führt aus:

- `dim` → `knulli-brightness dim` + optional Mute + optional **aggressiv**:
  pausiert alle Prozesse mit `nice == -4` (`kill -STOP`) und pausiert den
  Launcher.
- `dispoff` → `knulli-brightness dispoff` (+ optional Mute, aggressiv)
- `suspend` → `knulli-suspend`
- `shutdown` → `knulli-shutdown -s`

**Extended-Hook** (`/etc/idlewatcher/extended.d/01extended-hooks`) liest
`system.batterysaver.extendedmode` (z. B. `suspend`):

- `suspend` → `knulli-suspend`
- `shutdown` → `knulli-shutdown -s`
- `none` → nichts

Beide Hooks prüfen vor der Ausführung, ob unter `/var/run/battery-saver/`
eine `*.pause`-Datei existiert → wenn ja, wird die Aktion komplett übersprungen.
Diese Datei unterdrückt **beide** Stufen.

Einstellungen liegen in `/userdata/system/knulli.conf` (key=value), lesbar/
schreibbar über `knulli-settings-get` / `knulli-settings-set`. Die Hooks
lesen die Einstellungen **bei jedem Trigger** (live) — eine Änderung wirkt
also sofort beim nächsten Idle/Extended-Trigger.

**Wichtig:** Das Tool wird vom Launcher mit `nice -n -4 pygame <rom>`
gestartet → View- und Watcher-Prozess haben `nice == -4` und sind damit
Ziel der aggressiven Pause beim DIM.

### Lösung (zwei Teile)

1. **Suspend unterdrücken (Extended-Stage):** Die View setzt
   `system.batterysaver.extendedmode` während der Laufzeit auf `none` und
   stellt den ursprünglichen Wert beim Beenden wiederher (Context-Manager
   `suspend_guard()` in `access_view.py`). Der Extended-Hook tut bei `none`
   nichts → kein `knulli-suspend`. Die Idle-Stage (`dim`) ist unbeeinflusst,
   weil sie einen anderen Schlüssel (`system.batterysaver.mode`) liest.
2. **Tool läuft bei DIM weiter (keine aggressive Pause):** Die aggressive
   Pause pausiert exakt Prozesse mit `nice == -4`. Die View setzt ihren eigenen
   Nice-Wert beim Start — **vor** dem Watcher-Start, damit der Kind-Prozess
   den neuen Wert erbt — auf `0` (`setpriority(PRIO_PROCESS, getpid(), 0)`
   über `ctypes`). Watcher und View werden daher nicht pausiert.

**Alternativen (abgelehnt):**

- `*.pause`-Datei in `/var/run/battery-saver/`: würde auch DIM unterdrücken
  (Display bleibt hell) → widerspricht „DIM ist erlaubt“.
- `system.batterysaver.aggressive=0` setzen: systemweit, beeinflusst alle
  Spiele → zu invasiv.

### Randfälle & Fehlermodi

| Fall | Verhalten |
|---|---|
| Normales Beenden (Taste / QUIT) | Restore auf Originalwert |
| SIGTERM / SIGINT | Handler → normaler Exit → Restore |
| SIGKILL / Crash | Watcher-Fallback stellt die Einstellung wiederher (~5 s, nächster Takt) |
| Reboot während der Laufzeit | `extendedmode=none` bleibt in `knulli.conf` → manuell zurücksetzen |
| `knulli-settings-get/set` nicht verfügbar (andere Firmware) | Warnung; Tool läuft weiter ohne Guard (wie bisher) |
| Originalwert war bereits `none` | Restore ist No-Op |
| `--shot`-Modus | Kein Guard, kein Re-Nice (kurzer Testlauf) |
| User ändert Einstellung während der Laufzeit | Beim Beenden wird der Wert vom Startzeitpunkt wiederhergestellt |

### Akzeptanzkriterien (Test auf dem Knulli)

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

## Dateistruktur

```
access-watch/
├── access_watch.py           # Watcher (SSH/SMB/Datei-Monitor), schreibt /tmp/hermes_access.log
├── access_view.py            # Pygame-View (liest Status-Datei, startet Watcher)
├── access-view.pygame        # Launcher (runpy) – wird vom Knulli-Menü ausgeführt
├── images/
│   └── access-view.png       # Thumbnail im Menü (640×480)
├── docs/
│   ├── architecture.md       # Architektur und Datenfluss im Detail
│   ├── installation.md       # Installation & Deployment auf dem Knulli
│   └── reference.md          # Datei-Referenz, Konfiguration, Statusformat
├── README.md
└── .gitignore
```

## Schneller Start (Installation)

Siehe [`docs/installation.md`](docs/installation.md) für die Schritt-für-Schritt-Anleitung.

## Weitere Dokumentation

- [Architecture](docs/architecture.md) — Komponenten, Datenfluss, Lifecycle.
- [Installation](docs/installation.md) — Deployment auf dem Knulli.
- [Reference](docs/reference.md) — Konfiguration, Statusformat, Farben, Troubleshooting.
