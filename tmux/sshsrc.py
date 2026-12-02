# ═══════════════════════════════════════════════════════════════
#  What the ssh tab knows (tmux/ssh_hosts.py, tmux/ssh_host.py, tmux/ssh_keys.py)
#
#  Hosts   every Host of ~/.ssh/config (and the files it Includes) that names one
#          host, plus the ones you reached by hand (ssh user@1.2.3.4) from your
#          shell history. ssh -G says how ssh would really connect to each.
#  Keys    the key pairs in ~/.ssh, which ones the ssh-agent holds, which hosts use them
#  Live    the ssh processes running now (sessions and tunnels), from ps
#  Nothing here logs in by itself, except asking a git host (GitHub, GitLab…)
#  which account a key belongs to: that is what `ssh -T git@github.com` is for.
# ═══════════════════════════════════════════════════════════════

import fnmatch
import getpass
import glob
import os
import sys
import re
import shlex
import socket
import subprocess
import time

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))     # also when run as a command
import tmuxlink  # noqa: E402  (run_group: timeouts end the whole process group)

HOME = os.path.expanduser("~")
SSH_DIR = os.path.join(HOME, ".ssh")
CONFIG = os.path.join(SSH_DIR, "config")
GIT_HOSTS = {"github.com": "GitHub", "gitlab.com": "GitLab", "bitbucket.org": "Bitbucket",
             "codeberg.org": "Codeberg", "ssh.dev.azure.com": "Azure DevOps", "gitea.com": "Gitea"}
HISTORY = [os.path.join(HOME, ".zsh_history"), os.path.join(HOME, ".bash_history")]
# ssh options that take a value (the destination is the first word that is neither)
ARG_OPTS = set("BbcDEeFIiJLlmOoPpQRSWw")
CLIENTS = ("ssh", "scp", "sftp", "rsync", "mosh", "sshfs")


from common import tilde  # noqa: E402  (shared copy, common.py)


def ssh_env():
    """The environment for ssh tools: the agent of this setup (~/.ssh/agent.sock, see
    zsh/platform/linux.zsh) when tmux started without SSH_AUTH_SOCK."""
    env = dict(os.environ)
    sock = env.get("SSH_AUTH_SOCK", "")
    if not (sock and os.path.exists(sock)) and os.path.exists(os.path.join(SSH_DIR, "agent.sock")):
        env["SSH_AUTH_SOCK"] = os.path.join(SSH_DIR, "agent.sock")
    return env


def agent_env():
    """{SSH_AUTH_SOCK: …} of the agent the panes see, for a popup or a session (they start with
    tmux's environment, which may name another agent or none) · {} without one."""
    sock = ssh_env().get("SSH_AUTH_SOCK")
    return {"SSH_AUTH_SOCK": sock} if sock else {}


def run(argv, timeout=10, env=None):
    """(returncode, stdout, stderr) · never a terminal: nothing can ask for a password here."""
    try:
        res = tmuxlink.run_group(argv, timeout, stdin=subprocess.DEVNULL, env=env or ssh_env(), errors="replace")
        return res.returncode, res.stdout, res.stderr
    except subprocess.TimeoutExpired:
        return 124, "", "no answer"
    except OSError as e:
        return 127, "", e.strerror or "cannot run"


# ─── ~/.ssh/config ───
def config_stamp():
    """Changes when ~/.ssh/config or a file it Includes changes."""
    blocks()
    return _blocks_cache[0][0]


# (stamp, blocks) as one tuple, replaced whole: the ssh -G threads read it while another thread may
# be writing it, and two separate stores could pair a new stamp with the old blocks
_blocks_cache = [(None, None)]


