# shellcheck shell=bash
# ═══════════════════════════════════════════════════════════════
#  terminal-helm · tmux and zsh plugins, at the versions in install/plugins.lock
#    tmux/<name> → ~/.tmux/plugins/<name>   (tpm and the tmux plugins)
#    zsh/<name>  → ~/.zsh/plugins/<name>    (fzf-tab)
#  A missing plugin is cloned at the locked commit (or, when that fails, not at all); one
#  already there that is off its locked commit is set back to it, as `update` does
#  (install/plugins-sync.sh).
# ═══════════════════════════════════════════════════════════════

plugin_dir() {
  case $1 in
    tmux/*) echo "$HOME/.tmux/plugins/${1#tmux/}" ;;
    zsh/*)  echo "$HOME/.zsh/plugins/${1#zsh/}" ;;
  esac
}

plugins_plan() {
  PLUGINS_MISSING="" PLUGINS_OFF=""
  local name url commit dir
  while read -r name url commit; do
    dir=$(plugin_dir "$name")
    if [ ! -d "$dir/.git" ]; then PLUGINS_MISSING="$PLUGINS_MISSING ${name#*/}"
    elif [ "$(git -C "$dir" rev-parse HEAD 2>/dev/null)" != "$commit" ]; then PLUGINS_OFF="$PLUGINS_OFF ${name#*/}"; fi
  done < <(grep -Ev '^[[:space:]]*(#|$)' "$REPO/install/plugins.lock")   # (comments and blank lines skipped)
}

plugins_show_plan() {
  [ -n "$PLUGINS_MISSING" ] && info "plugins:$PLUGINS_MISSING"
  [ -n "$PLUGINS_OFF" ] && info "plugins back to their commit in install/plugins.lock:$PLUGINS_OFF"
  [ -n "$PLUGINS_MISSING$PLUGINS_OFF" ] || ok "every plugin is there, at its locked commit"
}

# plugin_clone <url> <commit> <dir>: cloned into a temporary folder next to <dir>, set to the
# commit, then moved into place · a clone or a commit that fails leaves nothing behind (a
# clone left at upstream's HEAD would never be pinned: the next run sees its .git and skips it)
plugin_clone() {
  local url=$1 commit=$2 dir=$3 tmp
  if [ "${DRY_RUN:-0}" = 1 ]; then
    run git clone -q "$url" "$dir"; run git -C "$dir" reset -q --hard "$commit"; return 0
  fi
  mkdir -p "$(dirname "$dir")"
  new_tmp tmp -d "$(dirname "$dir")/.${dir##*/}.XXXXXX"
  # the default branch moves back to the locked commit and keeps following the remote,
  # so plugins-sync.sh can fetch a newer lock's commit later
  if git clone -q "$url" "$tmp/clone" && git -C "$tmp/clone" reset -q --hard "$commit" \
     && mv "$tmp/clone" "$dir"; then
    rm -rf "$tmp"; return 0
  fi
  rm -rf "$tmp"; return 1
}

# plugin_pin <commit> <dir>: an existing clone to the locked commit (fetched when not there yet)
plugin_pin() {
  local commit=$1 dir=$2
  if [ "${DRY_RUN:-0}" = 1 ]; then run git -C "$dir" reset -q --hard "$commit"; return 0; fi
  git -C "$dir" cat-file -e "$commit^{commit}" 2>/dev/null || git -C "$dir" fetch -q origin 2>/dev/null
  git -C "$dir" reset -q --hard "$commit" 2>/dev/null
}

plugins_install() {
  step "tmux and zsh plugins"
  local name url commit dir head
  while read -r name url commit; do
    dir=$(plugin_dir "$name")
    if [ -d "$dir/.git" ]; then
      head=$(git -C "$dir" rev-parse HEAD 2>/dev/null || true)
      if [ "$head" = "$commit" ]; then
        ok "${name#*/} $(git -C "$dir" log -1 --format='%h · %cs' 2>/dev/null)"
      elif plugin_pin "$commit" "$dir"; then
        ok "${name#*/} ${head:0:7} → ${commit:0:7} (install/plugins.lock)"
      else
        fail "${name#*/}: could not set it to ${commit:0:7} from $url (left at ${head:0:7})"
      fi
      continue
    fi
    # a folder there that is not a clone (copied by hand, a clone cut short): git clone would
    # refuse it and stop the install · it is moved aside, never deleted
    if [ -d "$dir" ] && [ -n "$(ls -A "$dir" 2>/dev/null)" ]; then
      local old
      old="$dir.old-$(date +%Y%m%d-%H%M%S)"
      run mv "$dir" "$old"
      warn "${name#*/}: $(tilde "$dir") was not a git clone: moved to $(tilde "$old")"
    fi
    [ -d "$dir" ] && [ "${DRY_RUN:-0}" = 0 ] && rmdir "$dir"         # an empty one: mv needs it gone
    if plugin_clone "$url" "$commit" "$dir"; then
      ok "${name#*/} ${commit:0:7}"
    else
      fail "${name#*/}: not installed (cloning $url at ${commit:0:7} failed): run ./install.sh again"
    fi
  done < <(grep -Ev '^[[:space:]]*(#|$)' "$REPO/install/plugins.lock")   # (comments and blank lines skipped)
  # one plugin that failed does not stop the others, nor the rest of the install (doctor.sh,
  # at the end, counts it as a problem)
  return 0
}
