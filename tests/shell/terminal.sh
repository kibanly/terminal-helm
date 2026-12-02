#!/usr/bin/env bash
# ═══════════════════════════════════════════════════════════════
#  tmux/terminal.zsh (the `terminal` command) with session names that mean something to a
#  shell: a private tmux server in a temp folder and a stand-in for resurrect's save.sh, so
#  nothing of yours is touched.        tests/shell/terminal.sh
# ═══════════════════════════════════════════════════════════════
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
command -v tmux >/dev/null && command -v zsh >/dev/null || { echo "– no tmux or zsh here: terminal.zsh not tested"; exit 0; }
T=$(mktemp -d)
export HOME="$T/home" TMUX_TMPDIR="$T"; mkdir -p "$HOME"
unset TMUX TMUX_PANE
trap 'tmux -L term kill-server 2>/dev/null; rm -rf "$T"' EXIT
passed=0 failed=0
is() {   # is <what> <got> <want>
  if [ "$2" = "$3" ]; then passed=$((passed + 1)); else failed=$((failed + 1)); printf 'FAIL %s\n  got:  %s\n  want: %s\n' "$1" "$2" "$3"; fi
}
tm() { tmux -L term "$@"; }
until_() { local _; for _ in $(seq 1 50); do "$@" && return 0; sleep 0.1; done; return 1; }
asked()  { tm capture-pane -p -t "=$1:" 2>/dev/null | grep -q 'Close ALL'; }
closed() { ! tm has-session -t "=$1" 2>/dev/null; }
# resurrect's save.sh: notes that it ran, and whether it was told an empty save is meant
mkdir -p "$HOME/.tmux/plugins/tmux-resurrect/scripts"
printf '#!/bin/sh\necho "saved empty=${TERMINAL_SAVE_EMPTY:-}" >> "%s/saves"\n' "$T" > "$HOME/.tmux/plugins/tmux-resurrect/scripts/save.sh"
chmod +x "$HOME/.tmux/plugins/tmux-resurrect/scripts/save.sh"
echo "set -g exit-empty off" > "$T/tmux.conf"       # as tmux/tmux.conf: the server outlives its sessions

# ─── kill-all from inside a session whose name has a quote (and a #) ───
for name in "it's" "a#b"; do
  : > "$T/saves"
  tm -f "$T/tmux.conf" new-session -d -s "$name" -x 120 -y 30 sh || { echo "– tmux would not start: not tested"; exit 0; }
  tm new-session -d -s other sh
  tm send-keys -t "=$name:" "zsh '$ROOT/tmux/terminal.zsh' kill-all" Enter
  until_ asked "$name"
  tm send-keys -t "=$name:" y
  until_ closed "$name"
  is "kill-all inside \"$name\": that session closed too" "$(tm has-session -t "=$name" 2>/dev/null && echo open || echo closed)" closed
  is "kill-all inside \"$name\": the other one too" "$(tm has-session -t =other 2>/dev/null && echo open || echo closed)" closed
  until_ test -s "$T/saves"
  is "kill-all inside \"$name\": saved, empty on purpose" "$(cat "$T/saves" 2>/dev/null)" "saved empty=1"
  tm kill-server 2>/dev/null
done

# ─── rename while a session-closed hook rewrites the descriptions (under their lock) ───
# the "hook" (a stand-in: python with the same fcntl lock) has read the file and writes it back
# without «gone» a second later · rename once read-changed-wrote meanwhile without the lock, and
# the hook's write lost the move (or rename's write brought «gone» back)
if command -v python3 >/dev/null; then
  D="$HOME/.tmux/descriptions.tsv"; mkdir -p "$HOME/.tmux"
  # (tmux keeps a session named a\b as a\\b: awk -v would have made that a\b, matching nothing)
  printf '%s\t%s\n' 'a\\b' 'what it is' gone 'closed meanwhile' > "$D"
  tm -f "$T/tmux.conf" new-session -d -s 'a\b' sh
  TMUX="$(tm display -p '#{socket_path}'),0,0"; export TMUX
  python3 - "$D" "$T/held" <<'PY' &
import fcntl, sys, time
path, flag = sys.argv[1], sys.argv[2]
with open(path + ".lock", "a") as lock:
    fcntl.lockf(lock, fcntl.LOCK_EX)
    lines = open(path).read().splitlines(True)
    open(flag, "w").close()
    time.sleep(1)
    with open(path, "w") as f:
        f.writelines(l for l in lines if not l.startswith("gone\t"))
PY
  until_ test -e "$T/held"
  zsh "$ROOT/tmux/terminal.zsh" rename 'a\\b' c-d >/dev/null
  wait
  is "rename under the hook's lock: moved, and «gone» stays gone" "$(cat "$D")" 'c-d	what it is'
  is "rename: the tmux session" "$(tm display -p -t '=c-d:' '#S' 2>/dev/null)" c-d
  unset TMUX
  tm kill-server 2>/dev/null
fi

echo "$passed passed, $failed failed"
[ "$failed" = 0 ]