def blocks():
    """Every Host / Match block, in the order ssh reads them: {kind, patterns, file, line,
    end, first (the first block of its file)} · Include followed (up to 4 deep)."""
    stamp = []
    out = []

    def read(path, depth, within=()):
        """within: the blocks the Include sits in, outermost first, ("host", patterns) or
        ("match", condition): its file only counts for a host all of them take."""
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                lines = f.read().splitlines()
            stamp.append((path, os.path.getmtime(path)))
        except OSError:
            return
        # body: the block has a line of its own (an option, an Include): a top one without is left out
        cur = {"kind": "top", "patterns": [], "file": path, "line": 1, "end": 0, "first": True, "within": within,
               "body": False}
        out.append(cur)
        for n, raw in enumerate(lines, 1):
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            key, value = _kv(line)
            key = key.lower()
            if key in ("host", "match"):
                cur["end"] = n - 1
                cur = {"kind": key, "patterns": words(value) if key == "host" else [value], "file": path,
                       "line": n, "end": len(lines), "first": False, "within": within, "body": False}
                out.append(cur)
                continue
            cur["body"] = True
            if key == "include" and depth < 4:
                for pat in words(value):
                    pat = os.path.expanduser(pat)
                    pat = pat if os.path.isabs(pat) else os.path.join(SSH_DIR, pat)
                    folder = os.path.dirname(pat)       # a file added there changes the folder's time
                    stamp.append((folder, os.path.getmtime(folder) if os.path.isdir(folder) else 0))
                    inside = within + (((cur["kind"], cur["patterns"]),) if cur["kind"] != "top" else ())
                    for p in sorted(glob.glob(pat)):
                        read(p, depth + 1, inside)
        cur["end"] = len(lines)

    cached_stamp, cached = _blocks_cache[0]
    if cached_stamp is not None and cached_stamp == _restat(cached_stamp):
        return cached
    read(CONFIG, 0)
    _blocks_cache[0] = (tuple(stamp) or ((CONFIG, 0),), out)
    return out


def _restat(stamp):
    return tuple((p, os.path.getmtime(p) if os.path.exists(p) else 0) for p, _ in stamp)


def _kv(line):
    """'Key value', 'Key=value' or 'Key = value' → (key, the rest as written)."""
    m = re.match(r"([^\s=]+)(?:\s*=\s*|\s+)(.*)$", line)
    if not m:
        return line, ""
    return m[1], m[2].strip()


def words(value):
    """A config value as ssh splits it: "double quotes" keep spaces, a word starting with #
    starts a comment (Host web # prod → ['web'])."""
    out, cur, quoted, i = [], "", False, 0
    while i < len(value):
        c = value[i]
        if c == '"':
            quoted = not quoted
        elif c.isspace() and not quoted:
            if cur:
                out.append(cur)
                cur = ""
        elif c == "#" and not quoted and not cur:
            break
        else:
            cur += c
        i += 1
    if cur:
        out.append(cur)
    return out


def block_text(b):
    try:
        with open(b["file"], encoding="utf-8", errors="replace") as f:
            lines = f.read().splitlines()
    except OSError:
        return []
    chunk = lines[b["line"] - 1:b["end"]]
    while chunk and not chunk[-1].strip():
        chunk.pop()
    return chunk


def concrete_hosts():
    """[(alias, block)] of the Host lines that name a host (no * ? or !), first one wins."""
    seen, out = set(), []
    for b in blocks():
        if b["kind"] != "host":
            continue
        for p in b["patterns"]:
            if not any(c in p for c in "*?!") and p not in seen and within_ok(b, p):
                seen.add(p)
                out.append((p, b))
    return out


def matches(patterns, name):
    """ssh's rule: one pattern matches and no negated (!) one does."""
    hit = False
    for p in patterns:
        if p.startswith("!"):
            if fnmatch.fnmatchcase(name, p[1:]):
                return False
        elif fnmatch.fnmatchcase(name, p):
            hit = True
    return hit


def within_ok(b, host):
    """The Host blocks an Include of b sits in all take host (a Match one: maybe, ssh decides)."""
    return all(kind != "host" or matches(pats, host) for kind, pats in b.get("within") or ())


def within_text(b):
    """'Host a b › Match …' for the blocks an Include of b sits in."""
    return " › ".join(f"{'Host' if kind == 'host' else 'Match'} {' '.join(pats)}" for kind, pats in b.get("within") or ())


