#!/usr/bin/env bash
# ═══════════════════════════════════════════════════════════════
#  terminal-helm · install/versions.sh to each downloaded tool's newest GitHub release
#    install/versions-bump.sh            rewrites the versions and their sha256 (make bump-versions):
#                                        review the diff and the release notes, test, commit it
#    install/versions-bump.sh --dry-run  only prints what would change
#  Each sha256 is the one GitHub publishes for the asset (the API's "digest"), checked against
#  the release's own checksums file when it has one; a release without either is left alone.
#  Only *_VERSION and SHA_* lines change (never *_MIN): a value that does not look like a
#  version or a sha256 is never written. Needs curl and python3 (no jq) · GITHUB_TOKEN, when
#  set, is sent to the API (60 questions an hour without it: this asks 7).
# ═══════════════════════════════════════════════════════════════
set -uo pipefail

repo=$(CDPATH='' cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)
file=$repo/install/versions.sh
API=${GITHUB_API:-https://api.github.com}
DRY=0
case ${1:-} in
  -n|--dry-run) DRY=1 ;;
  "") ;;
  -h|--help) sed -n '3,11p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
  *) echo "unknown option: $1 (see --help)" >&2; exit 1 ;;
esac
[ -r "$file" ] || { echo "✘ no $file" >&2; exit 1; }
command -v curl >/dev/null && command -v python3 >/dev/null || { echo "✘ needs curl and python3" >&2; exit 1; }
# shellcheck source=install/versions.sh
. "$file"

# What install.sh downloads, as install/apt.sh, tmux-build.sh and fonts.sh name it (keep in step):
#   <version variable> <GitHub repo> <tag: v = "v" + version · = = the version is the tag>
#   <SHA_ variable>=<asset name, {V} the version> …
TOOLS="
TMUX_VERSION      tmux/tmux                =  SHA_tmux=tmux-{V}.tar.gz
FZF_VERSION       junegunn/fzf             v  SHA_fzf_amd64=fzf-{V}-linux_amd64.tar.gz SHA_fzf_arm64=fzf-{V}-linux_arm64.tar.gz
FASTFETCH_VERSION fastfetch-cli/fastfetch  =  SHA_fastfetch_amd64=fastfetch-linux-amd64.deb SHA_fastfetch_arm64=fastfetch-linux-aarch64.deb
STARSHIP_VERSION  starship/starship        v  SHA_starship_amd64=starship-x86_64-unknown-linux-musl.tar.gz SHA_starship_arm64=starship-aarch64-unknown-linux-musl.tar.gz
LAZYGIT_VERSION   jesseduffield/lazygit    v  SHA_lazygit_amd64=lazygit_{V}_linux_x86_64.tar.gz SHA_lazygit_arm64=lazygit_{V}_linux_arm64.tar.gz
YQ_VERSION        mikefarah/yq             v  SHA_yq_amd64=yq_linux_amd64 SHA_yq_arm64=yq_linux_arm64
NERD_FONT_VERSION ryanoasis/nerd-fonts     =  SHA_font=$NERD_FONT.zip
"

tmp=$(mktemp -d) || exit 1
trap 'rm -rf "$tmp"' EXIT
: > "$tmp/changes"                 # "<variable> <new value>" lines, applied at the end

api() {   # api <path> > file: GitHub's answer (the token, when there is one, only goes to the API)
  if [ -n "${GITHUB_TOKEN:-}" ]; then
    curl -fsSL -H "Authorization: Bearer $GITHUB_TOKEN" -H "Accept: application/vnd.github+json" "$API/$1"
  else
    curl -fsSL -H "Accept: application/vnd.github+json" "$API/$1"
  fi
}

# release <json> <asset>…: the tag, then "<asset> <sha256 or -> <checksums file url or ->" per
# asset · the checksums file: <asset>.sha256 or the release's checksums.txt / *_checksums.txt
release() {
  python3 -I - "$@" <<'PY'
import json, re, sys
rel = json.load(open(sys.argv[1]))
assets = {a["name"]: a for a in rel.get("assets", [])}
print(rel.get("tag_name", ""))
sums = [a["browser_download_url"] for n, a in assets.items() if re.search(r"(^|[_.-])checksums(\.txt)?$", n)]
for want in sys.argv[2:]:
    a = assets.get(want)
    digest = (a or {}).get("digest") or ""
    sha = digest[7:] if digest.startswith("sha256:") else "-"
    own = assets.get(want + ".sha256")
    url = own["browser_download_url"] if own else (sums[0] if sums else "-")
    print(want if a else "-", sha, url)
PY
}

