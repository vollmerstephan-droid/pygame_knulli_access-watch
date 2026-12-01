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
