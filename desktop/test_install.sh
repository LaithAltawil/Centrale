#!/usr/bin/env bash
# CI only: installs, upgrades and removes the built .deb for real, then runs it and the AppImage.
# Run from anywhere after `tauri build --bundles deb,appimage`.
set -euo pipefail
if [[ "${CI:-}" != true ]]; then
  echo 'Refusing to run: this installs and removes software. It runs only when CI=true.' >&2
  exit 1
fi

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
bundle="$here/src-tauri/target/release/bundle"
debs=("$bundle"/deb/*.deb)
images=("$bundle"/appimage/*.AppImage)
[[ ${#debs[@]} -eq 1 && -f ${debs[0]} ]] || { echo 'Expected one .deb' >&2; exit 1; }
[[ ${#images[@]} -eq 1 && -f ${images[0]} ]] || { echo 'Expected one AppImage' >&2; exit 1; }

data="$HOME/.local/share/dev.centrale.desktop"
logs="$data/logs"
output="$(mktemp)"
session=''

fail() {
  echo "FAILED: $*" >&2
  tail -n 40 "$output" "$logs/shell.log" "$logs/backend.log" >&2 || true
  exit 1
}

cleanup() {
  # Only the session this script started.
  if [[ -n $session ]]; then pkill -KILL -s "$session" || true; fi
  rm -f "$output"
}
trap cleanup EXIT

# "pid name" of every process belonging to the app (the runner has no other copy).
app_processes() {
  local proc exe
  for proc in /proc/[0-9]*; do
    exe="$(readlink "$proc/exe" 2>/dev/null)" || continue
    exe="${exe% (deleted)}"
    case "${exe##*/}" in
      centrale-desktop | centrale-backend | WebKit*Process) echo "${proc#/proc/} ${exe##*/}" ;;
    esac
  done
}

# Start the app, wait for its backend, stop the app and expect nothing to survive.
launch() {
  rm -f "$logs/shell.log"
  WEBKIT_DISABLE_DMABUF_RENDERER=1 setsid dbus-run-session -- xvfb-run -a "$1" >"$output" 2>&1 &
  session=$!
  local healthy='' pid
  for _ in $(seq 90); do
    if grep -q 'Backend healthy on port' "$logs/shell.log" 2>/dev/null; then healthy=1; break; fi
    kill -0 "$session" 2>/dev/null || fail "$1 exited during startup"
    sleep 1
  done
  [[ -n $healthy ]] || fail "$1 did not start its backend"
  sleep 5
  app_processes | grep ' centrale-backend$' >/dev/null || fail 'the backend is not running'
  pid="$(app_processes | awk '$2 == "centrale-desktop" { print $1 }' | sed -n 1p)"
  [[ -n $pid ]] || fail 'the app is not running'
  kill -TERM "$pid"
  for _ in $(seq 30); do
    [[ -n "$(app_processes)" ]] || break
    sleep 1
  done
  [[ -z "$(app_processes)" ]] || fail "processes remain: $(app_processes)"
  pkill -TERM -s "$session" || true # the virtual display and session bus
  wait "$session" || true
  session=''
}

# The health check, graceful stop and data checks against the installed files.
check_installed() {
  dpkg -s "$package" | grep '^Status: install ok installed' >/dev/null || fail 'package not registered'
  mapfile -t files < <(dpkg -L "$package" | while read -r path; do
    if [[ -f $path ]]; then echo "$path"; fi
  done)
  app="$(printf '%s\n' "${files[@]}" | grep '^/usr/bin/' | sed -n 1p)"
  backend="$(printf '%s\n' "${files[@]}" | grep '/centrale-backend/centrale-backend$' | sed -n 1p)"
  [[ -n $app && -n $backend ]] || fail 'program or bundled backend missing'
  printf '%s\n' "${files[@]}" | grep '\.desktop$' >/dev/null || fail 'no menu entry'
  [[ -x $app && -x $backend ]] || fail 'program is not executable'
  python "$here/smoke_sidecar.py" "$backend"
}

sudo apt-get install -y --no-install-recommends xvfb xauth dbus
package="$(dpkg-deb -f "${debs[0]}" Package)"

echo '--- install'
sudo apt-get install -y "${debs[0]}"
check_installed
mkdir -p "$data"
echo 'user data' >"$data/keep-me.txt"
launch "$app"
[[ -f $data/data.db ]] || fail 'the app created no database'

echo '--- upgrade over the top'
sudo apt-get install -y --reinstall "${debs[0]}"
check_installed
[[ $(cat "$data/keep-me.txt") == 'user data' && -f $data/data.db ]] || fail 'upgrade lost user data'
launch "$app"

echo '--- remove'
sudo apt-get remove -y "$package"
if dpkg -s "$package" 2>/dev/null | grep '^Status: install ok installed' >/dev/null; then
  fail 'still registered after removal'
fi
for path in "${files[@]}"; do
  [[ ! -e $path ]] || fail "file remains: $path"
done
[[ $(cat "$data/keep-me.txt") == 'user data' && -f $data/data.db ]] || fail 'removal lost user data'

echo '--- AppImage'
chmod +x "${images[0]}"
APPIMAGE_EXTRACT_AND_RUN=1 launch "${images[0]}"
echo 'Installer test passed.'
