"""Small helpers the monitor's panes and data sources share (no curses, no tmux): one copy here
instead of one per file, so a fix reaches all of them.
    tilde(path)     /home/you/x → ~/x
    human(bytes)    1536 → 2K · 5 GiB → 5.0G · None → ""
    start_of(pid)   when a process started (to tell a reused pid from the original) · None: gone
    starts(pids)    start_of for many (macOS: one ps)
    state_of(pid)   R, S, T (stopped)…
    signal_checked(pid, start, sig)   kill, only if pid is still the process that started then
    printable(text) control characters → ? (escape codes in names anyone can choose)
    ago(stamp)      seconds since the epoch → '5m', '3h', '2d', '4mo', '1y' · ago_text: '3h ago'
    quiet_env() · no_tty()   for a child that may start ssh: it cannot ask in the middle of a pane
    docker(*args)   `docker ARGS` that way, with a timeout · None: missing or no answer
    bat_lines(text, language, width)   coloured by bat · None without it
    editor_cmd()    your editor ($VISUAL / $EDITOR, else micro, nano, vi)
"""
import os
import subprocess
import time

HOME = os.path.expanduser("~")


def tilde(path):
    return "~" + path[len(HOME):] if path == HOME or path.startswith(HOME + "/") else path


def human(n):
    if n is None:
        return ""
    for unit in ("B", "K", "M", "G", "T"):
        if n < 1024 or unit == "T":
            return f"{n:.0f}{unit}" if unit in ("B", "K") else f"{n:.1f}{unit}"
        n /= 1024


def start_of(pid):
    """When a process started (/proc/PID/stat field 22, in ticks since boot; macOS: ps's start
    time) · None when gone."""
    try:
        with open(f"/proc/{pid}/stat", "rb") as f:
            stat = f.read().decode("utf-8", "replace")
        return int(stat[stat.rindex(")") + 2:].split()[19])
    except FileNotFoundError:
        if os.path.isdir("/proc/self"):
            return None                          # Linux: the process is gone
    except (OSError, ValueError, IndexError):
        return None
    # no /proc (macOS): ps's start time, to the second ("Tue Nov 4 10:12:33 2026")
    return starts([pid]).get(pid)


C_ENV = {**os.environ, "LC_ALL": "C"}           # ps's dates in English, whatever the language


def lstart(words):
    """ps's lstart ("Tue Nov  4 10:12:33 2026") the same way wherever it comes from (one space)."""
    return " ".join(words.split()) or None


def starts(pids):
    """{pid: start_of(pid)} for the ones still running · macOS: one ps for all of them."""
    pids = [int(p) for p in pids if p]
    if os.path.isdir("/proc/self"):
        return {p: s for p in pids for s in [start_of(p)] if s is not None}
    if not pids:
        return {}
    try:
        out = subprocess.run(["ps", "-o", "pid=,lstart=", "-p", ",".join(map(str, pids))], capture_output=True,
                             text=True, timeout=5, env=C_ENV, stdin=subprocess.DEVNULL).stdout
    except (subprocess.TimeoutExpired, OSError):
        return {}
    found = {}
    for line in out.splitlines():
        pid, _, when = line.strip().partition(" ")
        if pid.isdigit() and lstart(when):
            found[int(pid)] = lstart(when)
    return found


def state_of(pid):
    """R, S, T (stopped)… · macOS (no /proc): what ps says."""
    try:
        with open(f"/proc/{pid}/stat", "rb") as f:
            stat = f.read().decode("utf-8", "replace")
        return stat[stat.rindex(")") + 2:].split()[0]
    except (OSError, ValueError, IndexError):
        pass
    try:
        return subprocess.run(["ps", "-o", "state=", "-p", str(pid)], capture_output=True, text=True,
                              timeout=3, stdin=subprocess.DEVNULL).stdout.strip()[:1]
    except (subprocess.TimeoutExpired, OSError):
        return ""


def signal_checked(pid, start, sig):
    """Send sig to pid only while it is the process that started at `start` (start_of when its
    row was read: a pid is reused once its process ends, and a question may stay open a long
    time) · a stopped process (Ctrl+Z) also gets SIGCONT after a SIGTERM, or it would wait for
    something to resume it · → 'sent', 'gone' (ended or another process now: nothing sent) or
    'denied' (not yours)."""
    import signal
    if start is None or start_of(pid) != start:
        return "gone"
    try:
        os.kill(pid, sig)
        if sig == signal.SIGTERM and state_of(pid) in ("T", "t"):
            os.kill(pid, signal.SIGCONT)
    except ProcessLookupError:
        return "gone"
    except PermissionError:
        return "denied"
    return "sent"


