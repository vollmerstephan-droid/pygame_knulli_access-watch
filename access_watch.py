#!/usr/bin/env python3
"""
Network Access Watch - local watcher for the Anbernic RG40XXV.

Captures locally (without network polling) and continuously writes the
status file /tmp/hermes_access.log:

  * active SSH connections   (port 22)  via `ss`
  * active SMB sessions              via `smbstatus`
  * recently changed files in /userdata  (mtime polling)

The view (access_view.py) reads only this file.

Status file format:
    STATUS=BOTH
    SSH_COUNT=1
    SMB_COUNT=0
    LAST_UPDATE=2026-12-01T12:28:42
    ---
    2026-12-01T12:28:42 | ssh | new 192.168.178.61
    2026-12-01T12:29:12 | file | modified /userdata/roms/pygame/foo.pygame

Start:  python3 /userdata/tools/access_watch.py
"""

import os
import subprocess
import time
from collections import deque
from datetime import datetime

# --- Configuration -------------------------------------------------------
STATUS_FILE     = "/tmp/hermes_access.log"
USERDATA_DIR    = "/userdata"
SSH_PORT        = 22
TICK_SECONDS    = 5        # base tick for SSH/SMB + status writing
FILE_SCAN_EVERY = 6        # file scan every 6 ticks (~30 s)
EVENT_LIMIT     = 100      # ring buffer size for events


def now_iso():
    return datetime.now().strftime("%Y-%m-%dT%H:%M:%S")


def run(cmd, timeout=10):
    """Runs a command and returns the (stripped) stdout."""
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return p.stdout
    except Exception:
        return ""


def extract_ip(addr):
    """Extracts the IP from 'ip:port' (IPv4) or '[ipv6]:port'."""
    if addr.startswith("["):
        return addr.split("]")[0].lstrip("[")
    if ":" in addr:
        return addr.rsplit(":", 1)[0]
    return addr


def get_ssh_connections():
    """Set of current SSH connections (port 22), key = peer address."""
    out = run(["ss", "-tan", "state", "established",
               "( sport = :%d or dport = :%d )" % (SSH_PORT, SSH_PORT)])
    conns = set()
    for line in out.splitlines():
        parts = line.split()
        if len(parts) < 4 or not parts[0].isdigit():
            continue  # header line or incomplete
        conns.add(parts[-1])  # peer = last field
    return conns


def get_smb_clients():
    """Set of current SMB client addresses (from the service section of smbstatus)."""
    out = run(["smbstatus"])
    clients = set()
    in_service = False
    seen_dashes = False
    for line in out.splitlines():
        stripped = line.strip()
        if stripped.startswith("Service"):
            in_service = True
            seen_dashes = False
            continue
        if in_service:
            if stripped.startswith("-"):
                seen_dashes = True
                continue
            if not stripped:
                if seen_dashes:
                    in_service = False
                continue
            parts = stripped.split()
            if len(parts) >= 3:
                clients.add(parts[2])  # Machine = 3rd field
    return clients


def scan_files():
    """Returns {path: mtime} for all files under /userdata."""
    out = run(["find", USERDATA_DIR, "-type", "f", "-printf", "%T@ %p\n"], timeout=30)
    result = {}
    for line in out.splitlines():
        if " " not in line:
            continue
        mtime_str, path = line.split(" ", 1)
        try:
            result[path] = float(mtime_str)
        except ValueError:
            continue
    return result


class Watcher:
    def __init__(self):
        self.ssh_conns = set()
        self.smb_clients = set()
        self.file_mtime = {}
        self.primed = False
        self.events = deque(maxlen=EVENT_LIMIT)

    def _add_event(self, etype, detail):
        self.events.append((now_iso(), etype, detail))

    def update_ssh(self):
        current = get_ssh_connections()
        if self.primed:
            for peer in current - self.ssh_conns:
                self._add_event("ssh", "new %s" % extract_ip(peer))
            for peer in self.ssh_conns - current:
                self._add_event("ssh", "closed %s" % extract_ip(peer))
        self.ssh_conns = current

    def update_smb(self):
        current = get_smb_clients()
        if self.primed:
            for c in current - self.smb_clients:
                self._add_event("smb", "new %s" % c)
            for c in self.smb_clients - current:
                self._add_event("smb", "closed %s" % c)
        self.smb_clients = current

    def update_files(self):
        current = scan_files()
        if self.primed:
            for path, mtime in current.items():
                old = self.file_mtime.get(path)
                if old is None:
                    self._add_event("file", "new %s" % path)
                elif old != mtime:
                    self._add_event("file", "modified %s" % path)
        self.file_mtime = current

    def status(self):
        ssh = len(self.ssh_conns) > 0
        smb = len(self.smb_clients) > 0
        if ssh and smb:
            s = "BOTH"
        elif ssh:
            s = "SSH"
        elif smb:
            s = "SMB"
        else:
            s = "IDLE"
        return s, len(self.ssh_conns), len(self.smb_clients)

    def write_status(self):
        s, ssh_count, smb_count = self.status()
        lines = [
            "STATUS=%s" % s,
            "SSH_COUNT=%d" % ssh_count,
            "SMB_COUNT=%d" % smb_count,
            "LAST_UPDATE=%s" % now_iso(),
            "---",
        ]
        for ts, etype, detail in self.events:
            lines.append("%s | %s | %s" % (ts, etype, detail))
        try:
            tmp = STATUS_FILE + ".tmp"
            with open(tmp, "w") as f:
                f.write("\n".join(lines) + "\n")
            os.replace(tmp, STATUS_FILE)
        except Exception as e:
            print("Error writing %s: %s" % (STATUS_FILE, e))


def _set_setting(key, value):
    """Sets a Knulli setting via knulli-settings-set (best-effort)."""
    try:
        subprocess.run(["knulli-settings-set", key, value],
                       capture_output=True, text=True, timeout=5)
        return True
    except Exception as e:
        print("[access_watch] Failed to set setting: %s" % e)
        return False


def _parent_alive(pid):
    """Returns True if the process with the given PID is still alive."""
    try:
        os.kill(int(pid), 0)
    except ValueError:
        return False
    except ProcessLookupError:
        return False
    except OSError:
        # Exists, but no permission -> treat as alive
        return True
    return True


def main():
    # If the watcher was started as a child of the view, it exits when the
    # view dies (view-only: the watcher only runs while the view is open).
    parent_pid = os.environ.get("ACCESS_WATCH_PARENT_PID")
    original_extendedmode = os.environ.get("ACCESS_WATCH_EXTENDEDMODE_ORIGINAL")
    w = Watcher()
    tick = 0
    print("[access_watch] started, status file: %s" % STATUS_FILE)
    while True:
        if parent_pid is not None and not _parent_alive(parent_pid):
            print("[access_watch] View closed, watcher exiting.")
            if original_extendedmode:
                # Fallback for crash / kill: the view restores the setting
                # on clean exit (suspend_guard). If the view crashed or was
                # SIGKILLed, this does it.
                _set_setting("system.batterysaver.extendedmode", original_extendedmode)
            break
        tick += 1
        w.update_ssh()
        w.update_smb()
        if tick % FILE_SCAN_EVERY == 1:
            w.update_files()
        w.write_status()
        if not w.primed:
            w.primed = True  # baseline after the first scan
        time.sleep(TICK_SECONDS)


if __name__ == "__main__":
    main()