def applying(alias):
    """The blocks that apply to alias, in order (Match blocks: maybe, ssh decides)."""
    host = alias.rsplit("@", 1)[-1]
    out = []
    for b in blocks():
        if not within_ok(b, host):
            continue                             # Included inside a Host block this host does not match
        if b["kind"] == "top" and b["body"]:      # (read from blocks(): no file read per host)
            out.append(b)
        elif b["kind"] == "host" and matches(b["patterns"], host):
            out.append(b)
        elif b["kind"] == "match":
            out.append(b)
    return out


def block_options(b):
    """{option (lower case): its first value} written in a block (the Host / Match line itself
    left out) · ssh takes the first value it finds, within a block too."""
    out = {}
    for line in block_text(b):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        key, value = _kv(line)
        key = key.lower()
        if key not in ("host", "match") and key not in out:
            w = words(value)
            out[key] = " ".join(w) if key in ("proxycommand", "localcommand", "remotecommand") else (w[0] if w else "")
    return out


_names = [None, None]      # (config stamp, {alias: host name})


def host_names():
    """{alias: the HostName ssh connects to} for every Host of ~/.ssh/config that names one,
    without running ssh: the first HostName of the blocks that apply (Host * included, Match
    left out: only ssh can tell), %h expanded (HostName %h.corp.example) · read again when the
    config changes."""
    stamp = config_stamp()
    if _names[0] == stamp:
        return dict(_names[1])
    # the blocks that give a HostName, in order: those naming hosts one by one are looked up by
    # name, the rest (Host *, Host *.corp, the lines before any Host) tried in turn · not
    # applying() per host: every host against every block was ~0.4 s for 800 hosts
    exact, other = {}, []
    for n, b in enumerate(blocks()):
        if b["kind"] == "match" or not b["body"]:
            continue
        name = block_options(b).get("hostname")
        if not name:
            continue
        if b["kind"] == "host" and not any(c in p for p in b["patterns"] for c in "*?!"):
            for p in b["patterns"]:
                exact.setdefault(p, []).append((n, b, name))
        else:
            other.append((n, b, name))
    out = {}
    for alias, _ in concrete_hosts():
        host = alias.rsplit("@", 1)[-1]
        for _, b, name in sorted(exact.get(host, []) + other, key=lambda t: t[0]):
            if within_ok(b, host) and (b["kind"] == "top" or matches(b["patterns"], host)):
                out[alias] = re.sub(r"%(.)", lambda m: {"h": alias, "%": "%"}.get(m[1], m[0]), name)
                break
    _names[0], _names[1] = stamp, out
    return dict(out)


MULTI = {"identityfile", "localforward", "remoteforward", "dynamicforward", "certificatefile", "sendenv", "setenv"}


ERRORS = {}            # dest → why ssh -G failed (a typo in ~/.ssh/config: "Bad configuration option")


_resolved = {}          # (dest, extra) → (config stamp, when, answer)


def resolve(dest, extra=()):
    """How ssh would connect to dest (`ssh -G`, with the options of a command from your
    history: -p 2222 -i key): {option: value} (lists for repeatable ones) · kept a minute
    while the config does not change: ssh -G also runs your config's `Match exec` commands,
    and the panes ask every few seconds."""
    key, stamp = (dest, tuple(extra)), config_stamp()
    hit = _resolved.get(key)
    if not (hit and hit[0] == stamp and time.monotonic() - hit[1] < 60):
        hit = _resolved[key] = (stamp, time.monotonic(), _resolve(dest, extra))
    return {k: list(v) if isinstance(v, list) else v for k, v in hit[2].items()}   # (a copy: callers may change it)


def _resolve(dest, extra):
    rc, out, err = run(["ssh", "-G", *extra, dest], timeout=5)
    if rc:
        lines = [l.strip() for l in err.splitlines() if l.strip() and "Pseudo-terminal" not in l]
        ERRORS[dest] = lines[0] if lines else "ssh -G failed"
        return {}
    ERRORS.pop(dest, None)
    cfg = {}
    for line in out.splitlines():
        key, _, value = line.partition(" ")
        if key in MULTI:
            cfg.setdefault(key, []).append(value)
        else:
            cfg[key] = value
    return cfg


