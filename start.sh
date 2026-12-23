#!/usr/bin/env bash
set -euo pipefail
root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$root"
python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 12) else 1)' || { echo 'Python 3.12+ is required' >&2; exit 1; }
node -e 'const [a,b]=process.versions.node.split(".").map(Number); process.exit(a>22||(a===22&&b>=14)?0:1)' || { echo 'Node.js 22.14+ is required' >&2; exit 1; }
if [[ ! -x .venv/bin/python ]]; then
    python3 -m venv .venv
fi
.venv/bin/python -c 'import sys; sys.exit(0 if sys.version_info >= (3, 12) else 1)' || { echo 'The existing .venv requires Python 3.12+' >&2; exit 1; }
.venv/bin/python -m pip install -r backend/requirements.txt
(cd frontend && npm ci && npm run build)
if [[ "${1:-}" == "--desktop" ]]; then exec bash "$root/desktop.sh"; fi
cd backend
exec "$root/.venv/bin/python" -m uvicorn app.main:app --host 127.0.0.1 --port 8000
