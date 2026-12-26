#!/bin/sh
# Runs as root after the .deb, .rpm or pacman package was installed or upgraded.
# @common@

# Mycelian keeps its settings in its own folder, so the folder has to belong to the person
# using it. A graphical software center doesn't say who that is, hence the fallbacks.
mycelian_owner() {
  if [ -d "$1/data" ]; then
    owner=$(stat -c %U "$1/data")  # upgrade: whoever has been using it
    case "$owner" in root | UNKNOWN) ;; *) echo "$owner"; return ;; esac
  fi
  for owner in "${SUDO_USER:-}" "${DOAS_USER:-}"; do
    case "$owner" in "" | root) ;; *) echo "$owner"; return ;; esac
  done
  if [ -n "${PKEXEC_UID:-}" ] && [ "$PKEXEC_UID" != 0 ]; then
    id -nu "$PKEXEC_UID"
    return
  fi
  # The person at the screen, or the only person with an account.
  uid=$(loginctl show-seat seat0 --property=ActiveSession --value 2>/dev/null) &&
    [ -n "$uid" ] && uid=$(loginctl show-session "$uid" --property=User --value 2>/dev/null)
  if [ "${uid:-0}" -ge 1000 ] 2>/dev/null; then
    id -nu "$uid"
    return
  fi
  getent passwd | awk -F: '$3 >= 1000 && $3 < 60000 { name = $1; n++ } END { if (n == 1) print name }'
}

mycelian_setup /opt/mycelian /usr/share/mycelian/runtime-files

mycelian_user=$(mycelian_owner /opt/mycelian)
if [ -n "$mycelian_user" ]; then
  chown -R "$mycelian_user:" /opt/mycelian
fi  # otherwise /usr/bin/mycelian asks at the first start
