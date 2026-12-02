#!/usr/bin/env bash
# ═══════════════════════════════════════════════════════════════
#  tmux/system/save.sh, the one way every session save goes: never two saves at once, never two
#  in the same second (tmux-resurrect would delete the second one's file, and `last` with it),
#  with each of its three locks:
#    flock · perl (macOS: Homebrew's flock not on a hook's PATH) · a pid file (neither)
#  A private tmux server in a temp folder and a stand-in for resurrect's save.sh, which
#  behaves as resurrect's does: nothing of yours is touched.        tests/shell/save.sh
#  The macOS path on Linux:  docker run --rm -v "$PWD:/r" -w /r bash:3.2 sh -c \
#    'apk add -q tmux perl; rm /usr/bin/flock; bash tests/shell/save.sh'
# ═══════════════════════════════════════════════════════════════
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
command -v tmux >/dev/null || { echo "– no tmux here: save.sh not tested"; exit 0; }
T=$(mktemp -d)
export HOME="$T/home" TMUX_TMPDIR="$T"; mkdir -p "$HOME"
unset TMUX
trap 'tmux -L t kill-server 2>/dev/null; rm -rf "$T"' EXIT
passed=0 failed=0
is() {   # is <what> <got> <want>
  if [ "$2" = "$3" ]; then passed=$((passed + 1)); else failed=$((failed + 1)); printf 'FAIL %s\n  got:  %s\n  want: %s\n' "$1" "$2" "$3"; fi
}

# resurrect's save.sh, as far as this matters: a file named by the second, removed when it is
# the same as the one `last` points to (in the same second: that file itself)
mkdir -p "$HOME/.tmux/plugins/tmux-resurrect/scripts"
cat > "$HOME/.tmux/plugins/tmux-resurrect/scripts/save.sh" <<'EOF'
#!/usr/bin/env bash
d=~/.tmux/resurrect; mkdir -p "$d"
( set -C; : > "$d/.running" ) 2>/dev/null || echo overlap >> "$d/overlaps"
date +%s >> "$d/starts"
f=tmux_resurrect_$(date +%Y%m%dT%H%M%S).txt
tmux list-sessions -F '#S' > "$d/$f.tmp"; sleep 0.2; mv "$d/$f.tmp" "$d/$f"
if [ -L "$d/last" ] && cmp -s "$d/$f" "$d/$(readlink "$d/last")"; then rm "$d/$f"; else ln -fs "$f" "$d/last"; fi
rm -f "$d/.running"
EOF
chmod +x "$HOME/.tmux/plugins/tmux-resurrect/scripts/save.sh"
tmux -L t -f /dev/null new -d -s app || { echo "– tmux would not start: save.sh not tested"; exit 0; }
TMUX="$(tmux -L t display -p '#{socket_path}'),1,0"; export TMUX
S=$ROOT/tmux/system/save.sh D=$HOME/.tmux/resurrect
LOCK=${TMUX%%,*}; LOCK=${LOCK%/*}/tmux-save-$(id -u)-$(printf '%s' "${TMUX%%,*}" | tr / _).lock
BASH_BIN=$(command -v bash)

# a PATH without some commands (a folder of links to all the others)
path_without() {
  local dir="$T/path-$*" p f
  mkdir -p "$dir"
  for p in $(printf '%s' "$PATH" | tr : ' '); do
    for f in "$p"/*; do
      [ -x "$f" ] || continue
      case " $* " in *" ${f##*/} "*) continue ;; esac
      [ -e "$dir/${f##*/}" ] || ln -s "$f" "$dir/${f##*/}"
    done
  done
  printf '%s' "$dir"
}
save() { PATH=$MODE_PATH "$BASH_BIN" "$S" "$@"; }
age_minutes() { python3 -c 'import os, sys, time; t = time.time() - 120; os.utime(sys.argv[1], (t, t))' "$1" 2>/dev/null ||
                touch -t "$(date -r $(( $(date +%s) - 120 )) +%Y%m%d%H%M.%S 2>/dev/null || date -d @$(( $(date +%s) - 120 )) +%Y%m%d%H%M.%S)" "$1"; }

