# ═══════════════════════════════════════════════════════════════
#  Makes container log lines readable (used by docker_logs.py)
#
#  parse(line, stamp=None) → (level, pretty line)
#                 level: "error" | "warning" | "info" | "debug" | None
#                 pretty: a coloured level badge, a short dim local time (docker's own
#                 timestamp when given) and the message first. Understands: JSON (Caddy / FrankenPHP, Monolog…),
#                 logfmt (time= level= msg=), Redis, PostgreSQL, RabbitMQ-style
#                 "[info]", Symfony "app.ERROR:" and plain text with a level word.
#                 HTTP access lines become "GET /path → 200 · 12 ms".
# ═══════════════════════════════════════════════════════════════

import datetime
import json
import re

from tui import ANSI, BLUE, DIM, GREEN, RED, RESET, SGR_CODE, SUB, TEXT, YELLOW, bg, fg

BADGE = {"error": bg("#f38ba8") + fg("#11111b") + "ERR ",
         "warning": bg("#f9e2af") + fg("#11111b") + "WARN",
         "info": fg("#89b4fa") + "INFO",
         "debug": DIM + "DBUG"}
LEVEL_WORDS = {"emergency": "error", "emerg": "error", "alert": "error", "critical": "error", "crit": "error",
               "fatal": "error", "panic": "error", "error": "error", "err": "error", "severe": "error",
               "warning": "warning", "warn": "warning",
               "notice": "info", "info": "info", "information": "info", "log": "info", "statement": "info",
               "detail": "info", "hint": "info", "context": "info",
               "debug": "debug", "trace": "debug", "verbose": "debug", "dbg": "debug"}
REDIS = re.compile(r"^\d+:[A-Z] (\d+ \w{3} \d{4} [\d:.]+) ([.\-*#]) (.*)$")
REDIS_LEVEL = {".": "debug", "-": "debug", "*": "info", "#": "warning"}
# (no @ before the user@db one: overlapping \S* runs took over a minute on "[1]a@a@a@…")
POSTGRES = re.compile(r"^(\d{4}-\d\d-\d\d [\d:.]+) \w+ \[\d+\][^\s@]* ?(?:[^\s@]*@\S* )?(\w+):\s+(.*)$")
BRACKET = re.compile(r"^(\d{4}-\d\d-\d\d[T ][\d:.]+(?:[+-]\d\d:?\d\d|Z)?)\s+\[(\w+)\]\s+(?:<[\d.]+>\s+)?(.*)$")
SYMFONY = re.compile(r"^\[([^\]]+)\]\s+([\w.-]+)\.([A-Z]+):\s+(.*)$")
LOGFMT_PAIR = re.compile(r'(\w[\w.]*)=("(?:[^"\\]|\\.)*"|\S+)')
LEADING_TIME = re.compile(r"^\[?(\d{4}[-/]\d\d[-/]\d\d[T ]\d\d:\d\d:\d\d(?:[.,]\d+)?(?:Z|[+-]\d\d:?\d\d| UTC)?)\]?\s*")
ISO_TZ = re.compile(r"^(\d{4}-\d\d-\d\d[T ]\d\d:\d\d:\d\d)(?:[.,]\d+)?(Z|[+-]\d\d:\d\d)$")
WORD_LEVEL = re.compile(r"\b(EMERGENCY|ALERT|CRITICAL|FATAL|PANIC|ERROR|ERR|WARNING|WARN|NOTICE|INFO|DEBUG|TRACE)\b",
                        re.I)


def short_time(value):
    """Epoch numbers or ISO-ish strings → HH:MM:SS (local time for epochs)."""
    if isinstance(value, (int, float)) or (isinstance(value, str) and re.fullmatch(r"\d{9,}(\.\d+)?", value)):
        v = float(value)
        while 1e11 < abs(v) < float("inf"):    # milliseconds, microseconds, nanoseconds (zerolog, zap)
            v /= 1000
        try:
            return datetime.datetime.fromtimestamp(v).strftime("%H:%M:%S")
        except (OverflowError, OSError, ValueError):     # NaN, before year 1 on some systems…
            return str(value)[:8]
    m = ISO_TZ.match(str(value))
    if m:                 # an exact moment (Z / +02:00, e.g. docker's own timestamps): show it in local time
        try:
            t = datetime.datetime.fromisoformat(m[1].replace(" ", "T") + ("+00:00" if m[2] == "Z" else m[2]))
            return t.astimezone().strftime("%H:%M:%S")
        except ValueError:
            pass
    m = re.search(r"(\d\d:\d\d:\d\d)", str(value))
    return m[1] if m else str(value)[:8]


