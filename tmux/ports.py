#!/usr/bin/env python3
# ═══════════════════════════════════════════════════════════════
#  Ports pane of the `system` session (tmux/system.sh)
#  Listening TCP / UDP ports from `ss -tulpnH` (macOS: lsof), refreshed every 2 s.
#
#  Double-click a TCP port: open http://localhost:PORT in the Windows browser.
#  Right-click a port: open it in the browser
#  · copy localhost:PORT · stop / force kill its process (asks first)
#  · show the process (jumps to the Processes pane).
#  Without sudo, ss cannot tell which process owns ports of other users (root):
#  those rows show "?" and say how to deal with them.
# ═══════════════════════════════════════════════════════════════

import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import common
import tmuxlink
from table import Column, TableApp, run
from tui import BLUE, DIM, SUB, TEXT

ICON_WEB, ICON_COPY, ICON_STOP, ICON_KILL, ICON_PROC = ("\U000F059F", "\U000F018F", "\U000F04DB",
                                                        "\U000F0A7A", "\U000F0430")
ICON_DOCKER = "\U000F0868"


_docker = [float("-inf"), {}, False]       # when read, the answer, a read running


def docker_ports(on_new=None):
    """{(proto, host port): [(host ip, container name)]} of the published ports (they belong
    to docker-proxy: root, or Docker Desktop's backend) · kept 10 s, read in a thread (docker
    ps takes ~0.1 s, 2 s with a slow daemon: the pane never waits for it), so this returns what
    is known now and on_new() runs when a fresh answer differs."""
    if time.monotonic() - _docker[0] >= 10 and not _docker[2]:
        _docker[2] = True

        def work():
            try:
                found = _read_docker_ports()
                changed = found != _docker[1]
                _docker[0], _docker[1] = time.monotonic(), found
            finally:
                _docker[2] = False
            if changed and on_new:
                on_new()
        threading.Thread(target=work, daemon=True).start()
    return _docker[1]


def _read_docker_ports():
    res = common.docker("ps", "--format", "{{.Names}}|{{.Ports}}", timeout=2)    # no terminal: an ssh:// context
    out = res.stdout if res else ""
    found = {}
    for line in out.splitlines():
        name, _, ports = line.partition("|")
        # 0.0.0.0:8000-8002->8000-8002/tcp · [::]:53->53/udp · 127.0.0.2:8080->80/tcp
        for ip, a, b, proto in re.findall(r"(\[[^\]]*\]|[\d.]*):(\d+)(?:-(\d+))?->[\d-]+/(\w+)", ports):
            for port in range(int(a), int(b or a) + 1):
                found.setdefault((proto, port), []).append((ip.strip("[]"), name))
    return found


def container_for(dock, proto, addr, port):
    """The container that publishes this socket: the one on its exact IP, else on all of them."""
    owners = dock.get((proto, port), [])
    ip = addr.strip("[]").split("%")[0]
    exact = [n for i, n in owners if i == ip]
    # all IPs of the same family: a program of yours on [::1]:8080 is not the container on 0.0.0.0:8080
    v6 = ":" in ip
    anyip = [n for i, n in owners if i == "" or ip in ("*", "") or (i == "::" if v6 else i == "0.0.0.0")]
    return (exact or anyip or [None])[0]


from background import Background  # noqa: E402
from common import printable, signal_checked, starts  # noqa: E402  (shared copy, common.py)


PROC = re.compile(r'\("([^"]+)",pid=(\d+)')
def parse_ss(out):
    """`ss -tulpnH` → [(proto, "addr:port", pid or None, program or "?")]."""
    found = []
    for line in out.splitlines():
        parts = line.split(None, 6)
        if len(parts) < 5:
            continue
        # several processes can share the socket (nginx, gunicorn, php-fpm: the master and its
        # workers), in no set order: the lowest pid is the master, which stopping a worker would not stop
        ms = PROC.findall(parts[6]) if len(parts) > 6 else []
        m = min(ms, key=lambda x: int(x[1])) if ms else None
        found.append((parts[0], parts[4], (int(m[1]) if m else None), (printable(m[0]) if m else "?")))
    return found


def parse_lsof(out):
    """`lsof -nP -F pcPn` (one field per line: p pid, c command, P protocol, n name) → the same
    as parse_ss · UDP: only bound sockets, not connections (n with ->)."""
    found, pid, cmd, proto = [], None, "?", ""
    for line in out.splitlines():
        tag, val = line[:1], line[1:]
        if tag == "p":
            pid, cmd = (int(val) if val.isdigit() else None), "?"
        elif tag == "c":
            cmd = printable(val)
        elif tag == "P":
            proto = val.lower()
        elif tag == "n" and "->" not in val:
            found.append((proto, val, pid, cmd))
    return found


