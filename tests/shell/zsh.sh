#!/usr/bin/env bash
# ═══════════════════════════════════════════════════════════════
#  What a new zsh runs at its start (zsh/zshrc): a cache made once, then no tool started again
#  for it. Stand-ins for starship, ssh-add and ssh-agent note every time they run.
#  A temp HOME: nothing of yours is touched.        tests/shell/zsh.sh
# ═══════════════════════════════════════════════════════════════
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
command -v zsh >/dev/null || { echo "– no zsh here: zsh/zshrc not tested"; exit 0; }
T=$(mktemp -d)                                   # short: the agent's socket lives in it
listener=
trap '[ -n "$listener" ] && kill "$listener" 2>/dev/null; rm -rf "$T"' EXIT
passed=0 failed=0
is() {   # is <what> <got> <want>
  if [ "$2" = "$3" ]; then passed=$((passed + 1)); else failed=$((failed + 1)); printf 'FAIL %s\n  got:  %s\n  want: %s\n' "$1" "$2" "$3"; fi
}
H=$T/h B=$T/bin LOG=$T/calls
mkdir -p "$H/.ssh" "$B"
printf 'export TERMINAL_NO_AUTOSTART=1\nsource "%s/zsh/zshrc"\n' "$ROOT" > "$H/.zshrc"
printf 'skip_global_compinit=1\n' > "$H/.zshenv"
# starship as far as zshrc cares: its init, with PROMPT2 asking it for the continuation prompt
cat > "$B/starship" <<EOF
#!/bin/sh
echo "starship \$*" >> "$LOG"
case "\$*" in
  "init zsh --print-full-init") printf '%s\n' 'export STARSHIP_SHELL="zsh"' 'PROMPT2="\$($B/starship prompt --continuation)"' 'PROMPT=">"' ;;
  "prompt --continuation") if [ "\$STARSHIP_SHELL" = zsh ]; then printf '%%{C%%}~'; else printf 'C~'; fi ;;
esac
EOF
for t in ssh-add ssh-agent; do printf '#!/bin/sh\necho "%s $*" >> "%s"\n[ %s = ssh-add ] && exit 2\nexit 0\n' "$t" "$LOG" "$t" > "$B/$t"; done
chmod +x "$B"/*
cp "$ROOT/config/starship.toml" "$T/theme.toml"
shell() { env -i HOME="$H" TERM=xterm-256color PATH="$B:/usr/bin:/bin" STARSHIP_CONFIG="$T/theme.toml" \
            SSH_AUTH_SOCK="$H/.ssh/agent.sock" zsh -i -c "$1" 2>/dev/null; }
calls() { grep -c "$1" "$LOG" 2>/dev/null; }

# ─── starship: PROMPT2 written into the cache, as zsh would get it ───
: > "$LOG"
is "first shell: PROMPT2 as starship's init makes it" "$(shell 'print -r -- $PROMPT2')" '%{C%}~'
: > "$LOG"
is "next shell: the same PROMPT2" "$(shell 'print -r -- $PROMPT2')" '%{C%}~'
is "and starship not run for it" "$(calls 'prompt --continuation')" 0
is "nor its init" "$(calls 'init zsh')" 0
printf '\n# changed\n' >> "$T/theme.toml"; : > "$LOG"
shell 'print -r -- $PROMPT2' >/dev/null
is "a changed theme makes the cache again" "$(calls 'prompt --continuation')" 1

# ─── ssh-agent (zsh/platform/linux.zsh): one running answers on its socket · no program started to ask it ───
if [ "$(uname)" = Linux ] && command -v python3 >/dev/null && [ "${#H}" -lt 90 ]; then
  python3 -c 'import socket, sys, time
s = socket.socket(socket.AF_UNIX); s.bind(sys.argv[1]); s.listen(8); time.sleep(120)' "$H/.ssh/agent.sock" &
  listener=$!
  for _ in $(seq 1 50); do [ -S "$H/.ssh/agent.sock" ] && break; sleep 0.1; done
  : > "$LOG"
  shell 'print -r -- $SSH_AUTH_SOCK' >/dev/null
  is "agent there: ssh-add not run" "$(calls '^ssh-add')" 0
  is "and no other agent started" "$(calls '^ssh-agent')" 0
  kill "$listener"; wait "$listener" 2>/dev/null; listener=
  : > "$LOG"                                     # its socket file is left: no agent behind it
  shell 'print -r -- $SSH_AUTH_SOCK' >/dev/null
  is "agent gone (a socket nobody answers): one started" "$(calls '^ssh-agent')" 1
else
  echo "– not Linux, no python3 or a long temp path: the ssh-agent checks are skipped"
fi

echo "$passed passed, $failed failed"
[ "$failed" = 0 ]