_UNITS = ((86400 * 365, "y"), (86400 * 30, "mo"), (86400 * 7, "w"), (86400, "d"), (3600, "h"), (60, "m"))


def ago(stamp, now=None, seconds=False):
    """Seconds since the epoch → '5m', '3h', '2d', '4mo', '1y' (None → '') · under a minute:
    'now', or '45s' with seconds=True."""
    if stamp is None:
        return ""
    secs = max(0, int((time.time() if now is None else now) - stamp))
    for n, unit in _UNITS:
        if secs >= n:
            return f"{secs // n}{unit}"
    return f"{secs}s" if seconds else "now"


def ago_text(stamp, now=None):
    """'3h ago' · 'just now' (for sentences; ago() is for columns)."""
    a = ago(stamp, now)
    return "just now" if a == "now" else f"{a} ago" if a else ""


# C0, DEL and C1 (U+009B is a CSI on some terminals): what can move the cursor or set colours
_CONTROL = {**{c: "?" for c in range(32)}, **{c: "?" for c in range(127, 160)}}


def printable(text):
    """Text anyone can choose (a file name, a program's name or command line) as text that cannot
    move the cursor, hide text, set colours or add links: control characters → ? · plain text as it
    is (cheap: this runs for every row on every refresh)."""
    return text if text.isprintable() else text.translate(_CONTROL)


# ─── commands that may run ssh behind the scenes (docker with an ssh:// context) ───
def quiet_env(base=None):
    """The environment for a child that may start ssh by itself: ssh never shows a password
    window (SSH_ASKPASS_REQUIRE=never; no DISPLAY for an ssh older than 8.4, which would use
    askpass whenever DISPLAY is set and there is no terminal)."""
    env = dict(os.environ if base is None else base)
    env["SSH_ASKPASS_REQUIRE"] = "never"
    env.pop("DISPLAY", None)
    return env


def no_tty():
    """Popen / run keywords for such a child: no stdin, and a session of its own, so it has no
    controlling terminal and ssh cannot open /dev/tty to ask for a passphrase or a host key in
    the middle of the pane (it fails and says so instead) · a preexec_fn may be added."""
    return dict(stdin=subprocess.DEVNULL, start_new_session=True, env=quiet_env())


def docker(*args, cwd=None, timeout=10):
    """`docker ARGS` (CompletedProcess, text) without a terminal · None when docker is missing or
    gave no answer in time (then its whole process group goes: an ssh:// context's ssh too)."""
    import signal
    try:
        proc = subprocess.Popen(["docker", *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                errors="replace", cwd=cwd, **no_tty())
    except OSError:
        return None
    try:
        out, err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            proc.kill()
        proc.communicate()
        return None
    return subprocess.CompletedProcess(proc.args, proc.returncode, out, err)


# ─── files shown in a pane ───
_BAT = [None]           # bat's path, looked for once ('': not installed)


def bat_lines(text, language, width, style="numbers"):
    """text coloured by bat (or batcat), as lines · None when bat is not installed or fails
    (the caller shows it plain)."""
    import shutil
    if _BAT[0] is None:
        _BAT[0] = shutil.which("bat") or shutil.which("batcat") or ""
    bat = _BAT[0]
    if not bat:
        return None
    try:
        res = subprocess.run([bat, "--color=always", f"--style={style}", "--paging=never", f"--language={language}",
                              f"--terminal-width={max(20, width)}"], input=text, capture_output=True, text=True,
                             timeout=10, errors="replace")
    except (subprocess.TimeoutExpired, OSError):
        return None
    return res.stdout.splitlines() if res.returncode == 0 else None


def editor_cmd():
    """Your editor ($VISUAL / $EDITOR), else the first of micro, nano, vi that is installed."""
    import shutil
    for e in (os.environ.get("VISUAL"), os.environ.get("EDITOR"), "micro", "nano", "vi"):
        if e and e.strip() and shutil.which(e.split()[0]):          # (EDITOR=" ": no word to look for)
            return e
    return "vi"
