# ═══════════════════════════════════════════════════════════════
#  How the panes of the `system` session talk to each other:
#  global tmux options (@docker-selected, @pkg-selected, @ports-query…) and
#  focusing a pane by its @label (switching tab if needed).
# ═══════════════════════════════════════════════════════════════

import ctypes
import os
import signal
import re
import shutil
import subprocess
import sys
import time


def tmux(*args):
    """A tmux command · a server that does not answer within 5 s counts as no answer (a stuck
    server must not freeze every pane)."""
    try:
        return subprocess.run(["tmux", *args], capture_output=True, text=True, timeout=5, stdin=subprocess.DEVNULL)
    except (subprocess.TimeoutExpired, OSError):
        return subprocess.CompletedProcess(["tmux", *args], 1, "", "tmux did not answer")


def client():
    """The client this program works for: in a popup, the one that opened it (@popup-client,
    noted by the binding); elsewhere the current one."""
    if os.environ.get("TMUX_IN_POPUP"):
        c = get("@popup-client")
        if c:
            return c
    return tmux("display", "-p", "#{client_name}").stdout.strip()


def get(option):
    return tmux("show", "-gqv", option).stdout.rstrip("\n")


def arg(value):
    """A value as one tmux argument: a trailing ';' would end the command there (/dir; → /dir)."""
    value = str(value)
    return value[:-1] + "\\;" if value.endswith(";") else value


def put(option, value):
    if value is None or value == "":
        tmux("set", "-gu", option)
    else:
        tmux("set", "-g", option, arg(value))


def publish(option, value):
    """put() for a master's selection, and in the same tmux call a wake (SIGUSR1) for the other
    panes of its tab: the detail panes follow at once instead of asking tmux every few tenths
    of a second."""
    pane = os.environ.get("TMUX_PANE", "")
    if not pane:
        return put(option, value)
    wake = f"kill -USR1 #{{P:#{{?#{{==:#{{pane_id}},{pane}}},,#{{@wake}} }}}} 2>/dev/null; :"
    if value is None or value == "":
        tmux("set", "-gu", option, ";", "run-shell", "-b", "-t", pane, wake)
    else:
        tmux("set", "-g", option, arg(value), ";", "run-shell", "-b", "-t", pane, wake)


def focus(label):
    """Select the pane whose @label is `label` in this session, switching tab if needed."""
    out = tmux("list-panes", "-s", "-F", "#{pane_id}\t#{window_id}\t#{@label}").stdout
    for line in out.splitlines():
        pane, window, lab = line.split("\t")
        if lab == label:
            tmux("select-window", "-t", window)
            tmux("select-pane", "-t", pane)
            return True
    return False


# tmux does not say when the pointer leaves a pane, so every pane of the session notes
# "the pointer is over me" in @pointer while the mouse moves on it (at most every 0.25 s).
# A list only selects the row the pointer rests on if the pointer is still its own.
_LABEL = None
_noted = 0.0


def my_label():
    global _LABEL
    if _LABEL is None:
        pane = os.environ.get("TMUX_PANE", "")
        _LABEL = tmux("display", "-p", "-t", pane, "#{@label}").stdout.strip() if pane else ""
    return _LABEL


def pointer_here(force=False):
    """Written only when it changes: setting any option makes tmux redraw every client."""
    global _noted
    now = time.monotonic()
    if (force or now - _noted >= 0.25) and my_label():
        _noted = now
        # one tmux call, the comparison inside it (not a get and then a put: two forks per row)
        label = my_label().replace("'", "")
        tmux("if", "-F", f"#{{!=:#{{@pointer}},{label}}}", f"set -g @pointer '{label}'")


def pointer_is_here():
    return bool(my_label()) and get("@pointer") == my_label()


def pane_state(option):
    """(is this pane's window zoomed, value of a global option) in one tmux call."""
    pane = os.environ.get("TMUX_PANE", "")
    fmt = "#{window_zoomed_flag}\t" + ("#{" + option + "}" if option else "")
    out = tmux("display", "-p", *(("-t", pane) if pane else ()), fmt).stdout.rstrip("\n")
    zoomed, _, value = out.partition("\t")
    return zoomed == "1", (value or None)


SEP = "\x1f"


def pane_view(*options):
    """(zoomed, visible, {option: value or None}) in one tmux call. Visible: someone is
    attached to this session, this pane's tab is the current one and no other pane is zoomed.
    Outside tmux (no answer) it counts as visible, so the pane still works."""
    pane = os.environ.get("TMUX_PANE", "")
    # fields split by the unit separator: a tab or newline inside a value (set by anyone) must not
    # shift every value after it
    fmt = SEP.join(["#{window_zoomed_flag}",
                    "#{&&:#{&&:#{window_active},#{session_attached}},#{||:#{?window_zoomed_flag,0,1},#{pane_active}}}"]
                    + ["#{" + o + "}" for o in options])
    out = tmux("display", "-p", *(("-t", pane) if pane else ()), fmt).stdout.rstrip("\n")
    if not out:
        return False, True, dict.fromkeys(options)
    # (a tmux before 3.6 prints the separator as the text \037)
    fields = out.split(SEP if SEP in out else "\\037", 1 + len(options))
    if len(fields) < 2:
        return False, True, dict.fromkeys(options)
    zoomed, visible, *values = fields
    values += [""] * (len(options) - len(values))
    return zoomed == "1", visible == "1", {o: (v or None) for o, v in zip(options, values)}


