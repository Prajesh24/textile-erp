# Shared settings for the start / stop / backup scripts.
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
export PGDATA_DIR="$ROOT/.pgdata"
export POSTGRES_HOST="$PGDATA_DIR" POSTGRES_PASSWORD=pw POSTGRES_USER=textile POSTGRES_DB=textile_erp
export LOGS="$ROOT/.logs"; mkdir -p "$LOGS"
