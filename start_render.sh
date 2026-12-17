#!/usr/bin/env bash
set -Eeuo pipefail
# Mantém binários, identidade e configuração do Golem no disco persistente do Render.
export HOME="${GOLEM_HOME:-/var/data/golem-home}"
export XDG_DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"
export XDG_CONFIG_HOME="${XDG_CONFIG_HOME:-$HOME/.config}"
export PATH="$HOME/.local/bin:$PATH"
export YA_PAYMENT_NETWORK_GROUP=mainnet
mkdir -p "$HOME" "$XDG_DATA_HOME" "$XDG_CONFIG_HOME" /var/data/golem
exec python cookie_ide_app.py
