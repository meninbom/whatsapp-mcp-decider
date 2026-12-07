#!/bin/sh
# Sobe a ponte do WhatsApp. Usado pelo launchd (com.whatsapp-mcp-decider.bridge.plist) ou à mão.
set -eu
REPO="$(cd "$(dirname "$0")/.." && pwd)"
export PATH="/usr/local/bin:/usr/local/sbin:/usr/bin:/bin:/usr/sbin:/sbin"   # Homebrew em Mac Intel
ENV_FILE="${WHATSAPP_DECIDER_ENV:-$HOME/.config/whatsapp-mcp-decider/env}"
if [ -f "$ENV_FILE" ]; then set -a; . "$ENV_FILE"; set +a; fi
cd "$REPO/whatsapp-bridge"
[ -x ./whatsapp-bridge ] || go build -o whatsapp-bridge .
exec ./whatsapp-bridge
