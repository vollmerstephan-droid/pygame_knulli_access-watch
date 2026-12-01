# Installation & Deployment auf dem Knulli

Dieses Dokument beschreibt, wie das Projekt auf dem Anbernic RG40XXV
(Knulli) installiert und gestartet wird.

## Zielgerät

| Eigenschaft | Wert |
|---|---|
| Modell | Anbernic RG40XXV („Knulli“) |
| OS | Linux, aarch64 (Knulli-Build) |
| Emulator-Shell | EmulationStation |
| Auflösung | 640×480 |
| Python | 3.12.8 |
| Pygame | 2.5.2 (SDL 2.32.8) |

## Zugriff auf das Gerät

### SSH

- Benutzer: `root`
- Authentifizierung: **Passwort** (key-basierte Auth funktioniert nicht →
  `Permission denied (publickey,password)`).
- Empfohlener Weg ohne `sshpass`: `SSH_ASKPASS`.
  ```bash
  # /tmp/askpass.sh  enthält:  echo "<PASSWORD>"
  export SSH_ASKPASS=/tmp/askpass.sh SSH_ASKPASS_REQUIRE=force DISPLAY=:0
  ssh -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null root@192.168.178.133
  ```
- `sshpass` ist auf dem Gerät nicht installiert.

### SMB

- Share: `//127.0.0.1/share` → mountet `/userdata`.
- Erfordert `root` (`valid users = root`, `guest ok = no`); anonyme Anmeldung
  schlägt mit `NT_STATUS_ACCESS_DENIED` fehl.
  ```bash
  smbclient //127.0.0.1/share -U root%<PASSWORD>
  ```

### Hinweis: Gerät schläft aus

Das Gerät geht nach Inaktivität in den Sleep. SSH/SCP-Verbindungen scheitern
dann mit `Connection timed out`. Lösung: Gerät manuell wach machen (Power-
Taste / Touch) und neu verbinden.

## Installation

### 1. Verzeichnisse anlegen

```bash
mkdir -p /userdata/tools
mkdir -p /userdata/roms/pygame/access-view
mkdir -p /userdata/roms/pygame/images
```

### 2. Dateien übertragen

| Lokale Datei | Ziel auf dem Gerät |
|---|---|
| `access_watch.py` | `/userdata/tools/access_watch.py` |
| `access_view.py` | `/userdata/tools/access_view.py` |
| `access-view.pygame` | `/userdata/roms/pygame/access-view/access-view.pygame` |
| `images/access-view.png` | `/userdata/roms/pygame/images/access-view.png` |

Beispiel (SCP):
```bash
scp access_watch.py     root@192.168.178.133:/userdata/tools/
scp access_view.py      root@192.168.178.133:/userdata/tools/
scp access-view.pygame  root@192.168.178.133:/userdata/roms/pygame/access-view/
scp images/access-view.png root@192.168.178.133:/userdata/roms/pygame/images/
```

### 3. `gamelist.xml` ergänzen

Die Datei `/userdata/roms/pygame/gamelist.xml` muss einen `<game>`-Eintrag für
die App enthalten:

```xml
<game>
    <path>./access-view/access-view.pygame</path>
    <name>Access Watch</name>
    <image>./images/access-view.png</image>
</game>
```

> Der `<path>`-Wert ist relativ zur `/userdata/roms/pygame/`-Verzeichnis.
> Das `<image>`-Pfad führt auf das Thumbnail.

### 4. Syntax-Prüfung (optional, empfohlen)

```bash
python3 -m py_compile /userdata/tools/access_watch.py
python3 -m py_compile /userdata/tools/access_view.py
```

### 5. Starten

Im EmulationStation-Menü unter „Pygame“ den Eintrag **„Access Watch“** auswählen.

## Wie das Menü die App aufruft

Laut `/etc/emulationstation/es_systems.cfg` (Pygame-System):

```xml
<path>/userdata/roms/pygame</path>
<extension>.pygame</extension>
<command>emulatorlauncher %CONTROLLERSCONFIG% -system %SYSTEM% -rom %ROM% -gameinfoxml %GAMEINFOXML% -systemname %SYSTEMNAME%</command>
```

Der ConfigGenerator für Pygame setzt:
- `commandArray = ["pygame", rom]`
- `executionDirectory = <Elterverzeichnis der .pygame-Datei>`

Das bedeutet:
- `/usr/bin/pygame` ist ein Symbolink auf `python`.
- Die App wird also als `pygame /userdata/roms/pygame/access-view/access-view.pygame` gestartet, mit Arbeitsverzeichnis `/userdata/roms/pygame/access-view`.
- `access-view.pygame` ist ein Python-Skript, das `access_view.py` via `runpy` ausführt.

## Laufzeit-Verhalten

- **Beim Öffnen** startet die View den Watcher. Der Watcher führt sofort eine
  Baseline-Scan und beginnt mit dem Erfassen von SSH/SMB/Datei-Änderungen.
- **Status-Datei:** `/tmp/hermes_access.log` (wird vom Watcher überschrieben).
- **Beim Schließen** (Taste / Controller-Button) beendet die View den Watcher.
- **Kein Watcher läuft**, wenn die View nicht offen ist.

## Wiederherstellung / Troubleshooting

| Problem | Lösung |
|---|---|
| EmulationStation-Launcher in `T` (gestoppt) nach Display-Konflikt | `kill -9 <launcher-pid>` → Wrapper (`emulationstation-standalone`) startet ihn automatisch neu und scannt das Menü erneut. |
| Gerät schläft aus | Power-Taste drücken, neu verbinden. |
| `--shot`-Modus für Screenshots | `python3 /userdata/tools/access_view.py --shot /tmp/shot.png` (startet + beendet den Watcher innerhalb der selben Laufzeit). |
