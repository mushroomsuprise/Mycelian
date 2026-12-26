#!/bin/sh
# Starts Mycelian from the folder the package installed it to.
app=/opt/mycelian

problem() {
  echo "$1" >&2
  if command -v zenity >/dev/null; then
    zenity --error --title=Mycelian --text="$1"
  elif command -v kdialog >/dev/null; then
    kdialog --title Mycelian --error "$1"
  elif command -v notify-send >/dev/null; then
    notify-send -u critical Mycelian "$1"
  fi
  exit 1
}

# Settings live in the same folder, so it has to belong to the person using Mycelian. The
# package takes care of that unless it could not tell who installed it.
if [ ! -w "$app" ]; then
  owner=$(stat -c %U "$app" 2>/dev/null) || problem "Mycelian is not installed in $app."
  if [ "$owner" = root ] && command -v pkexec >/dev/null; then
    pkexec chown -R "$(id -u):$(id -g)" "$app"
  fi
  [ -w "$app" ] || problem "Mycelian can't save its settings: $app belongs to $owner. To use it from this account, run: sudo chown -R $(id -un): $app"
fi

cd "$app" || exit 1
exec ./Mycelian "$@"
