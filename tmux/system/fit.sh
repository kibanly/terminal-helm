#!/usr/bin/env bash
# window-resized hook of the monitor's tabs (tmux/system.sh): dragging the terminal's edge sends a
# resize per step, and each one started the tab's fit (info-fit, top-fit, disk-fit) at once, in the
# background: hundreds of them, and an older one ending last could fit the panes to a size already
# gone. So the hook only bumps the tab's @fit-gen and runs this a moment later: the fit (the tab's
# @fit-cmd) runs once, for the last resize of a burst, when nothing newer came in between.
# fit.sh <window id> <the @fit-gen the hook set>
w=$1 gen=$2
read -r now cmd < <(tmux display -p -t "$w" '#{@fit-gen} #{@fit-cmd}' 2>/dev/null) || exit 0
[[ $now == "$gen" && -n $cmd ]] || exit 0      # a newer resize came: its own run fits it
eval "$cmd"
