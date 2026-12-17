# CookieScript Golem WASM

## Arquitetura implementada

- **Render Starter:** hospeda a interface CookieScript e o painel `/golem`. O Provider fica desativado nesse serviço web.
- **Worker Provider WASM:** roda em uma máquina Linux x86-64 separada, com os componentes oficiais Golem/Yagna e o runtime Wasmtime.
- **Modo WASM-only experimental:** o projeto seleciona o ExeUnit `wasmtime` e tenta desativar `vm`. Isso controla o runtime de payload, mas não remove os pré-requisitos gerais do Provider.
- **Pagamentos:** o script seleciona `mainnet`; isso não garante tarefas nem ganhos. O Provider só recebe GLM se houver acordo com solicitantes e tarefas concluídas.

## Instalação do Provider WASM (Linux x86-64)

1. Copie esta pasta para uma máquina Linux x86-64 que você controla.
2. Execute `chmod +x install_golem_wasm.sh start_golem_wasm.sh`.
3. Execute `./install_golem_wasm.sh`. O instalador oficial pode solicitar configuração inicial.
4. Confira `golemsp status` e os logs. O log precisa indicar `wasmtime` ExeUnit adicionado ao registro e rede `mainnet`.
5. Para iniciar novamente depois, execute `./start_golem_wasm.sh`.

O instalador usa o instalador oficial `https://join.golem.network/as-provider` e a CLI oficial. Não baixa binários de terceiros. Ele não grava nem pede que você compartilhe chaves privadas. Proteja a identidade e a carteira criadas pelo Yagna.

## Render

O Blueprint hospeda o painel web e mantém `GOLEM_PROVIDER_ENABLED=false`. O diagnóstico observado no Render (`render=true`, `kvm_device=false`) significa que o Provider oficial não pode ser iniciado nesse serviço. A documentação atual da Golem exige Linux x86-64 com virtualização aninhada e acesso a `/dev/kvm`; a existência do ExeUnit Wasmtime não elimina esse requisito geral. O instalador e o inicializador agora verificam `/dev/kvm` e encerram com uma mensagem explícita em vez de tentar iniciar um Provider que não atende aos pré-requisitos. O painel pode continuar hospedado no Render, mas o Provider real precisa rodar em um host compatível.

## Verificação e honestidade do painel

`GET /api/golem/status` mostra estado local, registro de ExeUnits e saída real de `golemsp status`. Não estima tarefas ou saldo. `POST /api/golem/start` só inicia quando habilitado, quando Wasmtime está registrado e quando `/dev/kvm` está disponível. Nenhuma tarefa ou pagamento é fabricado.

## Referências oficiais

- Provider architecture: https://docs.golem.network/docs/golem/overview/provider
- Provider installation: https://docs.golem.network/docs/providers/provider-installation
- WASI runtime (Wasmtime): https://github.com/golemfactory/ya-runtime-wasi
- Provider logs: https://docs.golem.network/docs/providers/understanding-logs
