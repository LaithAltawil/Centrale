#!/usr/bin/env bash
# Build the onedir backend into src-tauri/binaries/centrale-backend (Linux x64).
set -euo pipefail
here="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
dest="$here/src-tauri/binaries/centrale-backend"
python="${CENTRALE_PYTHON:-$here/../.venv/bin/python}"

if [[ ! -x "$python" ]]; then
    echo "Python not found at '$python'. Create .venv and install backend/requirements-runtime.txt and desktop/requirements-build.txt, or set CENTRALE_PYTHON." >&2
    exit 1
fi

# GitHub builds the published installers with this script.
if [[ -e "$here/../backend/app/personal_build.py" ]]; then
    echo "backend/app/personal_build.py is for personal copies only. Delete it first." >&2
    exit 1
fi

"$python" -m PyInstaller --noconfirm --clean --log-level WARN \
    --distpath "$here/build/dist" --workpath "$here/build/work" "$here/centrale-backend.spec"
test -x "$here/build/dist/centrale-backend/centrale-backend"
rm -rf -- "$dest"
mkdir -p "$(dirname -- "$dest")"
cp -R "$here/build/dist/centrale-backend" "$dest"
echo "Backend folder ready: $dest"