def sockets():
    """Listening sockets as (proto, "addr:port", pid or None, program or "?", start of the pid) ·
    Linux: ss · macOS: lsof (without sudo it sees your own programs only, like ss) · slow (lsof:
    seconds): Ports reads it in the background. The start is read now, with the row, so a stop
    asked later goes to this process only (common.signal_checked)."""
    if shutil.which("ss"):
        try:
            found = parse_ss(subprocess.run(["ss", "-tulpnH"], capture_output=True, text=True, timeout=5,
                                            stdin=subprocess.DEVNULL, errors="replace").stdout)
        except (subprocess.TimeoutExpired, OSError):
            found = []
    else:
        # two calls: lsof's TCP state filter would also drop every UDP socket
        found = []
        for sel in (["-iTCP", "-sTCP:LISTEN"], ["-iUDP"]):
            try:
                found += parse_lsof(subprocess.run(["lsof", "-nP", *sel, "-F", "pcPn"], capture_output=True,
                                                   text=True, timeout=8, stdin=subprocess.DEVNULL,
                                                   errors="replace").stdout)
            except (subprocess.TimeoutExpired, OSError):
                pass
    when = starts({pid for _, _, pid, _ in found if pid})
    return [(proto, local, pid, name, when.get(pid)) for proto, local, pid, name in found]


def where(addr):
    a = addr.split("%")[0].strip("[]")          # [fe80::1]%eth0 → fe80::1
    if a in ("0.0.0.0", "::", "*"):
        return "everyone"
    if a in ("127.0.0.1", "::1", "localhost") or a.startswith("127."):
        return "this machine"
    return a


