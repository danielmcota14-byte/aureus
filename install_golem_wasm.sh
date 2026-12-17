#!/usr/bin/env bash
set -Eeuo pipefail

# Instala os componentes oficiais Golem e configura o Provider para WASM/Wasmtime.
# Execute em Linux x86-64. Não execute este script no serviço web do Render.

if [[ "$(uname -s)" != "Linux" ]]; then
  echo "ERRO: o instalador do Provider deve ser executado em Linux." >&2; exit 1
fi
ARCH="$(uname -m)"
if [[ "$ARCH" != "x86_64" && "$ARCH" != "amd64" ]]; then
  echo "ERRO: arquitetura não suportada pelo Provider: $ARCH" >&2; exit 1
fi

command -v curl >/dev/null || { echo "ERRO: curl é necessário." >&2; exit 1; }
export PATH="$HOME/.local/bin:$PATH"

if ! command -v golemsp >/dev/null 2>&1; then
  echo "Instalando os componentes oficiais Golem Provider..."
  curl -fsSL https://join.golem.network/as-provider | bash
  export PATH="$HOME/.local/bin:$PATH"
fi

command -v golemsp >/dev/null 2>&1 || { echo "ERRO: golemsp não foi instalado." >&2; exit 1; }
command -v ya-provider >/dev/null 2>&1 || { echo "ERRO: ya-provider não foi instalado." >&2; exit 1; }

# Ativa o preset WASM e desativa VM. Falha se a CLI instalada não oferecer os comandos.
PRESET_HELP="$(ya-provider preset --help 2>&1 || true)"
if ! grep -qi 'activate' <<<"$PRESET_HELP" || ! grep -qi 'deactivate' <<<"$PRESET_HELP"; then
  echo "ERRO: esta versão do ya-provider não expõe os comandos de preset esperados." >&2
  echo "$PRESET_HELP" >&2; exit 1
fi

echo "Ativando preset Wasmtime..."
ya-provider preset activate wasmtime
echo "Desativando preset VM..."
ya-provider preset deactivate vm

# Mainnet: pagamentos reais, caso tarefas sejam aceitas e concluídas.
mkdir -p "$HOME/.config"
PROFILE="$HOME/.profile"
if ! grep -q 'YA_PAYMENT_NETWORK_GROUP=mainnet' "$PROFILE" 2>/dev/null; then
  printf '\n# Golem Provider: rede de pagamentos\nexport YA_PAYMENT_NETWORK_GROUP=mainnet\n' >> "$PROFILE"
fi
export YA_PAYMENT_NETWORK_GROUP=mainnet

# Exige prova do runtime no registro antes de iniciar.
EXEUNITS="$(ya-provider exe-unit list 2>&1)"
if ! grep -qi wasmtime <<<"$EXEUNITS"; then
  echo "ERRO: ExeUnit wasmtime não aparece no registro. Provider não iniciado." >&2
  echo "$EXEUNITS" >&2; exit 1
fi
if grep -Eiq 'Name:[[:space:]]*vm([[:space:]]|$)' <<<"$EXEUNITS"; then
  echo "ERRO: ExeUnit VM continua registrado; não será iniciado em modo WASM-only." >&2
  echo "$EXEUNITS" >&2; exit 1
fi

echo
echo "Provider WASM configurado. Runtime detectado:"
echo "$EXEUNITS"
echo
echo "Iniciando Provider oficial na mainnet. A aceitação de tarefas e pagamentos não é garantida."
exec golemsp run --no-interactive
