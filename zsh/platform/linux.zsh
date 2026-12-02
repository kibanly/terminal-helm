# ═══════════════════════════════════════════════════════════════
#  terminal-helm · Linux (Ubuntu). Also loaded by wsl.zsh.
# ═══════════════════════════════════════════════════════════════

# open a file, folder or URL with the desktop's app (Ubuntu's own `open` is openvt)
open() { $TERMINAL_SETUP/tmux/system/open.sh "${1:-.}" }

# pbcopy / pbpaste like on macOS, when a clipboard tool is there (Wayland, else X11)
if (( $+commands[wl-copy] )); then
  alias pbcopy='wl-copy'
  alias pbpaste='wl-paste --no-newline'
elif (( $+commands[xclip] )); then
  alias pbcopy='xclip -selection clipboard'
  alias pbpaste='xclip -selection clipboard -o'
fi

# Shared ssh-agent on a fixed socket: one agent for every terminal, keys expire after 8h.
# (A desktop session may already run one: then it is kept.)
if [[ -z $SSH_AUTH_SOCK || $SSH_AUTH_SOCK == $HOME/.ssh/agent.sock ]]; then
  export SSH_AUTH_SOCK="$HOME/.ssh/agent.sock"
  # an agent answers on the socket: connecting to it is enough (zsocket, in this shell: ~2 ms less
  # per shell than running `ssh-add -l`, whose 2 meant the same "no agent there")
  _agent_up() {
    local REPLY
    if zmodload zsh/net/socket 2>/dev/null; then
      zsocket $SSH_AUTH_SOCK 2>/dev/null && { exec {REPLY}>&-; return 0 }
      return 1
    fi
    ssh-add -l >/dev/null 2>&1; (( $? != 2 ))
  }
  if ! _agent_up; then
    # many shells start at once when tmux restores its sessions: one starts the agent, the
    # others wait for it (else each would delete the socket of the one before)
    mkdir -p -m 700 ~/.ssh && : >> ~/.ssh/agent.lock
    zmodload zsh/system && zsystem flock -t 5 -f _agent_lock ~/.ssh/agent.lock 2>/dev/null
    if ! _agent_up; then
      rm -f "$SSH_AUTH_SOCK"
      eval "$(ssh-agent -t 8h -a "$SSH_AUTH_SOCK")" >/dev/null
    fi
    [[ -n $_agent_lock ]] && zsystem flock -u $_agent_lock
    unset _agent_lock
  fi
  unfunction _agent_up
fi