for mode in flock perl pidfile; do
  case $mode in
    flock)   command -v flock >/dev/null || { echo "– no flock here: that lock not tested"; continue; }
             MODE_PATH=$PATH ;;
    perl)    command -v perl >/dev/null || { echo "– no perl here: that lock not tested"; continue; }
             MODE_PATH=$(path_without flock) ;;
    pidfile) MODE_PATH=$(path_without flock perl) ;;
  esac
  rm -f "$LOCK" "$LOCK.pid" "$LOCK.last"

  # a burst: every client detaching at once (WSL closing its tabs) and two saves asked for
  for round in 1 2; do
    rm -rf "$D"
    for _ in 1 2 3 4 5 6; do save --auto quiet & done
    for _ in 1 2; do save quiet & done
    wait
    is "$mode, burst $round: one save at a time" "$(cat "$D/overlaps" 2>/dev/null)" ""
    is "$mode, burst $round: never two in the same second" "$(sort "$D/starts" | uniq -d)" ""
    is "$mode, burst $round: the two asked for both ran" "$([ "$(wc -l < "$D/starts")" -ge 2 ] && echo yes)" yes
    is "$mode, burst $round: last points at a save" "$([ -f "$D/$(readlink "$D/last")" ] && echo yes)" yes
  done
  is "$mode: no pid file left" "$([ -e "$LOCK.pid" ] && echo left)" ""

  # a save running: --auto skips at once, one asked for waits for it · (no last save: --auto's own
  # "one ended < 2 s ago" skip must not be what is seen)
  rm -rf "$D" "$LOCK.last"
  # (started from a subshell: not a job of this one, which would print "Terminated" when it ends)
  if [ $mode = pidfile ]; then holder=$( (sleep 3 >/dev/null 2>&1 & echo $!) ); echo "$holder" > "$LOCK.pid"
  else holder=$( (perl -MFcntl=:flock -e 'open F, ">>", $ARGV[0]; flock F, LOCK_EX; sleep 3' "$LOCK" >/dev/null 2>&1 & echo $!) )
       sleep 0.3; fi
  t0=$(date +%s); save --auto quiet
  is "$mode: --auto skips while a save runs" "$([ ! -e "$D/starts" ] && [ $(( $(date +%s) - t0 )) -le 1 ] && echo yes)" yes
  ( sleep 1; kill "$holder" 2>/dev/null; [ $mode = pidfile ] && rm -f "$LOCK.pid" ) &
  save quiet
  is "$mode: a save asked for waits, then runs" "$(cat "$D/starts" 2>/dev/null | wc -l | tr -d ' ')" 1
  wait 2>/dev/null

  if [ $mode = pidfile ]; then
    # a save killed (SIGKILL: no trap) left its pid: kept while fresh (it may be a newer save's,
    # made after the dead one was read), taken over once over a minute old
    rm -rf "$D" "$LOCK.last"; sh -c 'exit 0' & dead=$!; wait $dead; echo $dead > "$LOCK.pid"
    save --auto quiet
    is "pidfile: a dead save's fresh lock is left alone" "$([ -e "$D/starts" ] && echo ran)" ""
    age_minutes "$LOCK.pid"
    save quiet
    is "pidfile: a dead save's old lock is taken over" "$(cat "$D/starts" 2>/dev/null | wc -l | tr -d ' ')" 1
  fi

  # the clock went back (NTP, WSL waking up): a last save "in the future" neither skips nor waits
  rm -rf "$D"; echo $(( $(date +%s) + 100 )) > "$LOCK.last"
  t0=$(date +%s); save --auto quiet; save quiet
  is "$mode: clock went back: both saves ran at once" \
    "$(cat "$D/starts" 2>/dev/null | wc -l | tr -d ' ') $([ $(( $(date +%s) - t0 )) -le 3 ] && echo fast)" "2 fast"
done

echo "$passed passed, $failed failed"
[ "$failed" = 0 ]
