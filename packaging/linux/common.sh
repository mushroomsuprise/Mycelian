# Shared by the package scripts and install.sh (packaging/linux_packages.py inserts it).

# mycelian_setup APP LIST: finish an install or upgrade in folder APP.
# LIST names every file the new runtime folder should have.
mycelian_setup() {
  # Left behind by an older version, or added by the in-app updater.
  (
    cd "$1/runtime" || exit 1
    find . ! -type d | LC_ALL=C sort | LC_ALL=C comm -23 - "$2" | while IFS= read -r stale; do
      rm -f "$stale"
    done
  )

  # Themes and assets people may have changed: only the missing ones are added.
  (
    cd "$1/installer_defaults" || exit 1
    find . -type f -exec sh -c '
      for file; do
        [ -e "$0/$file" ] && continue
        mkdir -p "$(dirname "$0/$file")" && cp -p "$file" "$0/$file" || exit 1
      done' "$1" {} +
  ) || echo "Mycelian could not add its default themes or assets." >&2

  # Adds new settings to the overlays and keeps the existing ones.
  "$1/merge_template_configs" \
    --temp-dir "$1/templates/template_configs_temp" \
    --final-dir "$1/templates/template_configs" \
    --keep-temp || echo "Mycelian could not merge its overlay settings." >&2
}
