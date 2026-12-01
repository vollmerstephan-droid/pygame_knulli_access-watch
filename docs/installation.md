# Installation & Deployment on the Knulli

This document describes how the project is installed and started on the
Anbernic RG40XXV (Knulli).

## Target device

| Property | Value |
|---|---|
| Model | Anbernic RG40XXV ("Knulli") |
| OS | Linux, aarch64 (Knulli build) |
| Emulator shell | EmulationStation |
| Resolution | 640×480 |
| Python | 3.12.8 |
| Pygame | 2.5.2 (SDL 2.32.8) |

## Device access

### SSH

- User: `root`
- Authentication: **password** (key-based auth does not work →
  `Permission denied (publickey,password)`).
- Recommended way without `sshpass`: `SSH_ASKPASS`.
  ```bash
  # /tmp/askpass.sh contains:  echo "<PASSWORD>"
  export SSH_ASKPASS=/tmp/askpass.sh SSH_ASKPASS_REQUIRE=force DISPLAY=:0
  ssh -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null root@192.168.178.133
  ```
- `sshpass` is not installed on the device.

### SMB

- Share: `//127.0.0.1/share` → mounts `/userdata`.
- Requires `root` (`valid users = root`, `guest ok = no`); anonymous login
  fails with `NT_STATUS_ACCESS_DENIED`.
  ```bash
  smbclient //127.0.0.1/share -U root%<PASSWORD>
  ```

### Note: the device goes to sleep

The device goes to sleep after inactivity. SSH/SCP connections then fail
with `Connection timed out`. Solution: wake the device manually (power
button / touch) and reconnect.

## Installation

### 1. Create directories

```bash
mkdir -p /userdata/tools
mkdir -p /userdata/roms/pygame/access-view
mkdir -p /userdata/roms/pygame/images
```

### 2. Transfer files

| Local file | Target on the device |
|---|---|
| `access_watch.py` | `/userdata/tools/access_watch.py` |
| `access_view.py` | `/userdata/tools/access_view.py` |
| `access-view.pygame` | `/userdata/roms/pygame/access-view/access-view.pygame` |
| `images/access-view.png` | `/userdata/roms/pygame/images/access-view.png` |

Example (SCP):
```bash
scp access_watch.py     root@192.168.178.133:/userdata/tools/
scp access_view.py      root@192.168.178.133:/userdata/tools/
scp access-view.pygame  root@192.168.178.133:/userdata/roms/pygame/access-view/
scp images/access-view.png root@192.168.178.133:/userdata/roms/pygame/images/
```

### 3. Add an entry to `gamelist.xml`

The file `/userdata/roms/pygame/gamelist.xml` must contain a `<game>` entry
for the app:

```xml
<game>
    <path>./access-view/access-view.pygame</path>
    <name>Network Access Watch</name>
    <image>./images/access-view.png</image>
</game>
```

> The `<path>` value is relative to the `/userdata/roms/pygame/` directory.
> The `<image>` path points to the thumbnail.

### 4. Syntax check (optional, recommended)

```bash
python3 -m py_compile /userdata/tools/access_watch.py
python3 -m py_compile /userdata/tools/access_view.py
```

### 5. Start

Select the entry **"Network Access Watch"** in the EmulationStation menu
under "Pygame".

## How the menu calls the app

According to `/etc/emulationstation/es_systems.cfg` (Pygame system):

```xml
<path>/userdata/roms/pygame</path>
<extension>.pygame</extension>
<command>emulatorlauncher %CONTROLLERSCONFIG% -system %SYSTEM% -rom %ROM% -gameinfoxml %GAMEINFOXML% -systemname %SYSTEMNAME%</command>
```

The Pygame ConfigGenerator sets:
- `commandArray = ["pygame", rom]`
- `executionDirectory = <parent directory of the .pygame file>`

This means:
- `/usr/bin/pygame` is a symbolic link to `python`.
- The app is therefore started as `pygame /userdata/roms/pygame/access-view/access-view.pygame`, with the working directory `/userdata/roms/pygame/access-view`.
- `access-view.pygame` is a Python script that runs `access_view.py` via `runpy`.

## Runtime behavior

- **On open** the view starts the watcher. The watcher immediately runs a
  baseline scan and starts capturing SSH/SMB/file changes.
- **Status file:** `/tmp/hermes_access.log` (overwritten by the watcher).
- **On close** (key / controller button) the view stops the watcher.
- **No watcher runs** when the view is not open.

## Recovery / troubleshooting

| Problem | Solution |
|---|---|
| EmulationStation launcher in `T` (stopped) after display conflict | `kill -9 <launcher-pid>` → the wrapper (`emulationstation-standalone`) restarts it automatically and re-scans the menu. |
| Device goes to sleep | Press the power button and reconnect. |
| `--shot` mode for screenshots | `python3 /userdata/tools/access_view.py --shot /tmp/shot.png` (starts + stops the watcher within the same run). |