def expand_tokens(path, cfg):
    """IdentityFile's %h %r %u %d %l %n %p %% (ssh -G prints them as written)."""
    if "%" not in path:
        return path
    host = socket.gethostname()
    values = {"%": "%", "h": cfg.get("hostname", ""), "r": cfg.get("user", ""), "u": getpass.getuser(),
              "d": HOME, "l": host.split(".")[0], "L": host.split(".")[0], "n": cfg.get("host", cfg.get("hostname", "")),
              "p": cfg.get("port", "22")}
    return re.sub(r"%(.)", lambda m: values.get(m[1], m[0]), path)


def key_files(cfg):
    """The identity files of a resolved host that exist, as full paths."""
    out = []
    for p in cfg.get("identityfile", []):
        p = os.path.expanduser(expand_tokens(p, cfg))
        if os.path.exists(p) and p not in out:
            out.append(p)
    return out


CONN_OPTS = "pilJoF"      # the options of a command that change where / how ssh connects


def conn_args(parsed):
    """The connection options of a parsed command (-p 2222 -i key -J jump -o …) as argv."""
    out = []
    for letter in CONN_OPTS:
        for v in (parsed or {}).get("opts", {}).get(letter, []):
            out += [f"-{letter}", v]
    return out


def git_service(cfg):
    return GIT_HOSTS.get(cfg.get("hostname", "").lower(), "")


# ─── history and what runs now ───
WRAPPERS = {"sudo": "ugCDhpRrTt", "exec": "", "command": "", "time": "", "nohup": "", "env": "uSC"}
SFTP_ARGS = set("BbcDFiJloPRSs")


def parse_ssh(cmd):
    """An ssh-family command line → {prog, dest, opts: {letter: [values]}, flags, rest, fwd}
    ('ssh -NL 5432:localhost:5432 db' → dest 'db', flags {'N'}, fwd ['-L 5432:localhost:5432']) ·
    None when it is not one, or its destination is a shell variable ($h)."""
    try:
        w = shlex.split(cmd, comments=True)
    except ValueError:
        w = cmd.split()
    while w and (os.path.basename(w[0]) in WRAPPERS or re.match(r"^\w+=", w[0])):
        wrapper = os.path.basename(w[0])
        w = w[1:]
        takes = WRAPPERS.get(wrapper, "")
        while w and w[0].startswith("-") and wrapper in WRAPPERS:     # sudo -u x ssh … · env -u X …
            flag = w[0]
            w = w[1:]
            if len(flag) == 2 and flag[1] in takes and w:
                w = w[1:]
    if not w:
        return None
    prog = os.path.basename(w[0])
    if prog not in CLIENTS:
        return None
    opts, flags, fwd = {}, set(), []
    if prog == "ssh":
        i, dest_at = 1, None
        while i < len(w):
            word = w[i]
            if word == "--":
                i += 1
                break
            if not (word.startswith("-") and len(word) > 1):
                if dest_at is None:
                    dest_at = i                  # the host · options may still follow it
                    i += 1
                    continue
                break                            # the remote command starts here
            j = 1
            while j < len(word):                 # -fNL 8080:… : f and N are flags, L takes the rest
                ch = word[j]
                if ch in ARG_OPTS:
                    if j + 1 < len(word):
                        val = word[j + 1:]
                    else:
                        i += 1
                        val = w[i] if i < len(w) else ""
                    opts.setdefault(ch, []).append(val)
                    if ch in "LRD":
                        fwd.append(f"-{ch} {val}")
                    break
                flags.add(ch)
                j += 1
            i += 1
        if dest_at is None:
            if i >= len(w):
                return None
            dest_at, i = i, i + 1
        dest, rest = w[dest_at], w[i:]
        if dest.startswith("ssh://"):
            m = re.match(r"ssh://(?:([^@/]+)@)?(\[[^\]]+\]|[^:/]+)(?::(\d+))?", dest)
            if not m:
                return None
            dest = (f"{m[1]}@" if m[1] else "") + m[2].strip("[]")
            if m[3]:
                opts.setdefault("p", []).append(m[3])
    else:
        dest, rest, i = None, [], 1
        while i < len(w):
            word = w[i]
            if word == "--":
                break
            if word.startswith("-"):
                if prog in ("sftp", "scp") and len(word) == 2 and word[1] in SFTP_ARGS:
                    i += 1                       # -P 2222, -i key: the value is not a host
                i += 1
                continue
            if "://" not in word:
                m = re.match(r"^(?:[\w.\-]+@)?[\w.\-]+(?=:)", word)
                if m and not word.startswith("/"):
                    dest = m[0]
                    break
                if prog in ("sftp", "mosh"):
                    dest = word
                    break
            i += 1
        if not dest:
            return None
    if not dest or any(c in dest for c in "$`(){}'\"") or dest.startswith("-"):   # (quotes: a line shlex could not split)
        return None
    return {"prog": prog, "dest": dest, "opts": opts, "flags": flags, "rest": rest, "fwd": fwd}


