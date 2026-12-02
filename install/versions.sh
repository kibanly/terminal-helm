# shellcheck shell=bash disable=SC2034  # its variables are read by the scripts that source it
# ═══════════════════════════════════════════════════════════════
#  terminal-helm · versions of what install.sh fetches itself (when the system's
#  package is missing or too old) and the minimums the setup needs · newer ones:
#  make bump-versions
# ═══════════════════════════════════════════════════════════════

TMUX_MIN=3.6            # the config uses tmux 3.6 options (pane-scrollbars, menus, formats)
TMUX_VERSION=3.8       # built from source where the system's tmux is older
FZF_MIN=0.48            # `fzf --zsh` (key bindings and completion) appeared in 0.48
FZF_VERSION=0.75.0
FASTFETCH_VERSION=2.72.0
STARSHIP_VERSION=1.27.0  # Ubuntu 24.04 has no starship: official binary
LAZYGIT_VERSION=0.66.3   # Ubuntu 24.04 has no lazygit: official binary
YQ_VERSION=4.54.3        # mikefarah/yq: Ubuntu's yq package is another program
NERD_FONT_VERSION=v3.5.1
NERD_FONT=JetBrainsMono  # the font family the terminal must use: "JetBrainsMono Nerd Font"
PYTHON_MIN=3.8          # the tmux panels (Python, standard library only)

# sha256 of each download, checked before it is used (install/lib.sh: download): a changed or
# broken file installs nothing. A version above changes → its sums here too: make bump-versions
# (install/versions-bump.sh) writes both from each newest GitHub release. Then ./install.sh
# fetches the new version again where it downloaded the old one (doctor.sh warns until then).
SHA_fzf_amd64=0d6640f83582d991cf429754baad64b07e3a4e439a6019670f4b91da1314141c
SHA_fzf_arm64=bd0717badb6a5620387e014bb94209aac4d9eab6ab77b5348eabb0833aeb4d59
SHA_fastfetch_amd64=ed2680d98c2cf32e4f923c957ae5f825077b6e92f45c124d3447d4173086b6ce
SHA_fastfetch_arm64=b47def2577558128e13a0d3c9785d398fa40aca6939f054c8c95aa8d4f4e589d
SHA_lazygit_amd64=0a23f429a95f0d09db298b3c291536d818de066aa5a85c255806f0490ff6656b
SHA_lazygit_arm64=ac0b48237f3d0283813e7154ec063237e519532feb0470c0881a1793ee78fd42
SHA_yq_amd64=129534601871538efe0ba4c5e62a34fb1d5f469bcb975c4fddeb467d82974973
SHA_yq_arm64=89f69310b61b68d1245065a1241d1fc843f7a36cd6103ffd77ad987613bd1b67
SHA_starship_amd64=10c8eb4cb3b761d9bf59ea828444c2dab36c900b7d69a69e08814b286969df89
SHA_starship_arm64=341f5cbf24699fa0b27ec88965ad25f862ea09e15d35a543fd6ffdff1d2aa00d
SHA_tmux=e79c699c7e949dccd0a4a125e17b8d1261e311b16979dbc8eb34542f3966d82e
SHA_font=fab782a66f7d3019da64f6572db9fc5d3a4bcb19f9fa13e2d8a62e3693d6396e
