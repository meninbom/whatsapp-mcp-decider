#!/bin/sh
# Sobe o filtro (decider). Usado pelo launchd (com.whatsapp-mcp-decider.decider.plist) ou à mão.
# As chaves (GEMINI_API_KEY, segredo do webhook) vêm de um arquivo de ambiente com permissão 600,
# porque o launchd não herda as variáveis do seu shell.
set -eu
REPO="$(cd "$(dirname "$0")/.." && pwd)"
export PATH="/usr/local/bin:/usr/local/sbin:/usr/bin:/bin:/usr/sbin:/sbin"
ENV_FILE="${WHATSAPP_DECIDER_ENV:-$HOME/.config/whatsapp-mcp-decider/env}"
if [ -f "$ENV_FILE" ]; then
  set -a; . "$ENV_FILE"; set +a
fi
cd "$REPO/whatsapp-decider"
exec ./.venv/bin/python decider.py "$@"
