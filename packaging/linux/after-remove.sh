#!/bin/sh
# Runs as root after the package was removed. An upgrade passes "upgrade" (deb) or 1 (rpm).
case "${1:-}" in
  1 | upgrade | failed-upgrade | abort-install | abort-upgrade | disappear) ;;
  *)
    # Program files the in-app updater added. Settings and overlays stay.
    rm -rf /opt/mycelian/runtime /opt/mycelian/installer_defaults /opt/mycelian/templates/template_configs_temp
    rm -f /opt/mycelian/Mycelian /opt/mycelian/merge_template_configs
    if [ -d /opt/mycelian ]; then
      echo "Your Mycelian settings and overlays are still in /opt/mycelian. Delete that folder if you don't need them."
    fi
    ;;
esac
