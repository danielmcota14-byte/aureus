#!/usr/bin/env bash
set -Eeuo pipefail

# Instala o Provider oficial e publica somente uma oferta baseada no ExeUnit Wasmtime.
# Não implementa protocolo Golem e não simula tarefas ou pagamentos.
export PATH="$HOME/.local/bin:$PATH"
export YA_PAYMENT_NETWORK_GROUP=mainnet

if [[ "$(uname -s)" != Linux ]]; then
  echo "ERRO: o Provider oficial requer Linux." >&2; exit 1
fi
if [[ "$(uname -m)" != x86_64 && "$(uname -m)" != amd64 ]]; then
  echo "ERRO: arquitetura incompatível: $(uname -m)" >&2; exit 1
fi
command -v curl >/dev/null || { echo "ERRO: curl não está disponível." >&2; exit 1; }

if ! command -v golemsp >/dev/null 2>&1 || ! command -v ya-provider >/dev/null 2>&1; then
  echo "Baixando o instalador oficial Golem Provider..."
  installer="$(mktemp)"
  trap 'rm -f "$installer"' EXIT
  curl -fsSL https://join.golem.network/as-provider -o "$installer"
  # O instalador oficial exige aceite explícito dos termos. Para evitar
  # aceitar condições legais sem autorização, o painel só prossegue quando
  # GOLEM_ACCEPT_TERMS=yes tiver sido configurado pelo usuário.
  if [[ "${GOLEM_ACCEPT_TERMS:-}" != "yes" ]]; then
    echo "ERRO: leia os termos do Golem e, se concordar, configure GOLEM_ACCEPT_TERMS=yes antes de instalar." >&2
    exit 1
  fi
  # O instalador usa read ligado a um terminal; `script` fornece pseudo-TTY.
  if ! command -v script >/dev/null 2>&1; then
    echo "ERRO: utilitário 'script' (util-linux) é necessário para executar o instalador oficial com TTY." >&2
    exit 1
  fi
  # Responde yes ao aceite (somente após GOLEM_ACCEPT_TERMS=yes) e deny
  # ao envio opcional de estatísticas; demais perguntas usam os padrões.
  printf 'yes\ndeny\n\n\n\n\n\n' | timeout --foreground 900 script -q -e -c "bash \"$installer\"" /dev/null \
    || echo "AVISO: o instalador oficial não terminou normalmente; verificando os binários instalados."
  export PATH="$HOME/.local/bin:$PATH"
fi

command -v golemsp >/dev/null 2>&1 || { echo "ERRO: golemsp não foi instalado; veja o log acima." >&2; exit 1; }
command -v ya-provider >/dev/null 2>&1 || { echo "ERRO: ya-provider não foi instalado; veja o log acima." >&2; exit 1; }

# O VM Runtime não fornece o ExeUnit Wasmtime: instala o runtime WASI oficial se faltar.
if ! ya-provider exe-unit list 2>/dev/null | grep -Eqi '^Name:[[:space:]]*wasmtime[[:space:]]*$'; then
  echo "Instalando o runtime oficial ya-runtime-wasi v0.4.1..."
  plugins="$HOME/.local/lib/yagna/plugins"
  tmp="$(mktemp -d)"
  curl -fsSL --max-time 300 -o "$tmp/wasi.tgz" \
    https://github.com/golemfactory/ya-runtime-wasi/releases/download/v0.4.1/ya-runtime-wasi-linux-v0.4.1.tar.gz
  echo "905126749e506813c4168b33195febedf5dc69cd722e29e482a44c849b6b494b  $tmp/wasi.tgz" | sha256sum -c -
  tar -xzf "$tmp/wasi.tgz" -C "$tmp"
  mkdir -p "$plugins"
  cp "$tmp"/ya-runtime-wasi-linux-v0.4.1/ya-runtime-wasi* "$plugins"/
  rm -rf "$tmp"
fi

EXEUNITS="$(ya-provider exe-unit list 2>&1)" || { echo "$EXEUNITS"; exit 1; }
grep -qi wasmtime <<<"$EXEUNITS" || { echo "ERRO: o instalador não registrou o ExeUnit Wasmtime."; echo "$EXEUNITS"; exit 1; }

echo "ExeUnit Wasmtime detectado. Configurando preset de oferta..."
PRESETS="$(ya-provider preset list 2>&1)" || { echo "$PRESETS"; exit 1; }
WASM_PRESET="$(awk -F: '
  /^Name:/ { n=$2; gsub(/^[[:space:]]+|[[:space:]]+$/, "", n) }
  /^ExeUnit:/ { e=$2; gsub(/^[[:space:]]+|[[:space:]]+$/, "", e); if (tolower(e)=="wasmtime" && n!="") { print n; exit } }
' <<<"$PRESETS")"

if [[ -z "$WASM_PRESET" ]]; then
  WASM_PRESET="cookiescript-wasm"
  echo "Criando preset $WASM_PRESET..."
  ya-provider preset create --no-interactive --preset-name "$WASM_PRESET" \
    --exe-unit wasmtime --pricing linear \
    --price Duration=0.0000013889 CPU=0.0000069444 "Init price"=0
fi

# Desativa ofertas de outros runtimes e ativa a oferta WASM.
while IFS='|' read -r name exe; do
  [[ -n "$name" ]] || continue
  if [[ "${exe,,}" != "wasmtime" ]]; then
    echo "Desativando preset não-WASM: $name"
    ya-provider preset deactivate "$name" || true
  fi
done < <(awk -F: '
  /^Name:/ { n=$2; gsub(/^[[:space:]]+|[[:space:]]+$/, "", n) }
  /^ExeUnit:/ { e=$2; gsub(/^[[:space:]]+|[[:space:]]+$/, "", e); if (n!="") { print n "|" e; n="" } }
' <<<"$PRESETS")

ACTIVE_BEFORE="$(ya-provider preset active 2>&1)" || { echo "$ACTIVE_BEFORE"; exit 1; }
if ! grep -Fq "$WASM_PRESET" <<<"$ACTIVE_BEFORE"; then
  echo "Ativando oferta $WASM_PRESET..."
  ya-provider preset activate "$WASM_PRESET"
else
  echo "Oferta $WASM_PRESET já está ativa."
fi
ACTIVE="$(ya-provider preset active 2>&1)" || { echo "$ACTIVE"; exit 1; }
grep -Fqx "$WASM_PRESET" <<<"$ACTIVE" || { echo "ERRO: preset Wasmtime não aparece entre os ativos."; echo "$ACTIVE"; exit 1; }

echo "Configuração WASM concluída."
echo "Rede de pagamentos: $YA_PAYMENT_NETWORK_GROUP"
echo "Preset ativo: $WASM_PRESET"
echo "O Provider será iniciado pelo painel após a instalação."