def parse_command(cmd):
    """'ssh -p 2222 root@1.2.3.4 uptime' → ('ssh', 'root@1.2.3.4') · None when it is not an
    ssh-family command with a destination."""
    hit = parse_ssh(cmd)
    return (hit["prog"], hit["dest"]) if hit else None


def unmetafy(data):
    """zsh writes bytes ≥ 0x83 of its history as 0x83 followed by the byte xor 0x20."""
    if b"\x83" not in data:
        return data
    out, i = bytearray(), 0
    while i < len(data):
        b = data[i]
        if b == 0x83 and i + 1 < len(data):
            out.append(data[i + 1] ^ 0x20)
            i += 2
        else:
            out.append(b)
            i += 1
    return bytes(out)


_hist_cache = [None, None]   # [-, the merged list history() gave last]
_hist_files = {}   # history file → (inode, mtime, bytes read, the bytes just before, its entries, a bash #time waiting, a last unfinished line)
TAIL = 64                 # bytes checked again before reading on: an in-place rewrite changes them


def _parse_history(data, zsh, when=None):
    """(entries, the bash #time still waiting for its command) of a piece of a history file."""
    text = (unmetafy(data) if zsh else data).decode("utf-8", "replace")
    out = []
    for line in text.splitlines():
        m = re.match(r"^: (\d+):\d+;(.*)$", line)          # zsh: ": 1730000000:0;cmd"
        if m:
            when, line = int(m[1]), m[2]
        elif re.match(r"^#\d{9,11}$", line):             # bash: "#1730000000" before the command
            when = int(line[1:])
            continue
        if not any(c in line for c in CLIENTS) or len(line) > 500:
            when = None
            continue
        hit = parse_ssh(line)
        if hit:
            out.append((when, line, hit["prog"], hit["dest"], hit))
        when = None
    return out, when


def history():
    """[(time or None, command, prog, destination, parsed)] of the ssh-family commands in your
    shell history, oldest first (zsh's extended history and bash's HISTTIMEFORMAT have the times).
    Read incrementally: a shell only adds lines at the end, so only those are parsed; a file that
    got shorter or was replaced (zsh and bash rewrite it now and then) is read again whole."""
    changed = False
    for path in HISTORY:
        try:
            st = os.stat(path)
        except OSError:
            if _hist_files.pop(path, None) is not None:
                changed = True
            continue
        old = _hist_files.get(path)
        if old and old[0] == st.st_ino and old[1] == st.st_mtime_ns and old[2] == st.st_size:
            continue                                       # nothing new
        ino, _, done, tail, entries, when, _ = old or (None, 0, 0, b"", [], None, [])
        try:
            with open(path, "rb") as f:
                if ino == st.st_ino and 0 < done <= st.st_size:
                    f.seek(done - len(tail))
                    if f.read(len(tail)) != tail:          # rewritten in place: other bytes before
                        ino = None
                if ino != st.st_ino or st.st_size < done:  # rewritten or replaced: from the start
                    ino, done, tail, entries, when = st.st_ino, 0, b"", [], None
                    f.seek(0)
                data = f.read()
        except OSError:
            continue
        cut = data.rfind(b"\n") + 1
        zsh = path.endswith("zsh_history")
        new, when = _parse_history(data[:cut], zsh, when)
        # a last line still without its newline: shown now, kept once it is whole
        partial = _parse_history(data[cut:], zsh, when)[0] if cut < len(data) else []
        tail = (tail + data[:cut])[-TAIL:]
        fresh = not old or old[4] is not entries               # first read, or read again whole
        changed = changed or fresh or bool(new) or partial != old[6]
        _hist_files[path] = (ino, st.st_mtime_ns, done + cut, tail, entries + new, when, partial)
    if changed or _hist_cache[1] is None:
        out = [e for f in _hist_files.values() for e in f[4] + f[6]]
        out.sort(key=lambda h: h[0] or 0)                  # zsh and bash together, by time
        _hist_cache[1] = out
    return _hist_cache[1]


