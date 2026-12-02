#!/usr/bin/env bash
# shellcheck disable=SC2088,SC2034   # "~/x" is the text expected · SHA_… are read by download() through ${!var}
# ═══════════════════════════════════════════════════════════════
#  The installer's shell functions, in seconds (the whole install takes 15 minutes):
#  install/lib.sh (versions, paths, dry-run, downloads checked by sha256, which system) and the
#  block install/config.sh puts in your ~/.zshrc and ~/.tmux.conf (added once, refreshed in
#  place, your lines kept, taken out again exactly).      tests/shell/lib.sh
#  Plain bash, no framework · a fake HOME in a temp folder: nothing of yours is touched.
#  lib.sh is meant for macOS's bash 3.2 too:  docker run --rm -v "$PWD:/r" -w /r bash:3.2 bash tests/shell/lib.sh
# ═══════════════════════════════════════════════════════════════
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT
export HOME="$T/home"; mkdir -p "$HOME"
# shellcheck source=install/lib.sh
. "$ROOT/install/lib.sh"
passed=0 failed=0
is() {   # is <what> <got> <want>
  if [ "$2" = "$3" ]; then passed=$((passed + 1)); else failed=$((failed + 1)); printf 'FAIL %s\n  got:  %s\n  want: %s\n' "$1" "$2" "$3"; fi
}
yes_() { if "$@"; then echo yes; else echo no; fi; }

