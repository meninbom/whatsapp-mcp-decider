#!/bin/sh
# Instala os LaunchAgents (usuário atual) da ponte e do filtro.
# Uso: macos/install-launchd.sh            # instala/atualiza e inicia
#      macos/install-launchd.sh uninstall  # para e remove
set -eu
REPO="$(cd "$(dirname "$0")/.." && pwd)"
AGENTS="$HOME/Library/LaunchAgents"
DOMAIN="gui/$(id -u)"
mkdir -p "$AGENTS" "$REPO/macos/logs"
for svc in bridge decider; do
  label="com.whatsapp-mcp-decider.$svc"
  dst="$AGENTS/$label.plist"
  launchctl bootout "$DOMAIN/$label" 2>/dev/null || true
  if [ "${1:-}" = "uninstall" ]; then
    rm -f "$dst"; echo "removido: $label"; continue
  fi
  sed "s#__REPO__#$REPO#g" "$REPO/macos/$label.plist" > "$dst"
  plutil -lint "$dst" >/dev/null
  launchctl bootstrap "$DOMAIN" "$dst"
  echo "instalado: $label (logs em $REPO/macos/logs/$svc.log/.err)"
done