def host_of(dest):
    return dest.rsplit("@", 1)[-1]


GIT_SSH = ("git-upload-pack", "git-receive-pack", "git-upload-archive", "git-lfs-authenticate", "git-lfs-transfer")


def live():
    """{destination host: [(pid, kind, command, forwards)]} of the ssh processes running now ·
    kind: 'tunnel' (ssh -N: forwards only), 'session' (a shell, maybe with forwards) or
    'command' · git's own ssh, control commands and this pane's own checks are left out."""
    rc, out, _ = run(["ps", "-axo", "pid=,args="], timeout=5)
    found = {}
    for line in out.splitlines():
        pid, _, args = line.strip().partition(" ")
        args = args.strip()
        if not pid.isdigit() or not re.match(r"^(\S*/)?ssh(\s|$)", args):
            continue
        hit = parse_ssh(args)
        if not hit or hit["prog"] != "ssh":
            continue
        if hit["flags"] & {"G", "Q", "V"} or "O" in hit["opts"] or any(g in " ".join(hit["rest"]) for g in GIT_SSH):
            continue                             # ssh -G / -O check…: questions, not connections
        if "W" in hit["opts"]:
            continue                             # the ssh -W behind a ProxyJump: part of another session
        batch = any(o.lower().replace(" ", "") == "batchmode=yes" for o in hit["opts"].get("o", []))
        if batch and "N" not in hit["flags"]:
            continue                             # a login test or an account check (ssh_hosts.py)
        kind = "tunnel" if "N" in hit["flags"] else ("command" if hit["rest"] else "session")
        found.setdefault(host_of(hit["dest"]), []).append((int(pid), kind, args, hit["fwd"]))
    return found


# ─── reaching a host ───
def probe(host, port, timeout=3.0):
    """(milliseconds, '') when something answers on host:port · (None, why) otherwise."""
    start = time.monotonic()
    try:
        with socket.create_connection((host, int(port or 22)), timeout=timeout):
            return int((time.monotonic() - start) * 1000), ""
    except (socket.gaierror, ValueError):        # ValueError: a name idna refuses (too long, U+FFFD)
        return None, "unknown name"
    except socket.timeout:
        return None, "no answer"
    except ConnectionRefusedError:
        return None, "refused"
    except OSError as e:
        return None, (e.strerror or "unreachable").lower()


ACCOUNT = [re.compile(r"Hi ([\w.\-/]+)!"), re.compile(r"Welcome to GitLab, @([\w.\-]+)!"),
           re.compile(r"logged in as ([\w.\-]+)"), re.compile(r"Hi there, ([\w.\-]+)!"),
           re.compile(r"Hi ([\w.\-]+), You've successfully authenticated")]