# ─── version_ge ───
for c in "3.6 3.6 yes" "3.6a 3.6 yes" "3.5 3.6 no" "3.10 3.9 yes" "3.9 3.10 no" "next-3.7 3.6 yes" \
         "0.48.1 0.48 yes" "0.47.9 0.48 no" "1.2.3.4 1.2.3.5 no" "2 1.99 yes" "tmux 3.6a 3.6 yes" "v1.0 1 yes"; do
  set -- $c
  [ $# = 4 ] && set -- "$1 $2" "$3" "$4"           # "tmux 3.6a": the name in front is skipped
  is "version_ge $1 $2" "$(yes_ version_ge "$1" "$2")" "$3"
done

# ─── paths ───
is "repo_path without spaces" "$(repo_path /home/me/terminal-helm)" /home/me/terminal-helm
is "repo_path with a space" "$(repo_path "/home/me/my repos/terminal-helm")" "$HOME/.local/share/terminal-helm"
is "repo_path with a tab" "$(repo_path "$(printf '/a\tb')")" "$HOME/.local/share/terminal-helm"
is "tilde in home" "$(tilde "$HOME/x/y")" "~/x/y"
is "tilde elsewhere" "$(tilde /etc/x)" /etc/x
is "PATH has ~/.local/bin" "$(case ":$PATH:" in (*":$HOME/.local/bin:"*) echo yes ;; (*) echo no ;; esac)" yes   # ((: bash 3.2)

# ─── run / ask ───
DRY_RUN=1
out=$(run touch "$T/made")
is "dry-run changes nothing" "$(yes_ test -e "$T/made")" no
is "dry-run says what it would do" "$(printf '%s' "$out" | sed 's/\x1b\[[0-9;]*m//g')" "    [dry-run] touch $T/made"
DRY_RUN=0
run touch "$T/made"
is "run runs" "$(yes_ test -e "$T/made")" yes
is "ask with --yes" "$(ASSUME_YES=1 yes_ ask "go?")" yes

# ─── download: checked against its sha256 (with curl, as the install needs it) ───
if have curl; then
  printf 'the file\n' > "$T/src"
  if have sha256sum; then sum=$(sha256sum "$T/src"); else sum=$(shasum -a 256 "$T/src"); fi
  SHA_good=${sum%% *} SHA_bad=0000000000000000000000000000000000000000000000000000000000000000
  ( download "file://$T/src" "$T/got" good ) >/dev/null 2>&1
  is "download with the right sha256" "$(cat "$T/got" 2>/dev/null)" "the file"
  ( download "file://$T/src" "$T/bad" bad ) >/dev/null 2>"$T/err"; rc=$?
  is "download with a wrong sha256 fails" "$rc" 1
  is "and leaves no file" "$(yes_ test -e "$T/bad")" no
  is "and says why" "$(grep -c "checksum is not the expected one" "$T/err")" 1
  ( download "file://$T/src" "$T/none" missing ) >/dev/null 2>&1; rc=$?
  is "download with no checksum known fails" "$rc" 1
else
  echo "– no curl here: the download checks are skipped"
fi

# ─── which system ───
mkdir -p "$T/bin"
printf '#!/bin/sh\ncase $1 in -m) echo aarch64 ;; -s) echo Linux ;; esac\n' > "$T/bin/uname"; chmod +x "$T/bin/uname"
( PATH="$T/bin:$PATH"; unset WSL_DISTRO_NAME; detect_platform; echo "$ARCH" ) > "$T/arch"
is "aarch64 is arm64" "$(cat "$T/arch")" arm64
( PATH="$T/bin:$PATH"; WSL_DISTRO_NAME=Ubuntu; detect_platform; echo "$IS_WSL $OS_NAME" ) > "$T/wsl"
is "WSL seen" "$(cut -d' ' -f1 "$T/wsl")" 1
is "and said in the name" "$(grep -c '(WSL)$' "$T/wsl")" 1
if [ -r /etc/os-release ]; then          # (Linux: the containers of make test-install)
  ( unset NAME VERSION ID VERSION_ID PRETTY_NAME; detect_platform
    echo "${NAME-unset} ${VERSION-unset} ${ID-unset} $OS_VERSION" ) > "$T/osr"
  is "os-release read without leaving its variables set" "$(cut -d' ' -f1-3 "$T/osr")" "unset unset unset"
  # shellcheck disable=SC1091
  is "and its version still read" "$(cut -d' ' -f4 "$T/osr")" "$(. /etc/os-release; echo "$VERSION_ID")"
fi

# ─── which version (git describe) ───
if have git; then
  g="$T/repo"; mkdir -p "$g"
  G() { git -C "$g" -c user.email=t@t -c user.name=t -c commit.gpgsign=false -c tag.gpgsign=false "$@" >/dev/null 2>&1; }
  G init -q; echo a > "$g/f"; G add f; G commit -qm one
  is "no release yet: the commit" "$(repo_version "$g")" "$(git -C "$g" rev-parse --short HEAD)"
  G tag -a v1.0.0 -m 1.0.0
  is "a release" "$(repo_version "$g")" v1.0.0
  G tag other-tag                                       # tags that are not versions do not count
  echo b > "$g/f"; G commit -qam two
  is "a commit after it" "$(repo_version "$g" | sed 's/-g[0-9a-f]*$/-gX/')" v1.0.0-1-gX
  echo c > "$g/f"
  is "changes not committed" "$(repo_version "$g" | sed 's/-g[0-9a-f]*-/-gX-/')" v1.0.0-1-gX-dirty
  is "no git there" "$(repo_version "$T/nowhere")" unknown
else
  echo "– no git here: the version checks are skipped"
fi

# ─── the block in ~/.zshrc (install/config.sh) ───
REPO=/repo/one BACKUP_DIR="$T/backup"
# shellcheck source=install/config.sh
. "$ROOT/install/config.sh"
rc="$HOME/.zshrc"
printf 'export A=1\nalias x=y' > "$rc"                       # a last line with no newline
before=$(cat "$rc")
add_block "$rc" "$(block_zsh)" >/dev/null
is "added at the end" "$(tail -1 "$rc")" "$MARK_END"
is "the source line" "$(grep -c '^source "/repo/one/zsh/zshrc"$' "$rc")" 1
is "the last line of yours kept whole" "$(grep -cx 'alias x=y' "$rc")" 1
is "a backup of the file as it was" "$(cat "$BACKUP_DIR/.zshrc")" "$before"
once=$(cat "$rc")
add_block "$rc" "$(block_zsh)" >/dev/null
is "a second install changes nothing" "$(cat "$rc")" "$once"
printf 'export AFTER=1\n' >> "$rc"                             # yours, after the block
REPO="/repo/two"
add_block "$rc" "$(block_zsh)" >/dev/null
is "the repo moved: the block refreshed in place" "$(grep -c 'repo/two' "$rc") $(grep -c 'repo/one' "$rc")" "1 0"
is "your lines after it stay after it" "$(tail -1 "$rc")" "export AFTER=1"
is "one block only" "$(grep -c "^$MARK_BEGIN" "$rc")" 1
is "taken out: your lines exactly" "$(without_block "$rc")" "$(printf '%s\nexport AFTER=1' "$before")"
printf '  %s\n' "$MARK_BEGIN" > "$T/indented"
is "a mark not at the start of a line is not one" "$(yes_ has_block "$T/indented")" no
printf 'a\n%s\nsource x\n' "$MARK_BEGIN" > "$T/broken"
( check_marks "$T/broken" ) >/dev/null 2>&1; rc_=$?
is "a begin mark with no end stops the install" "$rc_" 1
new="$HOME/.config/new/file"
add_block "$new" "$(block_tmux)" >/dev/null
is "a file that was not there: only the block" "$(cat "$new")" "$(block_tmux)"
is "the tmux block names the repo" "$(grep -c '^TERMINAL_SETUP="/repo/two"$' "$new")" 1

# ─── an install from before the rename (terminal-setup → terminal-helm) ───
old="$HOME/.zshenv"
printf 'export Z=1\n\n%s  (./uninstall.sh takes it out)\nskip_global_compinit=1\n%s\n' "$OLD_MARK_BEGIN" "$OLD_MARK_END" > "$old"
mkdir -p "$OLD_BACKUPS/20260101-000000" "$HOME/.tmux"; echo b > "$OLD_BACKUPS/20260101-000000/x"
echo .config/btop/btop.conf > "$OLD_COPIED_LIST"
migrate_old_name >/dev/null
is "old marks renamed" "$(grep -c "^$MARK_BEGIN" "$old") $(grep -c "^$MARK_END" "$old") $(grep -c 'terminal-setup' "$old")" "1 1 0"
is "the lines between them kept" "$(block_in "$old" | sed -n 2p)" "skip_global_compinit=1"
is "the old backups moved" "$(cat "${BACKUP_DIR%/*}/20260101-000000/x") $(yes_ test -e "$OLD_BACKUPS")" "b no"
is "the old list of copies moved" "$(cat "$COPIED_LIST") $(yes_ test -e "$OLD_COPIED_LIST")" ".config/btop/btop.conf no"
add_block "$old" "$(block_zshenv)" >/dev/null
is "then the install sees its block: not added twice" "$(grep -c "^$MARK_BEGIN" "$old")" 1
is "no temporary file left next to it" "$(find "$HOME" -maxdepth 1 -name '*.tmp' | wc -l | tr -d ' ')" 0

# ─── temporary files: noted, removed together (the EXIT trap of install.sh / uninstall.sh) ───
( TMP_PATHS=(); new_tmp f; new_tmp d -d; echo x > "$f"; touch "$d/y"
  echo "$f $d" > "$T/tmps"; remove_tmps )
read -r f d < "$T/tmps"
is "new_tmp made a file and a folder, remove_tmps took both" "$(yes_ test -e "$f") $(yes_ test -e "$d")" "no no"
( TMP_PATHS=(); set -u; remove_tmps; echo ok ) > "$T/none" 2>&1
is "remove_tmps with nothing noted (set -u, bash 3.2)" "$(cat "$T/none")" ok
( TMP_PATHS=(); trap remove_tmps EXIT; new_tmp f; echo "$f" > "$T/died"; die "on purpose" ) 2>/dev/null
is "a die still removes them" "$(yes_ test -e "$(cat "$T/died")")" no

# ─── plugins: install/plugins-sync.sh sets each one to its commit in the lock ───
if command -v git >/dev/null; then
  up="$T/upstream"; git init -q "$up"
  for n in 1 2; do git -C "$up" -c user.name=t -c user.email=t@t commit -q --allow-empty -m "c$n"; done
  c1=$(git -C "$up" rev-parse HEAD~1); c2=$(git -C "$up" rev-parse HEAD)
  mkdir -p "$T/sync/install" "$HOME/.zsh/plugins"
  cp "$ROOT/install/plugins-sync.sh" "$T/sync/install/"
  printf '# lock\nzsh/demo  %s  %s\n' "$up" "$c1" > "$T/sync/install/plugins.lock"
  git clone -q "$up" "$HOME/.zsh/plugins/demo"
  "$T/sync/install/plugins-sync.sh" >/dev/null
  is "a plugin ahead of the lock goes back to it" "$(git -C "$HOME/.zsh/plugins/demo" rev-parse HEAD)" "$c1"
  "$T/sync/install/plugins-sync.sh" --bump >/dev/null
  is "--bump moves the lock to the newest commit" "$(awk '/demo/ {print $3}' "$T/sync/install/plugins.lock")" "$c2"
  is "--bump keeps the comments" "$(head -1 "$T/sync/install/plugins.lock")" "# lock"
  is "--bump leaves no temporary file" "$(ls "$T/sync/install" | LC_ALL=C sort | tr '\n' ' ')" "plugins-sync.sh plugins.lock "
  "$T/sync/install/plugins-sync.sh" >/dev/null
  is "then update follows the new lock" "$(git -C "$HOME/.zsh/plugins/demo" rev-parse HEAD)" "$c2"
  printf 'zsh/demo  %s  %s\n' "$up" 1111111111111111111111111111111111111111 > "$T/sync/install/plugins.lock"
  is "a commit that does not exist: an error, the plugin untouched" \
    "$(yes_ "$T/sync/install/plugins-sync.sh" 2>/dev/null) $(git -C "$HOME/.zsh/plugins/demo" rev-parse HEAD)" "no $c2"
fi

# ─── plugins: install/plugins.sh clones at the locked commit, or leaves nothing ───
if command -v git >/dev/null; then
  # shellcheck source=install/plugins.sh
  . "$ROOT/install/plugins.sh"
  DRY_RUN=0
  ( plugin_clone "$up" "$c1" "$HOME/.zsh/plugins/one" ) >/dev/null 2>&1
  is "a new plugin cloned at its locked commit" "$(git -C "$HOME/.zsh/plugins/one" rev-parse HEAD 2>/dev/null)" "$c1"
  ( plugin_clone "$up" 2222222222222222222222222222222222222222 "$HOME/.zsh/plugins/two" ) >/dev/null 2>&1; rc=$?
  is "a commit that is not there: an error" "$rc" 1
  is "and nothing left behind (not even its temporary clone)" \
    "$(yes_ test -e "$HOME/.zsh/plugins/two") $(find "$HOME/.zsh/plugins" -mindepth 1 -maxdepth 1 -name '.*' | wc -l | tr -d ' ')" "no 0"
  ( plugin_clone "$T/nowhere" "$c1" "$HOME/.zsh/plugins/three" ) >/dev/null 2>&1; rc=$?
  is "a clone that fails: an error, nothing left" "$rc $(yes_ test -e "$HOME/.zsh/plugins/three")" "1 no"
  # a later install sets one that is off its lock back to it (a clone that was left at HEAD)
  mkdir -p "$T/inst/install"; printf 'zsh/one  %s  %s\n' "$up" "$c1" > "$T/inst/install/plugins.lock"
  git -C "$HOME/.zsh/plugins/one" reset -q --hard "$c2"
  ( REPO="$T/inst"; plugins_plan; echo "$PLUGINS_OFF" ) > "$T/off"
  is "the plan sees a plugin off its lock" "$(tr -d ' ' < "$T/off")" one
  ( REPO="$T/inst"; plugins_install ) >/dev/null 2>&1
  is "and the install sets it back" "$(git -C "$HOME/.zsh/plugins/one" rev-parse HEAD)" "$c1"
  # a lock edited by hand: a blank line, an indented comment (plugins-sync.sh skips both)
  printf '# lock\n\nzsh/one  %s  %s\n  # a note\n\n' "$up" "$c1" > "$T/inst/install/plugins.lock"
  ( REPO="$T/inst"; plugins_plan; echo "[$PLUGINS_MISSING$PLUGINS_OFF]" ) > "$T/plan" 2>&1
  is "blank lines and comments in the lock: no plugin missing" "$(cat "$T/plan")" "[]"
  ( REPO="$T/inst"; plugins_install ) > "$T/inst.out" 2>&1
  is "nor one that fails to install" "$(grep -c '✘' "$T/inst.out")" 0
fi

# ─── the tools the installer downloads: their copies against install/versions.sh ───
mkdir -p "$HOME/.local/bin"
printf '#!/bin/sh\necho "0.60.0 (abc)"\n' > "$HOME/.local/bin/fzf"
printf '#!/bin/sh\necho "commit=, build source=binaryRelease, version=0.66.2, os=linux, git version=2.43.0"\n' > "$HOME/.local/bin/lazygit"
printf '#!/bin/sh\necho "yq (https://github.com/mikefarah/yq/) version v4.54.1"\n' > "$HOME/.local/bin/yq"
printf '#!/bin/sh\necho starship 1.27.0; echo tag:v1.27.0\n' > "$HOME/.local/bin/starship"
chmod +x "$HOME/.local/bin/"*
FZF_VERSION=0.67.0 LAZYGIT_VERSION=0.66.2 YQ_VERSION=4.54.1 STARSHIP_VERSION=1.28.0
if [ "$(uname -s)" != Darwin ]; then
  is "own_version reads each one's way of saying it" \
    "$(own_version fzf) $(own_version lazygit) $(own_version yq) $(own_version starship)" "0.60.0 0.66.2 4.54.1 1.27.0"
  is "own_stale: a version versions.sh no longer has" \
    "$(yes_ own_stale fzf) $(yes_ own_stale lazygit) $(yes_ own_stale yq) $(yes_ own_stale starship)" "yes no no yes"
fi
rm "$HOME/.local/bin/fzf"
is "own_stale: none there, nothing to fetch again" "$(yes_ own_stale fzf)" no

# ─── install/versions-bump.sh: the newest release and its sha256, written into versions.sh ───
if have curl && have python3; then
  vb="$T/vb"; mkdir -p "$vb/install" "$T/api/repos/junegunn/fzf/releases"
  cp "$ROOT/install/versions-bump.sh" "$vb/install/"
  s1=1111111111111111111111111111111111111111111111111111111111111111
  s2=2222222222222222222222222222222222222222222222222222222222222222
  printf 'NERD_FONT=X\nFZF_MIN=0.48\nFZF_VERSION=0.60.0   # a comment\nSHA_fzf_amd64=%s\nSHA_fzf_arm64=%s\n' "${s1//1/a}" "${s1//1/b}" > "$vb/install/versions.sh"
  printf '%s  fzf-0.61.0-linux_amd64.tar.gz\n%s  fzf-0.61.0-linux_arm64.tar.gz\n' "$s1" "$s2" > "$T/sums.txt"
  cat > "$T/api/repos/junegunn/fzf/releases/latest" <<JSON
{"tag_name": "v0.61.0", "assets": [
  {"name": "fzf-0.61.0-linux_amd64.tar.gz", "digest": "sha256:$s1", "browser_download_url": "file://$T/a"},
  {"name": "fzf-0.61.0-linux_arm64.tar.gz", "digest": null, "browser_download_url": "file://$T/b"},
  {"name": "fzf_0.61.0_checksums.txt", "browser_download_url": "file://$T/sums.txt"}]}
JSON
  before=$(cat "$vb/install/versions.sh")
  GITHUB_API="file://$T/api" "$vb/install/versions-bump.sh" --dry-run >/dev/null 2>&1
  is "--dry-run changes nothing" "$(cat "$vb/install/versions.sh")" "$before"
  GITHUB_API="file://$T/api" "$vb/install/versions-bump.sh" > "$T/vb.out" 2>&1; rc=$?
  is "a release it could not ask about: rc 1 (the others still bumped)" "$rc" 1
  is "the version, its comment kept" "$(grep '^FZF_VERSION' "$vb/install/versions.sh")" "FZF_VERSION=0.61.0   # a comment"
  is "the sha256 from GitHub's digest, or the checksums file" \
    "$(grep '^SHA_fzf' "$vb/install/versions.sh" | tr '\n' ' ')" "SHA_fzf_amd64=$s1 SHA_fzf_arm64=$s2 "
  is "the minimum is never touched" "$(grep '^FZF_MIN' "$vb/install/versions.sh")" "FZF_MIN=0.48"
  printf '%s  fzf-0.61.0-linux_amd64.tar.gz\n' "$s2" > "$T/sums.txt"        # the two sources disagree
  printf 'NERD_FONT=X\nFZF_VERSION=0.60.0\nSHA_fzf_amd64=x\nSHA_fzf_arm64=y\n' > "$vb/install/versions.sh"
  GITHUB_API="file://$T/api" "$vb/install/versions-bump.sh" > "$T/vb.out" 2>&1
  is "a sha256 that GitHub and the checksums file disagree on: nothing written" "$(grep -c 0.61.0 "$vb/install/versions.sh")" 0
  is "and it says so" "$(grep -c 'differs between GitHub' "$T/vb.out")" 1
fi

echo "$passed passed, $failed failed"
[ "$failed" = 0 ]
