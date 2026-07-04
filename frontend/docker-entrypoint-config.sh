#!/bin/sh
set -e

# Rigenera config.js dall'env var API_BASE_URL all'avvio del container.
# Vuota -> API_BASE "" -> il frontend ricade su same-origin (/api/v1).
: "${API_BASE_URL:=}"

cat > /usr/share/nginx/html/config.js <<EOF
window.__CONFIG__ = { API_BASE: "${API_BASE_URL}" };
EOF

echo "config.js generato con API_BASE=\"${API_BASE_URL}\""
