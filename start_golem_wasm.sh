#!/usr/bin/env bash
set -Eeuo pipefail
export PATH="$HOME/.local/bin:$PATH"
export YA_PAYMENT_NETWORK_GROUP="${YA_PAYMENT_NETWORK_GROUP:-mainnet}"
command -v golemsp >/dev/null || { echo "golemsp ausente; execute ./install_golem_wasm.sh primeiro" >&2; exit 1; }
if [[ ! -e /dev/kvm ]]; then
  echo "KVM indisponível: /dev/kvm não existe. O Provider oficial exige KVM; Wasmtime não elimina esse requisito." >&2
  exit 2
fi
UNITS="$(ya-provider exe-unit list 2>&1)"
grep -qi wasmtime <<<"$UNITS" || { echo "ExeUnit wasmtime ausente; abortando." >&2; exit 1; }
if grep -Eiq 'Name:[[:space:]]*vm([[:space:]]|$)' <<<"$UNITS"; then
  echo "ExeUnit VM detectado; abortando para preservar WASM-only." >&2; exit 1
fi
exec golemsp run --no-interactive
