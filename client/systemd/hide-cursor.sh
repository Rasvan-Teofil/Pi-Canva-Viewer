#!/bin/sh
# Hides the compositor (labwc) mouse pointer: installs a fully transparent cursor theme "blank"
# and selects it via ~/.config/labwc/environment (takes effect when labwc starts, i.e. next reboot/login).
set -e
D="$HOME/.local/share/icons/blank/cursors"
mkdir -p "$D" "$HOME/.config/labwc"
python3 - "$D/left_ptr" <<'PY'
import struct, sys
img = struct.pack("<9I", 36, 0xFFFD0002, 24, 1, 1, 1, 0, 0, 0) + struct.pack("<I", 0)  # 1x1 transparent pixel
hdr = b"Xcur" + struct.pack("<3I", 16, 0x10000, 1) + struct.pack("<3I", 0xFFFD0002, 24, 28)
open(sys.argv[1], "wb").write(hdr + img)
PY
cd "$D"
for n in default arrow pointer text xterm hand1 hand2 watch wait fleur crosshair grab grabbing move; do ln -sf left_ptr "$n"; done
printf '[Icon Theme]\nName=blank\n' > "$HOME/.local/share/icons/blank/index.theme"
ENVF="$HOME/.config/labwc/environment"
touch "$ENVF"
grep -q '^XCURSOR_THEME=' "$ENVF" && sed -i 's/^XCURSOR_THEME=.*/XCURSOR_THEME=blank/' "$ENVF" || echo "XCURSOR_THEME=blank" >> "$ENVF"
grep -q '^XCURSOR_SIZE=' "$ENVF" || echo "XCURSOR_SIZE=24" >> "$ENVF"
echo "cursor hidden (theme blank); active after next labwc start"
