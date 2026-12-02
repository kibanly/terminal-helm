#!/usr/bin/env bash
# ═══════════════════════════════════════════════════════════════
#  Every session save goes through here (never tmux-resurrect's save.sh straight): the
#  client-detached hook, autosave.sh, Ctrl+a Ctrl+s, the quick menu, the guide, terminal kill-all.
#  resurrect names its file by the second and deletes a new file equal to the one `last` points
#  to: two saves in the same second write the same file, the second deletes it and `last` points
#  at nothing, so the next start restores nothing (WSL closing every tab detaches all the clients
#  at once). They also share save/ (the pane contents) and resurrect-filter.sh's files.
#  So one save at a time (a lock in the tmux socket's folder, as tmux/system.sh) and never two
#  in the same second.
#    save.sh [quiet]          one you asked for: waits for a save in progress (30 s at most),
#                             and for the next second, then saves
#    save.sh --auto [quiet]   hooks and autosave.sh: skipped while a save runs or < 2 s after one
#  TERMINAL_SAVE_EMPTY=1 (terminal kill-all) reaches resurrect-filter.sh as it is.
# ═══════════════════════════════════════════════════════════════
save=~/.tmux/plugins/tmux-resurrect/scripts/save.sh
[[ -x $save ]] || exit 0
auto=; [[ $1 == --auto ]] && { auto=1; shift; }

# the lock: in tmux/system.sh's folder (private, one per server): flock, else the same through perl,
# else a pid file
sock=${TMUX%%,*}
[[ -z $sock ]] && sock=$(tmux display -p '#{socket_path}' 2>/dev/null)
[[ -z $sock ]] && exit 0                         # no server: nothing to save
run_dir=${sock%/*}
[[ -d $run_dir && -w $run_dir && -O $run_dir ]] || run_dir=${TMPDIR:-/tmp}
LOCK=${run_dir%/}/tmux-save-$UID-${sock//\//_}.lock
STAMP=$LOCK.last                                 # when the last save ended (epoch seconds)

if [[ -n $auto ]]; then wait=0; else wait=30; fi
busy() { [[ -z $auto ]] && tmux display "a save is still running: try again in a moment"; exit 0; }
if command -v flock >/dev/null; then
  exec 9>>"$LOCK"                                # >>: opening it never empties anything
  if [[ -n $auto ]]; then flock -n 9; else flock -w "$wait" 9; fi || busy
elif command -v perl >/dev/null; then
  # macOS without Homebrew's flock on the PATH (a hook's PATH may lack /opt/homebrew/bin): the same
  # flock(2), taken by macOS's own perl on this shell's fd 9 · the lock belongs to the open file,
  # so it stays held after perl ends, until this script ends (as `flock 9`)
  exec 9>>"$LOCK"
  perl -MFcntl=:flock -e 'open(my $f, ">&=", 9) or exit 1; my $n = $ARGV[0] * 10;
    until (flock($f, LOCK_EX | LOCK_NB)) { exit 1 if $n-- <= 0; select(undef, undef, undef, 0.1) }' "$wait" || busy
else
  # neither: a file only one can create (noclobber: O_EXCL; not mkdir, which uutils' (Ubuntu 26.04)
  # lets two make at once) holding the pid · taken over only when its save died (SIGKILL: no trap)
  # and it is over a minute old: a holder that just ended normally removed it already, and the
  # file there now may be a newer save's, made after the holder was read
  n=$(( wait * 10 ))
  until ( set -C; echo $$ > "$LOCK.pid" ) 2>/dev/null; do
    holder=$(cat "$LOCK.pid" 2>/dev/null)
    if [[ -n $holder ]] && ! kill -0 "$holder" 2>/dev/null && [[ -n $(find "$LOCK.pid" -mmin +1 2>/dev/null) ]]; then
      rm -f "$LOCK.pid"; continue
    fi
    (( n-- > 0 )) || busy
    sleep 0.1
  done
  trap 'rm -f "$LOCK.pid"' EXIT
fi

last=$(cat "$STAMP" 2>/dev/null); [[ $last =~ ^[0-9]+$ ]] || last=0
# "just ended": 0-1 s ago · a clock that went back (NTP, WSL waking up) leaves last in the future:
# that is not "just", so neither a skip nor a wait (it would last as long as the jump)
age() { echo $(( $(date +%s) - last )); }
if [[ -n $auto ]]; then
  a=$(age); (( a >= 0 && a < 2 )) && exit 0      # one just ended: it saw the same sessions
else
  while a=$(age); (( a == 0 )); do sleep 0.2; done   # its own second: not the last save's file name
fi
"$save" "$@" 9>&-
rc=$?
date +%s > "$STAMP"                              # after: resurrect took its name at its start
exit $rc
