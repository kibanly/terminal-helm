#!/usr/bin/env bash
# ═══════════════════════════════════════════════════════════════
#  terminal-helm · installer
#  Ubuntu 24.04 / 26.04 (also in WSL) and macOS. Run it again at any time: it only
#  does what is still missing (or not at install/versions.sh's and plugins.lock's versions).
#  Installed already, it then offers `update` (zsh/functions.zsh: every package to its latest
#  version, apt full-upgrade and autoremove --purge included) as a question of its own.
#
#    ./install.sh              shows the plan, asks (installed already: about `update` too), installs
#    ./install.sh --yes        no questions (and no `update` unless --update says so)
#    ./install.sh --update     runs `update` at the end without asking (make update)
#    ./install.sh --no-update  never `update`, nor the question about it
#    ./install.sh --dry-run    only shows what it would do
#    ./install.sh --config-only only the config files (no packages, font, plugins, update)
#
#  1. packages (apt / Homebrew) that are missing, at the versions the setup needs
#  2. the Nerd Font
#  3. config: a line at the end of your ~/.zshrc and ~/.tmux.conf loads the repo's
#     (your files stay; ./uninstall.sh takes those lines out again)
#  4. tmux and zsh plugins (install/plugins.lock)
#  5. zsh as your login shell
#  6. installed already, if you say so: `update` (zsh/functions.zsh)
#  7. a final check (install/doctor.sh)
# ═══════════════════════════════════════════════════════════════
set -euo pipefail

REPO=$(CDPATH='' cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
USER=${USER:-$(id -un)}                    # not set in some containers
# shellcheck source=install/lib.sh
. "$REPO/install/lib.sh"
trap remove_tmps EXIT
. "$REPO/install/versions.sh"
. "$REPO/install/fonts.sh"
. "$REPO/install/plugins.sh"
. "$REPO/install/config.sh"

ASSUME_YES=0 DRY_RUN=0 CONFIG_ONLY=0 NO_UPDATE=0 WANT_UPDATE=0
for arg in "$@"; do
  case $arg in
    -y|--yes)     ASSUME_YES=1 ;;
    -n|--dry-run) DRY_RUN=1 ;;
    --config-only) CONFIG_ONLY=1 ;;
    --update)     WANT_UPDATE=1 ;;
    --no-update)  NO_UPDATE=1 ;;
    -h|--help)    sed -n '2,24p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *)            die "unknown option: $arg (see ./install.sh --help)" ;;
  esac
done
[ "$WANT_UPDATE" = 1 ] && [ "$NO_UPDATE" = 1 ] && die "--update and --no-update: one or the other"
[ "$WANT_UPDATE" = 1 ] && [ "$CONFIG_ONLY" = 1 ] && die "--config-only installs no packages: it cannot --update them"
BACKUP_DIR="$HOME/.terminal-helm-backup/$(date +%Y%m%d-%H%M%S)"
# a folder with spaces: everything goes through a link without them (install/lib.sh: repo_path)
REPO_REAL=$REPO
if [ "$(repo_path "$REPO_REAL")" != "$REPO_REAL" ]; then
  REPO=$(repo_path "$REPO_REAL")
  if [ -e "$REPO" ] && [ ! -L "$REPO" ]; then
    die "the repo's path has spaces, and $(tilde "$REPO") (its link without them) is already something else"
  fi
  if [ "$(readlink "$REPO" 2>/dev/null || true)" != "$REPO_REAL" ]; then
    run mkdir -p "$(dirname "$REPO")"
    run ln -sfn "$REPO_REAL" "$REPO"
  fi
  [ "$DRY_RUN" = 1 ] && REPO=$REPO_REAL       # (dry run: no link made, the files are read where they are)
fi

login_shell_zsh() {
  local zsh_path current
  zsh_path=$(command -v zsh || true)
  [ -n "$zsh_path" ] || { warn "zsh is not installed: skipped"; return; }
  if [ "$OS" = macos ]; then
    current=$(dscl . -read "/Users/$USER" UserShell 2>/dev/null | awk '{print $2}' || true)
  else
    current=$(getent passwd "$USER" | cut -d: -f7 || true)
  fi
  case $current in */zsh) ok "zsh is already your login shell"; return ;; esac
  step "Login shell"
  if ask "Make zsh your login shell? (now: ${current:-unknown})"; then
    grep -qx "$zsh_path" /etc/shells || as_root sh -c "echo '$zsh_path' >> /etc/shells" \
      || { warn "could not add $zsh_path to /etc/shells: zsh stays out of your login shell"; return 0; }
    as_root chsh -s "$zsh_path" "$USER" || warn "chsh failed: run  chsh -s $zsh_path  yourself"
    ok "zsh from the next login"
  fi
}

# `update` upgrades every package on the system (apt full-upgrade, autoremove --purge, snap,
# brew upgrade…): never part of "Go ahead?", always a choice of its own.
#   UPDATE=yes  --update: run it, no question
#   UPDATE=ask  installed already (both files load the repo, and a full install got as far as
#               the plugins: after `make config` alone the first real install offers none),
#               asked after the plan · --yes without --update: not run
#   UPDATE=no   --no-update, --config-only, or a first install
UPDATE=no
if [ "$WANT_UPDATE" = 1 ]; then
  UPDATE=yes