def badge(lvl):
    return (BADGE.get(lvl, DIM + "    ") + RESET) if lvl else DIM + "    " + RESET


def status_colour(code):
    c = str(code)
    return RED if c.startswith("5") else YELLOW if c.startswith("4") else GREEN if c.startswith("2") else BLUE


def http_line(d):
    """Caddy access log → 'GET /path → 200 · 12 ms · 1.2K'."""
    req = d.get("request") or {}
    method, uri = req.get("method", ""), req.get("uri", "")
    status = d.get("status", "")
    dur = d.get("duration")
    if isinstance(dur, (int, float)):
        ms = f" · {dur * 1000:.0f} ms" if dur < 1 else f" · {dur:.1f} s"
    else:
        ms = ""
    size = f" · {d['size']}B" if d.get("size") else ""
    return f"{TEXT}{method} {uri}{RESET} {DIM}→{RESET} {status_colour(status)}{status}{RESET}{DIM}{ms}{size}{RESET}"


NUMERIC_LEVEL = [(50, "error"), (40, "warning"), (30, "info"), (20, "debug"), (0, "debug")]   # pino / bunyan


def json_level(d):
    """The level of a JSON line: level / lvl / severity / levelname / level_name / ECS log.level,
    a word or pino's and bunyan's numbers (10 trace … 60 fatal)."""
    log = d.get("log") if isinstance(d.get("log"), dict) else {}
    raw = next((d[k] for k in ("level", "lvl", "severity", "levelname", "level_name") if d.get(k) not in (None, "")),
               log.get("level", ""))
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        return next((name for floor, name in NUMERIC_LEVEL if raw >= floor), "debug")    # -1, NaN: lowest
    return LEVEL_WORDS.get(str(raw).lower())


def from_json(d, stamp=None):
    lvl = json_level(d)
    when = next((d[k] for k in ("ts", "time", "timestamp", "@timestamp", "datetime") if k in d), None)
    logger = d.get("logger") or d.get("channel") or d.get("name") or ""
    msg = d.get("msg") or d.get("message") or ""
    if str(logger).startswith("http.log.access") and isinstance(d.get("request"), dict):
        body, logger = http_line(d), "http"
    else:
        skip = {"level", "lvl", "severity", "level_name", "levelname", "ts", "time", "timestamp", "@timestamp",
                "datetime", "logger", "channel", "name", "msg", "message"}
        extra = []
        for k, v in d.items():
            if k in skip:
                continue
            if isinstance(v, (dict, list)):
                v = json.dumps(v, separators=(",", ":"))
            v = str(v)
            extra.append(f"{k}={v[:80] + '…' if len(v) > 80 else v}")
        body = f"{TEXT}{msg}{RESET}" + (f" {DIM}{' '.join(extra)}{RESET}" if extra else "")
    head = f"{DIM}{short_time(stamp or when)}{RESET} " if stamp or when is not None else ""
    log = f"{SUB}{logger}{RESET} " if logger else ""
    return lvl, f"{badge(lvl)} {head}{log}{body}"