# Panes out of sight do no work (tmux/table.py, tmux/viewer.py, system/resources.sh): they
# note their pid in the pane option @wake, and tmux sends them SIGUSR1 when their tab comes
# into sight (the hooks in tmux/tmux.conf), so they refresh at once instead of polling.
def note_wake():
    pane = os.environ.get("TMUX_PANE", "")
    if pane:
        tmux("set", "-p", "-t", pane, "@wake", str(os.getpid()))


def forget_wake():
    pane = os.environ.get("TMUX_PANE", "")
    if pane:
        tmux("set", "-pu", "-t", pane, "@wake")


def toggle_zoom():
    pane = os.environ.get("TMUX_PANE", "")
    tmux("resize-pane", "-Z", *(("-t", pane) if pane else ()))


def free_select():
    """Put this pane in tmux copy mode: drag selects any text, only inside this pane;
    releasing copies it and the pane goes back to its program (see MouseDragEnd1Pane)."""
    pane = os.environ.get("TMUX_PANE", "")
    tmux("copy-mode", *(("-t", pane) if pane else ()))
    tmux("display-message", "drag over the text to copy it · q or Esc to leave")


# tmux/system/open.sh opens it with the desktop's browser of each system (Windows' one in
# WSL, `open` on macOS, xdg-open on Linux). TMUX_OPEN_URL replaces it (tests).
BROWSER = os.environ.get("TMUX_OPEN_URL") or os.path.join(os.path.dirname(os.path.realpath(__file__)), "system", "open.sh")


def open_url(url):
    """Open url in the Windows browser; False when that cannot be started."""
    try:
        subprocess.Popen([BROWSER, url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         stdin=subprocess.DEVNULL, start_new_session=True)
        return True
    except OSError:
        return False


def copy(text):
    """To tmux's buffer and the clipboard (OSC 52) · through stdin: as an argument tmux refuses
    more than ~16 KB and the system more than 128 KB · False when it did not work."""
    try:
        res = subprocess.run(["tmux", "load-buffer", "-w", "-"], input=text, text=True, capture_output=True,
                             timeout=10)
        ok = res.returncode == 0
    except (subprocess.TimeoutExpired, OSError):
        ok = False
    if sys.platform == "darwin" and shutil.which("pbcopy"):    # Terminal.app has no OSC 52: pbcopy too
        try:
            ok = subprocess.run(["pbcopy"], input=text, text=True, timeout=10).returncode == 0 or ok
        except (subprocess.TimeoutExpired, OSError):
            pass
    return ok


def session_for(path):
    """The session name for a folder (terminal.zsh open): its name (. and : become -), or
    parent-name when a session of that name already works in another folder."""
    def clean(n):
        return re.sub(r"\s+", "-", re.sub(r"[.:#;]", "-", n.strip())).lstrip("-") or "folder"   # as clean_name
    path = path.rstrip("/") or "/"
    name = clean(os.path.basename(path) or "root")
    res = tmux("display", "-p", "-t", f"={name}:", "#{session_path}")
    if res.returncode == 0 and os.path.realpath(res.stdout.strip() or "/") != os.path.realpath(path):
        name = clean(f"{os.path.basename(os.path.dirname(path)) or 'root'}-{os.path.basename(path)}")
    return name


try:                                    # looked up here: the child (after fork) only calls it
    _PRCTL = ctypes.CDLL(None, use_errno=True).prctl
except (OSError, AttributeError):       # macOS: no prctl
    _PRCTL = None


def die_with_parent():
    """preexec_fn for a long-running child (docker logs -f, docker stats): the kernel ends it when
    the thread that started it goes, however this pane's program goes (pane closed, tab rebuilt,
    killed) · start it from a thread that lives as long as the program."""
    if _PRCTL:
        _PRCTL(1, 15)                                            # PR_SET_PDEATHSIG, SIGTERM


def run_group(argv, timeout, **kw):
    """subprocess.run(argv, capture_output=True, text=True, …) in a process group of its own, and on
    timeout the whole group is killed, not only argv: a git fetch's ssh, an ssh's ProxyCommand would
    stay running otherwise · raises subprocess.TimeoutExpired like run()."""
    proc = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                            start_new_session=True, **kw)
    try:
        out, err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            proc.kill()
        proc.communicate()
        raise
    return subprocess.CompletedProcess(argv, proc.returncode, out, err)
