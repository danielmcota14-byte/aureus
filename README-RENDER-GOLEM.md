# CookieScript — Provider Golem WASM

O painel principal do CookieScript é o Golem (`/`). A IDE original permanece em `/ide`.

## Integração do Provider

- O CookieScript chama o **Provider oficial Golem/Yagna**; não implementa um protocolo falso.
- O Provider publica uma oferta baseada no ExeUnit `wasmtime` e executa workloads WebAssembly/WASI recebidos da rede.
- O instalador oficial é iniciado pelo botão **Instalar / configurar WASM** no painel.
- A configuração ativa um preset Wasmtime e desativa ofertas de outros runtimes. O botão **Iniciar Provider** inicia o processo oficial.
- O serviço usa `YA_PAYMENT_NETWORK_GROUP=mainnet`. Isso não garante que a rede envie tarefas nem que exista pagamento.
- O painel lê `golemsp status` e os logs. Saldo e tarefas aparecem como `N/D` se a CLI não fornecer os campos; não são estimados.

## Render

O `render.yaml` configura o serviço web no plano Standard, mantém os dados do Provider em `/var/data/golem-home` e inicia a aplicação por `start_render.sh`. O botão de instalação executa `install_golem_wasm.sh`, que utiliza o instalador oficial `https://join.golem.network/as-provider` e valida o ExeUnit Wasmtime antes de ativar a oferta.

A primeira instalação pode levar alguns minutos. Se falhar, consulte **Log de instalação do Provider oficial** no painel. A identidade local do Provider e os dados de configuração ficam no disco persistente. Não compartilhe arquivos de identidade, chaves ou credenciais.

## Endpoints

- `GET /api/golem/status` — estado, ExeUnit, preset ativo, status oficial e logs.
- `POST /api/golem/install` — inicia a instalação/configuração oficial.
- `POST /api/golem/start` — inicia somente após validar Wasmtime e uma oferta Wasmtime ativa.
- `POST /api/golem/stop` — solicita parada pelo comando oficial.

## Nota sobre o funcionamento

Isto não é mineração de blocos. O Provider disponibiliza capacidade computacional e executa tarefas WebAssembly solicitadas por usuários da rede Golem. GLM só aparece quando houver trabalho aceito/concluído e pagamento reconhecido pela rede.
