set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"

echo "→ Сборка фронтенда…"
cd "$ROOT/frontend"
npm install --silent 2>/dev/null || npm install
npm run build

echo "→ Запуск backend + UI: http://127.0.0.1:8001/"
cd "$ROOT/backend"
if [[ ! -d .venv ]]; then
  python3 -m venv .venv
  .venv/bin/pip install -r requirements.txt
fi
# shellcheck disable=SC1091
source .venv/bin/activate
exec python -m uvicorn web_api:app --host 127.0.0.1 --port 8001