elif [ "$CONFIG_ONLY" = 0 ] && [ "$NO_UPDATE" = 0 ] && has_block "$HOME/.zshrc" && has_block "$HOME/.tmux.conf" \
    && [ -d "$HOME/.tmux/plugins/tpm/.git" ]; then
  UPDATE=ask
fi

# ─── plan ───
detect_platform
printf '\n%sterminal-helm %s%s · %s · %s\n' "$B" "$(repo_version "$REPO")" "$R" "$OS_NAME" "$ARCH"
printf '%s%s%s\n' "$D" "repo: $(tilde "$REPO")" "$R"
[ "$DRY_RUN" = 1 ] && printf '%s(dry run: nothing is changed)%s\n' "$YELLOW" "$R"
if [ "$OS" = macos ]; then UPDATE_WHAT="every package to its latest version: brew update + brew upgrade, uv, pnpm, composer, node LTS"
else UPDATE_WHAT="every package to its latest version: apt full-upgrade + autoremove --purge, snap refresh, uv, pnpm, composer, node LTS"; fi

case "$OS:$OS_VERSION" in
  ubuntu:24.04|ubuntu:26.04|macos:*) ;;
  ubuntu:*) warn "Ubuntu $OS_VERSION is not tested (24.04 and 26.04 are): going on with apt" ;;
  *)        [ "$CONFIG_ONLY" = 1 ] || die "$OS_NAME is not supported (Ubuntu 24.04 / 26.04, WSL, macOS). ./install.sh --config-only sets up the config anyway." ;;
esac

if [ "$CONFIG_ONLY" = 0 ]; then
  step "Plan"
  if [ "$OS" = macos ]; then
    . "$REPO/install/brew.sh"; brew_plan; brew_show_plan
  else
    . "$REPO/install/apt.sh"; apt_plan; apt_show_plan
  fi
  font_plan; font_show_plan
  plugins_plan; plugins_show_plan
fi
info "config: one line at the end of ~/.zshrc and of ~/.tmux.conf loads the repo's"
info "${D}(your files stay as they are; a copy of each goes to $(tilde "$BACKUP_DIR"))${R}"
case $UPDATE:$ASSUME_YES in
  yes:*) info "then ${B}update${R} (--update): $UPDATE_WHAT" ;;
  ask:0) info "then a question of its own: ${B}update${R}? ($UPDATE_WHAT)" ;;
  ask:1) info "${D}update: not run (--yes without --update · ./install.sh --update or make update runs it)${R}" ;;
esac
[ -n "$(links_into_repo)" ] && info "an install from before (links into the repo) becomes plain files: $(links_into_repo | sed 's|^|~/|' | tr '\n' ' ')"

ask "Go ahead?" || { info "nothing changed"; exit 0; }
# asked now, not after the install: --yes or not, the answers all come before it starts
if [ "$UPDATE" = ask ]; then
  UPDATE=no
  if [ "$ASSUME_YES" = 0 ] && ask "Then also run update? ($UPDATE_WHAT)"; then UPDATE=yes; fi
fi

# ─── do it ───
if [ "$CONFIG_ONLY" = 0 ]; then
  if [ "$OS" = macos ]; then brew_install; else apt_install; fi
  font_install
fi
configure
[ "$CONFIG_ONLY" = 0 ] && plugins_install
[ "$CONFIG_ONLY" = 0 ] && login_shell_zsh

if [ "$UPDATE" = yes ]; then
  step "Update (every package to its latest version, plugins to plugins.lock)"
  if [ "$DRY_RUN" = 1 ]; then
    info "[dry-run] update  (zsh/functions.zsh)"
  else
    # only `update`'s own result counts
    TERMINAL_SETUP=$REPO zsh -c '. "$TERMINAL_SETUP/zsh/functions.zsh"; update' \
      || warn "update finished with errors (see above)"
  fi
fi

# a running tmux picks up the new config
# shellcheck disable=SC2033  # tmux's own info command, not our info()
if [ "$DRY_RUN" = 0 ] && tmux info >/dev/null 2>&1; then
  tmux source-file "$HOME/.tmux.conf" >/dev/null 2>&1 && ok "the running tmux reloaded its config"
  # its monitor still runs the code it started with (or, after a migration, the scripts where
  # the old links pointed): build it again, on the tab you were on
  if tmux has-session -t system 2>/dev/null; then
    "$REPO/tmux/system.sh" restart >/dev/null 2>&1 && ok "system monitor rebuilt with this version"
  fi
fi

doctor_rc=0
if [ "$DRY_RUN" = 0 ]; then
  step "Check"
  bash "$REPO/install/doctor.sh" || doctor_rc=$?
fi

[ "${FONT_TODO:-}" = windows ] && font_windows_steps
[ -d "$BACKUP_DIR" ] && printf '\n    A copy of your files as they were: %s\n' "$(tilde "$BACKUP_DIR")"
cat <<EOF

    ${B}Done.${R} Open a new terminal (or run: exec zsh). tmux starts by itself in the
    system monitor; Ctrl+a ? shows every shortcut, Ctrl+a Space the quick menu.

EOF
exit "$doctor_rc"            # the check found problems: scripts (make install YES=1) can tell