def login_problem(err):
    """ssh's error → a short explanation."""
    e = err.lower()
    if "permission denied" in e:
        return "key not accepted"
    if "remote host identification has changed" in e:       # (it says "verification failed" too)
        return "HOST KEY CHANGED: check before trusting it"
    if "host key verification failed" in e:
        return "unknown host key: connect once in a terminal"
    if "could not resolve" in e:
        return "unknown name"
    if "timed out" in e or "no answer" in e:
        return "no answer"
    if "refused" in e:
        return "refused"
    if "passphrase" in e or "agent" in e:
        return "the key needs its passphrase: add it to the agent"
    lines = [l for l in err.strip().splitlines() if l.strip()]
    return lines[-1][:60] if lines else "failed"


# a check opens no forward of the config, runs no RemoteCommand, asks for no terminal
CHECK = ["-o", "BatchMode=yes", "-o", "ConnectTimeout=8", "-o", "RemoteCommand=none", "-o", "RequestTTY=no",
         "-o", "ClearAllForwardings=yes", "-o", "ControlMaster=no", "-o", "ControlPath=none",
         "-o", "PermitLocalCommand=no", "-o", "ForwardAgent=no", "-o", "ForwardX11=no"]   # (nor your LocalCommand)


def git_account(dest):
    """(account name, '') of the key a git host sees for dest · ('', why) when it says no."""
    rc, out, err = run(["ssh", "-T", "-l", "git", *CHECK, dest], timeout=15)
    text = out + err
    for rx in ACCOUNT:
        m = rx.search(text)
        if m:
            return m[1], ""
    if "Shell access is not supported" in text or "successfully authenticated" in text:
        return "authenticated", ""             # Azure DevOps and others: the key works, no name given
    return "", login_problem(text)


def test_login(dest):
    """('', '') when a login works without a password · ('', why) otherwise."""
    rc, out, err = run(["ssh", *CHECK, "-T", dest, "true"], timeout=15)
    return ("login ok", "") if rc == 0 else ("", login_problem(err))


def test_login_args(extra, dest):
    """test_login with the options of a command from your history (-p 2222…)."""
    rc, out, err = run(["ssh", *CHECK, *extra, "-T", dest, "true"], timeout=15)
    return ("login ok", "") if rc == 0 else ("", login_problem(err))


def known_host_target(cfg):
    """The name known_hosts keeps this host's key under (as ssh looks it up): HostKeyAlias as
    written (never with a port), else the HostName, as [name]:port when the port is not 22 ·
    '' when ssh -G gave nothing."""
    alias = cfg.get("hostkeyalias", "none")
    if alias != "none":
        return alias
    name, port = cfg.get("hostname", ""), cfg.get("port", "22")
    if not name:
        return ""
    return name if port == "22" else f"[{name}]:{port}"


def known_hosts_files(cfg, user_only=False):
    """The known_hosts files ssh reads for this host (UserKnownHostsFile, then the global ones),
    ~ and %d %u… expanded · user_only: only yours (the ones ssh-keygen -R may change)."""
    names = cfg.get("userknownhostsfile", "~/.ssh/known_hosts").split()
    if not user_only:
        names += cfg.get("globalknownhostsfile", "").split()
    return [os.path.expanduser(expand_tokens(f, cfg)) for f in names if f != "none"]


def forget_host_key(cfg):
    """ssh-keygen -R on each of your known_hosts files that has a key for this host (a hashed
    file too; ssh-keygen keeps the old file as FILE.old) · ([files changed], problem or '')."""
    target = known_host_target(cfg)
    if not target:
        return [], "ssh -G did not say which host this is"
    changed = []
    for f in known_hosts_files(cfg, user_only=True):
        if not os.path.exists(f):
            continue
        rc, out, _ = run(["ssh-keygen", "-F", target, "-f", f], timeout=5)
        if rc or not out.strip():
            continue
        rc, out, err = run(["ssh-keygen", "-R", target, "-f", f], timeout=5)
        if rc:
            return changed, (err.strip().splitlines() or ["ssh-keygen -R failed"])[-1]
        changed.append(f)
    return changed, "" if changed else f"no key for {target} in your known_hosts"