# published <checksums url> <asset>: the sha256 that file gives the asset (empty: none there)
published() {
  curl -fsSL "$1" 2>/dev/null | awk -v n="$2" '
    $2 == n || $2 == "*" n || (NF == 1 && length($1) == 64) { print tolower($1); exit }'
}

tool_name() { local n=${1%_VERSION}; printf '%s' "$n" | tr '[:upper:]_' '[:lower:]-'; }   # NERD_FONT_VERSION → nerd-font

rc=0 changed=0
while read -r var gh tagkind pairs; do
  [ -n "$var" ] || continue
  cur=${!var:-}
  if ! api "repos/$gh/releases/latest" > "$tmp/rel.json" 2>/dev/null; then
    echo "✘ $var: could not ask $API/repos/$gh/releases/latest (kept at $cur)" >&2; rc=1; continue
  fi
  tag=$(release "$tmp/rel.json" | head -1)
  if [ "$tagkind" = v ]; then new=${tag#v}; else new=$tag; fi
  if [[ ! $new =~ ^v?[0-9]+(\.[0-9]+)*[a-z]?$ ]]; then
    echo "✘ $var: the newest release's tag \"$tag\" is not a version (kept at $cur)" >&2; rc=1; continue
  fi
  # the assets of the new version, and their sums
  # shellcheck disable=SC2086  # the pairs are words
  set -- $pairs
  names=() vars=()
  for p in "$@"; do vars+=("${p%%=*}"); a=${p#*=}; names+=("${a//\{V\}/$new}"); done
  release "$tmp/rel.json" "${names[@]}" | tail -n +2 > "$tmp/assets"
  ok=1 i=0 lines=""
  while read -r name sha sums; do
    sv=${vars[i]} want_name=${names[i]}; i=$((i + 1))
    if [ "$name" = - ]; then
      echo "✘ $var $new: the release has no $want_name (kept at $cur · has the asset's name changed? see install/apt.sh)" >&2; ok=0; break
    fi
    if [ "$sums" != - ]; then
      pub=$(published "$sums" "$name")
      if [ -n "$pub" ] && [ "$sha" != - ] && [ "$pub" != "$sha" ]; then
        echo "✘ $var $new: $name's sha256 differs between GitHub ($sha) and ${sums##*/} ($pub) (kept at $cur)" >&2; ok=0; break
      fi
      [ "$sha" = - ] && [ -n "$pub" ] && sha=$pub
    fi
    if [[ ! $sha =~ ^[0-9a-f]{64}$ ]]; then
      echo "✘ $var $new: no published sha256 for $name (kept at $cur)" >&2; ok=0; break
    fi
    if [ "$new" = "$cur" ] && [ "$sha" != "${!sv:-}" ]; then
      # the same version with another file: upstream replaced it, which no bump should hide
      echo "✘ $var $cur: $name is not the file versions.sh knows ($sv=${!sv:-none}, now $sha): look into it, nothing changed" >&2
      ok=0; break
    fi
    lines="$lines$sv $sha"$'\n'
  done < "$tmp/assets"
  [ "$ok" = 1 ] || { rc=1; continue; }
  if [ "$new" = "$cur" ]; then
    echo "  $(tool_name "$var") $cur (newest already)"
    continue
  fi
  echo "  $(tool_name "$var") $cur → $new   https://github.com/$gh/releases/tag/$tag"
  printf '%s %s\n%s' "$var" "$new" "$lines" >> "$tmp/changes"
  changed=1
done <<< "$TOOLS"

if [ "$changed" = 0 ]; then
  [ "$rc" = 0 ] && echo "✔ install/versions.sh is at every newest release"
  exit "$rc"
fi
# the new file: each changed variable's value replaced, its comment and the rest as they were
while IFS= read -r line; do
  while read -r v val; do
    case $line in
      "$v="*) rest=${line#"$v="}; old=${rest%%[[:space:]]*}
              printf -v line '%s=%s%s' "$v" "$val" "${rest#"$old"}" ;;
    esac
  done < "$tmp/changes"
  printf '%s\n' "$line"
done < "$file" > "$tmp/versions.sh"
if [ "$DRY" = 1 ]; then
  while read -r v val; do printf '    %s=%s → %s\n' "$v" "${!v:-}" "$val"; done < "$tmp/changes"
  echo "→ dry run: install/versions.sh not changed (without --dry-run it gets the lines above)"
else
  cat "$tmp/versions.sh" > "$file"
  echo "→ install/versions.sh changed: read the release notes (a new tmux may need tmux/tmux.conf changes),"
  echo "  test the install (make test-install), commit it · then ./install.sh fetches the new ones"
fi
exit "$rc"