def parse(line, stamp=None):
    """→ (level, pretty line). `stamp`: docker's own time for the line (`docker logs --timestamps`),
    shown in local time instead of whatever time the program wrote."""
    plain = ANSI.sub("", line).rstrip()
    s = plain.lstrip()
    if s.startswith("{") and s.endswith("}"):
        try:
            d = json.loads(s)
            if isinstance(d, dict):
                return from_json(d, stamp)
        except ValueError:
            pass
    m = REDIS.match(s)
    if m:
        lvl = REDIS_LEVEL.get(m[2])
        return lvl, f"{badge(lvl)} {DIM}{short_time(stamp or m[1])}{RESET} {TEXT}{m[3]}{RESET}"
    m = POSTGRES.match(s)
    if m:
        lvl = LEVEL_WORDS.get(m[2].lower(), "info")
        return lvl, f"{badge(lvl)} {DIM}{short_time(stamp or m[1])}{RESET} {TEXT}{m[3]}{RESET}"
    m = SYMFONY.match(s)
    if m:
        lvl = LEVEL_WORDS.get(m[3].lower())
        return lvl, f"{badge(lvl)} {DIM}{short_time(stamp or m[1])}{RESET} {SUB}{m[2]}{RESET} {TEXT}{m[4]}{RESET}"
    m = BRACKET.match(s)
    if m and m[2].lower() in LEVEL_WORDS:
        lvl = LEVEL_WORDS[m[2].lower()]
        return lvl, f"{badge(lvl)} {DIM}{short_time(stamp or m[1])}{RESET} {TEXT}{m[3]}{RESET}"
    if "level=" in s or "msg=" in s:                       # logfmt: only when the line is (mostly) pairs
        found = LOGFMT_PAIR.findall(s)
        pairs = dict((k, v.strip('"')) for k, v in found)
        covered = sum(len(k) + len(v) + 1 for k, v in found)
        if (pairs.get("msg") or pairs.get("level")) and covered >= 0.8 * len(s.replace(" ", "")):
            lvl = LEVEL_WORDS.get(pairs.get("level", "").lower())
            when = pairs.get("time") or pairs.get("ts")
            extra = " ".join(f"{k}={v}" for k, v in pairs.items() if k not in ("time", "ts", "level", "msg"))
            return lvl, (f"{badge(lvl)} " + (f"{DIM}{short_time(stamp or when)}{RESET} " if stamp or when else "")
                         + f"{TEXT}{pairs.get('msg', '')}{RESET}" + (f" {DIM}{extra}{RESET}" if extra else ""))
    # plain text: a leading timestamp goes dim, a level word gives the badge
    m = LEADING_TIME.match(s)
    when, rest = (m[1], s[m.end():]) if m else (None, s)
    w = WORD_LEVEL.search(rest[:60])
    lvl = LEVEL_WORDS.get(w[1].lower()) if w else None
    colour = RED if lvl == "error" else YELLOW if lvl == "warning" else TEXT
    return lvl, (f"{badge(lvl)} " + (f"{DIM}{short_time(stamp or when)}{RESET} " if stamp or when else "") + f"{colour}{rest}{RESET}")


MARK = bg("#f9e2af") + fg("#11111b")
SGR_RESETS = ("\x1b[0m", "\x1b[m")


def mark(line, terms):
    """Highlight every term (case-insensitive) in a coloured line, keeping its colours (and links) ·
    the text between codes is cut at the matches a slice at a time: a search lays out thousands of lines."""
    if not terms:
        return line
    plain = ANSI.sub("", line)
    # lower-cased one character at a time: some grow ("İ" → "i̇"), and positions must match plain
    low = plain.lower() if plain.isascii() else "".join(c if len(c.lower()) != 1 else c.lower() for c in plain)
    spans = []
    for t in terms:
        start = low.find(t) if t else -1
        while start >= 0:
            spans.append((start, start + len(t)))
            start = low.find(t, start + len(t))
    if not spans:
        return line
    spans.sort()
    merged = [list(spans[0])]
    for a, b in spans[1:]:
        if a <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    out, active, on, vis, pos, k = [], [], False, 0, 0, 0
    for m in [*ANSI.finditer(line), None]:
        end = m.start() if m else len(line)
        i, n = 0, end - pos
        while i < n:
            at = vis + i
            while k < len(merged) and merged[k][1] <= at:
                k += 1
            if k < len(merged) and merged[k][0] <= at:          # inside a match
                stop = min(n, merged[k][1] - vis)
                if not on:
                    out.append(MARK)
                    on = True
            else:
                stop = min(n, merged[k][0] - vis) if k < len(merged) else n
                if on:                                           # out of it: the line's own colours again
                    out.append(RESET + "".join(active))
                    on = False
            out.append(line[pos + i:pos + stop])
            i = stop
        vis += n
        if m is None:
            break
        g = m.group()
        if SGR_CODE.fullmatch(g):
            if g in SGR_RESETS:
                active = []
            else:
                active.append(g)
            if not on:                                           # inside a match its colours stay
                out.append(g)
        else:
            out.append(g)                                        # links and the rest: kept
        pos = m.end()
    if on:
        out.append(RESET)
    return "".join(out)