def known_host(cfg):
    """The key type known_hosts has for this host ('ED25519'…) or ''."""
    target = known_host_target(cfg)
    if not target:
        return ""
    for f in known_hosts_files(cfg):
        if not os.path.exists(f):
            continue
        rc, out, _ = run(["ssh-keygen", "-F", target, "-f", f], timeout=5)
        for line in out.splitlines():
            if line and not line.startswith("#"):
                parts = line.split()
                if len(parts) >= 2:
                    return parts[1].replace("ssh-", "").replace("ecdsa-sha2-", "ecdsa-").upper()
    return ""


# ─── keys ───
_keys_cache = [None, None]


def keys():
    """[{path, pub, type, bits, fingerprint, comment, encrypted}] of the key pairs in ~/.ssh
    (read again only when a file there changes)."""
    out, seen = [], set()
    try:
        names = sorted(os.listdir(SSH_DIR))
    except OSError:
        return []
    stamp = []
    for n in names:                            # one that vanishes meanwhile (a socket) is just left out
        try:
            stamp.append((n, os.path.getmtime(os.path.join(SSH_DIR, n))))
        except OSError:
            pass
    stamp = tuple(stamp)
    if _keys_cache[0] == stamp:
        return _keys_cache[1]
    for name in names:
        if name.endswith(".pub") or name in ("config", "known_hosts", "authorized_keys"):
            continue
        k = key_entry(os.path.join(SSH_DIR, name))
        if k:
            seen.add(k["path"])
            out.append(k)
    _keys_cache[0], _keys_cache[1] = stamp, out
    return out


_key_files = {}


def key_entry(path):
    """{path, name, pub, type, bits, fingerprint, comment, encrypted} of one private key file ·
    None when it is not one (kept per file while it does not change)."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    pub = path + ".pub" if os.path.exists(path + ".pub") else ""
    stamp = (st.st_mtime, st.st_size, pub)
    hit = _key_files.get(path)
    if hit and hit[0] == stamp:
        return hit[1]
    entry = None
    if os.path.isfile(path):
        try:
            with open(path, "rb") as f:
                head = f.read(4096)
        except OSError:
            head = b""
        if b"PRIVATE KEY-----" in head[:80]:
            rc, text, _ = run(["ssh-keygen", "-lf", pub or path], timeout=5)
            m = re.match(r"(\d+) (\S+) (.*) \(([\w-]+)\)$", text.strip())    # ED25519-SK too
            bits, fp, comment, kind = (m.groups() if m else ("", "", "", "?"))
            entry = {"path": path, "name": tilde(path) if os.path.dirname(path) != SSH_DIR else os.path.basename(path),
                     "pub": pub, "type": kind, "bits": bits, "fingerprint": fp, "comment": comment,
                     "encrypted": is_encrypted(head)}
    _key_files[path] = (stamp, entry)
    return entry


def is_encrypted(head):
    """Does the private key need a passphrase? Old PEM keys say so in a header; OpenSSH's
    own format names its cipher inside the base64 body ('none' = no passphrase)."""
    if b"ENCRYPTED" in head:
        return True
    if b"BEGIN OPENSSH PRIVATE KEY" not in head:
        return False
    import base64
    body = b"".join(l.strip() for l in head.splitlines()[1:] if l.strip() and not l.startswith(b"-----"))
    try:
        raw = base64.b64decode(body[:200] + b"=" * (-len(body[:200]) % 4))
    except ValueError:
        return False
    magic = b"openssh-key-v1\0"
    if not raw.startswith(magic):
        return False
    n = int.from_bytes(raw[len(magic):len(magic) + 4], "big")
    return raw[len(magic) + 4:len(magic) + 4 + n] != b"none"


def agent_keys():
    """({fingerprint: (type, comment)} of the keys the agent holds, problem or '')."""
    rc, out, err = run(["ssh-add", "-l"], timeout=5)
    if rc == 2 or "could not open" in err.lower() or "error connecting" in err.lower():
        return {}, "no ssh-agent running"
    held = {}
    for line in out.splitlines():
        m = re.match(r"(\d+) (\S+) (.*) \(([\w-]+)\)$", line.strip())
        if m:
            held[m[2]] = (m[4], m[3])
    return held, ""
