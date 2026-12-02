#!/usr/bin/env bash
# ═══════════════════════════════════════════════════════════════
#  killport (zsh/functions.zsh): only a port number is taken; a yes stops what listens with
#  SIGTERM, SIGKILL only for a program that ignores it; a no leaves it running.
#  Its own listeners on free ports: nothing of yours is touched.   tests/shell/killport.sh
# ═══════════════════════════════════════════════════════════════
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
command -v zsh >/dev/null || { echo "– no zsh here: killport not tested"; exit 0; }
command -v python3 >/dev/null || { echo "– no python3 here: killport not tested"; exit 0; }
command -v fuser >/dev/null || command -v lsof >/dev/null \
  || { echo "– neither fuser nor lsof here: killport not tested"; exit 0; }
T=$(mktemp -d)
cleanup() {   # a listener a failed check left running
  local f
  for f in "$T"/*.pid; do [ -s "$f" ] && kill -9 "$(cat "$f")" 2>/dev/null; done
  rm -rf "$T"
}
trap cleanup EXIT
passed=0 failed=0
is() {   # is <what> <got> <want>
  if [ "$2" = "$3" ]; then passed=$((passed + 1)); else failed=$((failed + 1)); printf 'FAIL %s\n  got:  %s\n  want: %s\n' "$1" "$2" "$3"; fi
}
has() {  # has <what> <text> <part>
  case $2 in *"$3"*) passed=$((passed + 1)) ;; *) failed=$((failed + 1)); printf 'FAIL %s\n  in:   %s\n  want: …%s…\n' "$1" "$2" "$3" ;; esac
}

# listen <name> [stubborn]: a program on a free port (its pid in $T/<name>.pid once it listens),
# started in a subshell that ends: not a child of this script, so nothing is left as a zombie
# that kill -0 would still find · stubborn: SIGTERM ignored
listen() {
  ( python3 -c 'import os, signal, socket, sys, time
if sys.argv[2] == "stubborn": signal.signal(signal.SIGTERM, signal.SIG_IGN)
s = socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
s.bind(("127.0.0.1", 0)); s.listen(1)
open(sys.argv[1] + ".port", "w").write(str(s.getsockname()[1]))
open(sys.argv[1] + ".pid", "w").write(str(os.getpid()))
time.sleep(60)' "$T/$1" "${2:-polite}" >/dev/null 2>&1 & )
  for _ in $(seq 1 50); do [ -s "$T/$1.pid" ] && break; sleep 0.1; done
}
alive() { kill -0 "$(cat "$T/$1.pid")" 2>/dev/null && echo yes || echo no; }
# kp <answer y|n> <args…>: killport, with `read -q` answered (it wants a terminal)
kp() {
  local a=$1; shift
  KP_ANSWER=$a zsh -f -c 'source "$1/zsh/functions.zsh"; shift
             read() { [[ $KP_ANSWER == y ]] }
             killport "$@"; print "status=$?"' kp "$ROOT" "$@" 2>&1 </dev/null
}

# ─── only a port number ───
for bad in "" abc 0 65536 "80x" "-1"; do
  out=$(kp y "$bad")
  has "killport '$bad': the usage" "$out" "Usage: killport <port>"
  has "killport '$bad': fails" "$out" "status=1"
done

# ─── a program that ends on SIGTERM: no SIGKILL ───
listen polite
port=$(cat "$T/polite.port")
out=$(kp y "$port")
has "polite: freed" "$out" "✅ Port $port freed"
is "polite: no SIGKILL needed" "$(grep -c SIGKILL <<<"$out")" 0
is "polite: gone" "$(alive polite)" no

# ─── one that ignores SIGTERM: SIGKILL after it ───
listen stubborn stubborn
port=$(cat "$T/stubborn.port")
out=$(kp y "$port")
has "stubborn: SIGKILL after SIGTERM" "$out" "Still running after SIGTERM"
has "stubborn: freed" "$out" "✅ Port $port freed"
is "stubborn: gone" "$(alive stubborn)" no

# ─── a no: left running ───
listen kept
port=$(cat "$T/kept.port")
out=$(kp n "$port")
has "no: cancelled" "$out" "Cancelled"
is "no: still running" "$(alive kept)" yes

# ─── leading zeros: the same port ───
out=$(kp y "000$port")
has "0…port: freed as $port" "$out" "✅ Port $port freed"
is "0…port: gone" "$(alive kept)" no

# ─── a free port ───
has "free port: not in use" "$(kp y "$port")" "Port $port is not in use"

echo "$passed passed, $failed failed"
[ "$failed" = 0 ]
