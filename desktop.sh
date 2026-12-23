#!/usr/bin/env bash
set -euo pipefail
root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
if [[ ! -x "$root/.venv/bin/python" ]]; then
    echo 'Centrale is not installed. Run start.sh to install dependencies and build first.' >&2
    exit 1
fi
exec "$root/.venv/bin/python" "$root/desktop/launcher.py"
