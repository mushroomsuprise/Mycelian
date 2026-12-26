#!/bin/sh
# Installs Mycelian for the current user. No administrator rights needed.
#   ./install.sh              install, or upgrade and keep all settings
#   ./install.sh --uninstall  remove the program and keep the settings
# @common@

fail() {
  echo "$1" >&2
  exit 1
}

[ "$(id -u)" != 0 ] || fail "Run this as your normal user, without sudo."
here=$(cd "$(dirname "$0")" && pwd) || exit 1
share=${XDG_DATA_HOME:-$HOME/.local/share}
app=$share/mycelian
desktop=$share/applications/mycelian.desktop
icon=$share/icons/hicolor/256x256/apps/mycelian.png
mime=$share/mime/packages/mycelian.xml
command=$HOME/.local/bin/mycelian

refresh_menus() {
  command -v update-desktop-database >/dev/null && update-desktop-database -q "$share/applications"
  command -v update-mime-database >/dev/null && update-mime-database "$share/mime" 2>/dev/null
  return 0
}

for pid in $(pgrep -u "$(id -u)" -x Mycelian); do
  [ "$(readlink "/proc/$pid/exe")" != "$app/Mycelian" ] || fail "Mycelian is running. Close it (also in the tray) and try again."
done

if [ "${1:-}" = --uninstall ]; then
  rm -rf "$app/runtime" "$app/installer_defaults" "$app/templates/template_configs_temp"
  rm -f "$app/Mycelian" "$app/merge_template_configs" "$desktop" "$icon" "$mime" "$command"
  rm -f "${XDG_CONFIG_HOME:-$HOME/.config}/autostart/mycelian.desktop"
  refresh_menus
  echo "Mycelian is removed. Your settings and overlays are still in $app. Delete that folder if you don't need them."
  exit 0
fi

[ "$(uname -m)" = "@machine@" ] || fail "This build of Mycelian is for @machine@ computers."
have=$(getconf GNU_LIBC_VERSION 2>/dev/null | awk '{ print $2 }')
newest=$(printf '%s\n' "@glibc@" "${have:-0}" | sort -V | tail -n 1)
[ "$newest" = "${have:-0}" ] || fail "Mycelian needs a newer Linux: this one has glibc ${have:-(not found)}, it needs @glibc@ or later."

echo "Installing to $app"
mkdir -p "$app" && cp -a "$here/payload/." "$app/" || fail "Could not copy the files."
mycelian_setup "$app" "$here/runtime-files"

mkdir -p "$share/applications" "${icon%/*}" "${mime%/*}" "${command%/*}"
cp "$here/mycelian.png" "$icon"
cp "$here/mycelian.xml" "$mime"
sed "s|^Exec=.*|Exec=\"$app/Mycelian\"|" "$here/mycelian.desktop" > "$desktop"
printf '#!/bin/sh\nexec "%s" "$@"\n' "$app/Mycelian" > "$command" && chmod 755 "$command"
refresh_menus

missing=$(LD_LIBRARY_PATH="$app/runtime" ldd "$app"/runtime/PyQt6/Qt6/lib/libQt6WebEngineCore.so.6 \
  "$app"/runtime/PyQt6/Qt6/plugins/platforms/libqxcb.so 2>/dev/null | awk '/not found/ { print $1 }' | sort -u | tr '\n' ' ')
[ -z "$missing" ] || echo "Install these libraries with your package manager first, or the window won't open: $missing"
echo "Done. Start Mycelian from your app menu, or run: $command"