class Ports(TableApp):
    icon = "\U000F0318"
    title = "Ports"
    noun = "listening"
    sort_key = "port"
    search_keys = ("port", "proto", "where", "addr", "pid", "name")
    columns = [Column("port", "PORT", 6, "r"),
               Column("proto", "PROTO", 5, optional=True),
               Column("where", "OPEN TO", 15, min=8),
               Column("pid", "PID", 7, "r", optional=True),
               Column("name", "PROCESS")]

    watch = ("@ports-query",)

    def __init__(self, screen):
        self.bg = Background(self.wake, fallback=lambda: None)
        super().__init__(screen)

    def fetch(self):
        # ss / lsof in the background (lsof takes seconds): the pane never waits for them
        found = self.bg.get(("reading",), sockets, self.interval - 0.5)
        if found is None:
            return self.all                          # the first answer is on its way (or failed: keep the last)
        dock = docker_ports(self.wake)
        rows, seen = [], set()
        for proto, local, pid, name, start in found:
            addr, _, port = local.rpartition(":")
            if not port.isdigit():
                continue
            container = container_for(dock, proto, addr, int(port))
            if container:
                name = f"docker:{container}"
            key = (proto, port, where(addr), pid)      # 127.0.0.53 and 127.0.0.54 are the same to you
            if key in seen:
                continue
            seen.add(key)
            # the pid is part of the id: two programs can listen on one port (SO_REUSEPORT)
            rows.append({"id": f"{proto}|{addr}|{port}|{pid}", "port": int(port), "proto": proto, "addr": addr,
                         "where": where(addr), "pid": pid, "name": name, "container": container,
                         "start": start})
        return rows

    def order(self, rows):
        # your own programs and containers first; system ports you cannot touch go to the bottom
        return sorted(rows, key=lambda r: r["pid"] is None and not r["container"])

    def row_colour(self, r):
        if r["container"]:
            return BLUE
        if r["pid"] is None:
            return DIM
        return TEXT if r["where"] == "everyone" else SUB

    def detail(self, r):
        if r["container"]:
            return (f"{TEXT}container {r['container']}{DIM} publishes {r['addr']}:{r['port']}"
                    f"  · http://localhost:{r['port']} · right-click → Show the container")
        if r["pid"] is None:
            return (f"{DIM}{r['proto']} {r['addr']}:{r['port']} · owned by another user (root):"
                    f" see it with  sudo {'ss -tulpn' if shutil.which('ss') else 'lsof -nP -i'} | grep :{r['port']}")
        url = f"  · http://localhost:{r['port']}" if r["proto"] == "tcp" else ""
        return f"{TEXT}{r['name']}{DIM} (pid {r['pid']}) on {r['addr']}:{r['port']}{url}"

    def menu_title(self, r):
        return f":{r['port']} · {r['name']}"

    def menu_items(self, r):
        has = r["pid"] is not None
        tcp = r["proto"] == "tcp"
        if r["container"]:
            c = r["container"]
            return [(f"{ICON_WEB}  Open http://localhost:{r['port']}", "o", lambda: self.browse(r)),
                    (f"{ICON_COPY}  Copy localhost:{r['port']}", "c", lambda: self.copy(f"localhost:{r['port']}")),
                    ("", "", None),
                    (f"{ICON_DOCKER}  Show the container", "p", lambda: self.show_container(c)),
                    (f"{ICON_STOP}  Stop the container…", "s", lambda: self.ask_stop_container(r))]
        return [(f"{ICON_WEB}  Open http://localhost:{r['port']}", "o", (lambda: self.browse(r)) if tcp else None),
                (f"{ICON_COPY}  Copy localhost:{r['port']}", "c", lambda: self.copy(f"localhost:{r['port']}")),
                ("", "", None),
                (f"{ICON_STOP}  Stop {r['name']} · SIGTERM…", "s", (lambda: self.ask_kill(r, signal.SIGTERM)) if has else None),
                (f"{ICON_KILL}  Force kill · SIGKILL…", "k", (lambda: self.ask_kill(r, signal.SIGKILL)) if has else None),
                (f"{ICON_PROC}  Show the process", "p", (lambda: self.show_proc(r)) if has else None)]

    def on_double(self, r, col, x):
        if r["proto"] == "tcp":
            self.browse(r)
        else:
            self.flash(f"udp :{r['port']} is not a web page · right-click for more", ok=False)

    def show_container(self, name):
        tmuxlink.put("@docker-focus", name)
        tmuxlink.focus("Containers")
        self.flash(f"{name} → docker tab")

    def on_delete(self, r):
        """A container's port: stop the container (its owner is Docker's proxy or backend, whose
        end would take every container with it) · else the program, when it is yours to stop."""
        if r["container"]:
            self.ask_stop_container(r)
        elif r["pid"] is not None:
            self.ask_kill(r, signal.SIGTERM)
        else:
            self.flash(f":{r['port']} belongs to another user (root): not stopped from here", ok=False)

    def ask_stop_container(self, r):
        c = r["container"]
        self.confirm(f"Stop the container {c}, which publishes :{r['port']}?",
                     lambda: self.in_background(r, "stopping", lambda: common.docker("stop", c, timeout=60),
                                                lambda res: self.flash(f"{c}: stopped" if res and res.returncode == 0
                                                                       else ((res.stderr or res.stdout).strip() if res
                                                                             else "docker: no answer in time"),
                                                                       bool(res and res.returncode == 0))), r)

    def ask_kill(self, r, sig):
        what = f"{r['name']} ({r['pid']}), which listens on :{r['port']}"
        q = (f"Force kill {what}? unsaved work is lost" if sig == signal.SIGKILL else f"Stop {what}?")
        self.confirm(q, lambda: self.kill(r, sig), r)

    def kill(self, r, sig):
        said = signal_checked(r["pid"], r.get("start"), sig)
        if said == "sent":
            self.flash(f"sent {sig.name} to {r['name']} ({r['pid']}) · port :{r['port']}")
        elif said == "gone":
            self.flash(f"{r['name']} ({r['pid']}) is not running any more: nothing sent")
        else:
            self.flash(f"not yours: run  sudo kill -{sig.name[3:]} {r['pid']}", ok=False)
        self.bg.forget()                             # read again at once: the port is likely closed
        self.reload()

    def browse(self, r):
        scheme = "https" if r["port"] in (443, 8443) else "http"
        url = f"{scheme}://localhost:{r['port']}"
        if tmuxlink.open_url(url):
            self.flash(f"opening {url} in the browser")
        else:
            self.flash(f"could not start {tmuxlink.BROWSER}", ok=False)


    def show_proc(self, r):
        self.send_query("@procs-query", f"pid={r['pid']}", "Processes")
        self.flash(f"{r['name']} → Processes pane")

    def on_tick(self):               # a filter sent from the Processes pane
        self.take_query("@ports-query")


if __name__ == "__main__":
    run(Ports)
