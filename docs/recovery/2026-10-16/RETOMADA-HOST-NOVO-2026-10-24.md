# Retomada em host novo — 24/10/2026

## Ponto de partida após a formatação — 22/11/2026

Recupere a branch `codex/product-recovery-2026-10-16` do repositório público
[`Misael-art/steam-zero`](https://github.com/Misael-art/steam-zero), na raiz única
`$HOME/Projects/SteamZero`. O [PR #269](https://github.com/Misael-art/steam-zero/pull/269)
segue aberto como rascunho. O checkpoint de produto `b5e0909c743a1f192cdc6e85563e5a2b5f219cfb`
tem oito verificações de produto aprovadas no
[CI 42328899282](https://github.com/Misael-art/steam-zero/actions/runs/42328899282).
Essas verificações são daquele SHA. A `main` verificada (`c58195919b07`) contém
o merge do PR #268. A árvore desse merge coincide com a do segundo pai
`f4617285`, ancestral da continuidade. O desenvolvimento do Studio permanece
na branch do PR #269.

No Linux x86_64, siga [Preparar o novo host](#preparar-o-novo-host).
O `bootstrap-dev.sh` executado fora do checkout cria a raiz, busca a branch e
prepara o ambiente isolado pelos locks do projeto. No checkout recém-criado,
carregue `.steamzero-dev/env.sh` e confira `steamzero --help`. Para o primeiro
teste do Studio, use o [comando focado de autoria visual](../../01-product/STUDIO-AUTORIA-VISUAL.md#retomada).
Os arquivos de governança necessários estão no Git, em `AGENTS.md` e `RTK.md`.

A [referência aprovada do Studio](../../09-operations/evidence/2026-11-06-studio-autoria-visual/README.md)
inclui o protótipo navegável, a Jornada de exemplo e as capturas. O código do
resultado observado de lançamento já está integrado ao Launcher na branch.
O próximo passo de produto é preparar a candidata governada após a autorização
necessária e validar no Launcher instalado os critérios 2–4 do Studio,
incluindo bezel, foco e retorno com controle. O perfil isolado permite retomar
e testar o código com dados sintéticos enquanto o aceite instalado está aberto.

Antes de apagar o disco, preserve os dados privados que você queira recuperar.
O arquivo de 3.351.864.629 bytes continua no disco a formatar, em
`$HOME/.local/share/project-recovery/SteamZero/host-handoff-20261024/private-backup/`.
A [restauração privada](#dados-privados-recuperar-exige-cópia-externa) descreve
o conteúdo, o SHA-256 e o verificador. Esse é um snapshot de 24/10. Preserve
alterações posteriores de configurações, cenas, Jornadas, mídia ou saves pelo
fluxo privado antes de formatar, se precisar delas. O acervo pessoal e os
arquivos históricos privados também dependem de cópia externa. A disponibilidade
destes dados após a formatação continua sem comprovação.

## Prioridade de contenção — 05/11/2026

A unit privada `codex-quota-panel.service` foi parada e desabilitada após
autorização específica do operador, mesmo sem propriedade SteamZero comprovada.
Arquivo e cópia privada preservados; observação de 69,66 s confirmou inatividade
e zero novos logs. Não há nexo causal comprovado com o reboot. Não restaurar
plugin nem incorporar painel ao produto. Desenvolvimento retomado com orçamento
de recursos e uma verificação por vez.
Veja [baseline, custódia, ação exata e rollback](../../09-operations/evidence/2026-10-24-new-host-handoff/CHECKPOINT.md#incidente-da-unit-privada-de-cotas--05112026).
Integral R3 de05/11 interrompida; R4/R5 e seus limites preservados no recibo.
R6 passou7351/48, cobertura85,8777%, fontes/perfil preservados e cleanup normal.
Commits dd026fec/b392dc94/6461ed8b; pacote isolado4a894a87 aprovado em9etapas
e17casos, com PNGs inspecionados no recibo de Jornada. Próximo passo é conferir
o checkpoint da branch/PR268 e seus checks, sem instalação privilegiada.

## Localização e identidade — 28/10/2026

A procura pelo nome Port Steam confirmou o mesmo projeto SteamZero: os commits
preservados de Port_Steam declaram `name = "steamzero"` no pyproject.toml.
A raiz oficial continua `$HOME/Projects/SteamZero`, branch
`codex/product-recovery-2026-10-16`, repositório `Misael-art/steam-zero`, PR #268.
O nome informado “Steam 1.0 Steam” não estabelece uma versão ou outro repositório;
use a identidade Port Steam/SteamZero confirmada pelo histórico.

Port_Steam e Port_Steam-claude já foram reconciliados na recuperação de 26/10;
não recriar essas pastas. As referências privadas `refs/recovery/20261026/port-steam/`
e os arquivos privados de recuperação preservam as fontes históricas. O bundle
antigo no SD corresponde ao main histórico `2d78366f`, já preservado nessas
referências; não é uma segunda raiz de desenvolvimento. Regras de organização,
espaço e fechamento com commit/push permanecem no AGENTS.md local e na coleção.
Este esclarecimento documental não muda o estado de aceites físicos ou a próxima
entrega de produto indicada abaixo.

## Atualização de continuidade — 26/10/2026

O checkout existente foi transferido por rename, sem clone, para
`$HOME/Projects/SteamZero`. A branch continua `codex/product-recovery-2026-10-16`.
Após fetch, a base avançou de `744d300b` para `ad742ca3` por fast-forward:
as árvores de fonte eram idênticas, e as alterações locais foram preservadas.
Confira o HEAD e o PR atuais; os SHAs abaixo continuam sendo referências históricas.

As fontes antigas Port_Steam/Port_Steam-claude, o contexto do diretório pai e
os pacotes/evidências dispersos foram recolhidos ao armazenamento privado de
recuperação `$HOME/.local/share/project-recovery/SteamZero`. Seus históricos foram
importados em `refs/recovery/20261026/`, sem merge de pesquisas nem publicação
dessas referências. O registro da coleção em `../.workspace`, relativo à raiz
do projeto, identifica a única raiz e os recibos privados de preservação.
Dados XDG, acervo, configurações pessoais, sessões de agentes e releases em
`/opt` permanecem nos destinos de seus respectivos owners; não são cópias fonte.

O ambiente `.venv` herdado foi preservado. Seus launchers foram ajustados à
nova raiz, sem recriação nem marcador fictício de ownership. O perfil foi
gerado pelos helpers existentes do bootstrap e mantém XDG separado e
`STEAMZERO_NO_DAEMON=1`. Para desenvolver neste host:

```sh
cd "$HOME/Projects/SteamZero"
. .steamzero-dev/env.sh
rtk proxy .venv/bin/python tools/run_tests_isolated.py tests/unit/test_bootstrap_dev.py -q
rtk proxy steamzero --help
```

`bootstrap-dev.sh --apply` preserva e recusa essa `.venv` não gerenciada;
não a apague, recrie ou marque como gerenciada para contornar a guarda.
Uma migração futura do ownership exige comprovação própria. Os comandos
de fonte acima não dependem dessa migração nem de autenticação administrativa.

A verificação posterior encontrou dependências globais misturadas à `.venv`.
O ambiente foi isolado in-place, desativando `include-system-site-packages`;
13 dependências ausentes foram acrescentadas pelo lock com hashes, sem recriar
o ambiente nem alterar pacotes globais. `pip check` passou. O runner também
passou a remover `PYTEST_DEBUG_TEMPROOT` herdado: essa variável desviava fixtures
para fora da árvore isolada e provocava erros de custódia entre filesystems.
Uma regressão com pytest filho real e 130 testes focados passaram após a correção.

O verificador oficial confirmou o backup privado já existente: 19.613 arquivos,
SHA-256 `270b21f2b95a36066d988ca1f9810c2c35814ca5b09429f14ae7adb53d98e374`.
O diretório privado de handoff e seu ensaio de restauração foram movidos de
`build/agent-runs/host-handoff-2026-10-24` para
`$HOME/.local/share/project-recovery/SteamZero/host-handoff-20261024`,
fora do alcance da limpeza normal de build. O arquivo e manifesto estão em
`private-backup/` nesse destino. A movimentação preservou o inode, sem recópia.
A proteção externa continua sem confirmação. Não restaurar por cima do perfil
pessoal nem publicar payloads, manifestos privados ou sessões no GitHub público.
Pacotes acima de 70.000.000 bytes permanecem manuais, inclusive quando divididos.

A retomada registrou 29 testes focados aprovados antes do ajuste de destino do
bootstrap, sem delta no state home pessoal. Os resultados do fechamento estão no
checkpoint existente de `docs/09-operations/evidence/2026-10-24-new-host-handoff/`.
Fonte, fixtures/offscreen, release instalada e hardware mantêm aceites distintos.
A release apontada por `/opt/steamzero/current` foi somente consultada, não alterada.
A próxima entrega de produto continua sendo reproduzir o gap R3 descrito ao fim
deste documento; esta organização não fecha gameplay ou prontidão instalada.

Este é o ponto de entrada atual. O host e o disco antigos deixarão de estar
disponíveis. O código e este diagnóstico devem ser recuperados do
[GitHub](https://github.com/Misael-art/steam-zero/tree/codex/product-recovery-2026-10-16),
branch `codex/product-recovery-2026-10-16`. Não dependa de caminhos locais de
uma conversa Codex para recuperar arquivos. Dados pessoais têm uma pendência
de cópia externa separada, descrita abaixo.

## Preparar o novo host

O bootstrap atual cobre **Linux x86_64**, com pré-requisito de Python de sistema
3.11 ou superior. Há planos mínimos para Ubuntu/Debian e Arch/Manjaro/BigLinux;
outros sistemas/arquiteturas precisam de adaptação, sem executar assets x86_64.
Ubuntu 24.04 atende ao Python inicial; versões anteriores não são presumidas.
São necessários internet, Git, make, certificados, curl, 4 GiB livres para o
ambiente e, para testes, pelo menos 3 GiB de RAM disponíveis e 8 GiB livres.

Baixe [`bootstrap-dev.sh`](https://github.com/Misael-art/steam-zero/blob/codex/product-recovery-2026-10-16/bootstrap-dev.sh)
no novo host, examine o arquivo e execute como usuário comum. Exemplo, se curl
já estiver disponível:

```sh
curl --fail --location --proto '=https' --tlsv1.2 \
  https://raw.githubusercontent.com/Misael-art/steam-zero/codex/product-recovery-2026-10-16/bootstrap-dev.sh \
  --output bootstrap-dev.sh
sh bootstrap-dev.sh --system-plan --ui
```

**Apenas o operador, no host novo vazio**, pode executar a preparação inicial
dos pacotes de sistema. Isso pode abrir autenticação da distribuição; o agente
não deve executar essa etapa nem pedir senha sem nova direção. O comando abaixo
inclui Qt nativo no Arch/Manjaro; no Ubuntu/Debian prepara o núcleo de
desenvolvimento, com o limite visual descrito adiante:

```sh
sh bootstrap-dev.sh --apply --system-packages --ui
```

Se os pré-requisitos já existem, use `sh bootstrap-dev.sh --apply`, sem a opção
de pacotes. O wrapper baixado fora do repo cria **um único checkout**, preserva
o histórico e busca main. Recusa destino existente; nesse caso continue pelo
wrapper dentro do checkout, sem apagar ou clonar outra árvore. Diretório padrão:

```sh
cd "$HOME/Projects/SteamZero"
. .steamzero-dev/env.sh
rtk proxy sh bootstrap-dev.sh --plan
rtk proxy sh bootstrap-dev.sh --apply --check
rtk proxy sh bootstrap-dev.sh --apply --test core
```

`--apply` baixa apenas ferramentas ausentes, verificadas por SHA-256/tamanho em
`tools/dev-bootstrap.lock.json`: uv, RTK e GitHub CLI. Usa Python gerenciado
3.14.7 e `requirements-dev.lock` com hashes; ferramentas existentes são
reutilizadas e não atualizadas globalmente. A reexecução verifica dependências
e não reinstala o lock inalterado. `.venv` sem ownership é preservada/recusada;
não a recrie para passar o bootstrap. Leia o erro e registre a situação.

Tudo fica no checkout: `.steamzero-dev/` para ferramentas, Python, cache e
perfil XDG; `.venv/` para dependências; `build/agent-runs/` para logs e cobertura.
Não há alteração do shell global, serviço em background, emulador, boot ou
release em `/opt`. Entry points do fonte são wrappers locais, sem build de
wheel. Carregue `env.sh` em cada terminal de desenvolvimento; o perfil é vazio,
isolado dos dados pessoais, e `STEAMZERO_NO_DAEMON=1` é explícito.

### UI e gate visual

Qt nativo exige `qt6-declarative`, `qt6-base`, `qt6-svg`, fontconfig, FreeType e
HarfBuzz no Arch/Manjaro. O wrapper não sincroniza bases nem faz upgrade parcial
de pacotes: se o repositório da distribuição estiver obsoleto, o operador deve
resolver sua atualização conforme a política da distribuição. Não instale todas
as plataformas/emuladores para desenvolver uma capacidade.

Ubuntu/Debian não recebem promessa de equivalência visual pelo Qt nativo. O gate
de pixels usa **Qt 6.11.2** e a imagem por digest definida em
`.github/workflows/ci.yml`, com contrato em
`ci/qml-visual/environment.lock.json`. Use o CI canônico para essa prova; não
atualize goldens para acomodar outra distro. `--test core` exclui os testes
marcados visual; skips de harness por Qt ausente continuam sendo skips. Para
testes completos num ambiente Qt apropriado use `--test full`; isso não
transforma um ambiente nativo diferente na imagem canônica. Veja
`ci/qml-visual/README.md` para execução em container, se o host já tiver esse
recurso autorizado. O bootstrap não instala/configura Docker ou grupos.

## Estado preservado e alcance das provas

| Camada | Checkpoint |
|---|---|
| Linha de continuidade | `codex/product-recovery-2026-10-16`; base de assunção `744d300bf1672275ce15c08cf2fe44d31d067ab1` |
| Main anterior ao handoff | `ad742ca3515f794fe285d42060708835cb09fb91`, PR [267](https://github.com/Misael-art/steam-zero/pull/267), oito jobs verdes no run [40088910465](https://github.com/Misael-art/steam-zero/actions/runs/40088910465) |
| Host antigo instalado | `2.0.0rc1-59ecc2d8f0f6`, fonte `59ecc2d8f0f66e27ce9aefa1dd7656451a610997`; CLI/daemon convergentes, schema 23 e idempotência verificados |
| Rollback antigo | `2.0.0rc1-3f87657c0a6c`, não ativado; não existe implicitamente no host novo |
| R2 posterior à instalação | Correção de alias `year` não sobrescrever `releaseDate`, integrada no PR 267; não instalada |
| R3 neste lote | Prontidão autenticada e preparação explícita nos detalhes do Launcher, estado indeterminado real, erro/retry, sem spawn; fixtures HTTP/QML, sem prova instalada |
| Bootstrap neste lote | Planos e testes de preservação/hash; criação e reexecução de ambiente descartável com dependências reais, sem pacotes de sistema; não equivale a ensaio de SO vazio |

O host antigo apresentou doctor degradado: nove backups e nove journals órfãos
preservados, input Deck sem prova e inspeção do boot direto sem permissão. A
evidência anterior de R0/R1 cobre interface, NES/Amiga e reabertura com perfil
sem daemon; não prova gameplay, controle, toque, Deck ou a jornada completa.
Veja `docs/09-operations/evidence/2026-10-23-r2-launcher-data/` para recibos.

A integral R3 iniciada às 11:05:54 UTC perdeu sessão, log e cobertura em `/tmp`;
seu resultado é **desconhecido, não aprovado**. As focadas anteriores 64+14 e as
posteriores 16+29 estão preservadas com seus alcances. Os resultados finais
deste handoff ficam em `docs/09-operations/evidence/2026-10-24-new-host-handoff/`;
essa evidência e o PR prevalecem sobre anotações antigas de processo ativo.

## Dados privados: recuperar exige cópia externa

Foi criado um arquivo local privado de **3.351.864.629 bytes**, 19.613 arquivos
e 15 snapshots SQLite pela API de backup (inclui WAL commitado), com SHA-256:

```text
270b21f2b95a36066d988ca1f9810c2c35814ca5b09429f14ae7adb53d98e374
```

Origem no host antigo:
`build/agent-runs/host-handoff-2026-10-24/private-backup/`.
Inclui dados, estado, configuração do SteamZero e o pacote de continuidade de
21/10. Inclui manifesto privado por arquivo, permissões restritas e um resumo
público sem caminhos de jogos. A restauração foi executada em staging novo,
separado dos dados reais; o recibo fica na evidência do handoff.

**Cópia externa ainda não comprovada.** As ferramentas desta sessão não oferecem
upload confirmado para armazenamento persistente do Codex. Dropbox/Drive foram
sugeridos, mas nenhuma conexão/upload foi comprovada. Links para arquivos locais
no Codex não salvam o disco. Antes de abandonar o host, copie **o diretório
private-backup inteiro** para armazenamento privado externo, baixe novamente e
execute `verify`/`restore`; registre destino e hash lido de volta. Nunca coloque
esse arquivo, manifesto privado ou credenciais no GitHub público.

ROMs do acervo, BIOS e saves externos aos diretórios do SteamZero **não estão
nesse arquivo**. `~/emulation/bios` tinha aproximadamente 681 MiB e o acervo
histórico era de aproximadamente 341 GB. Não foram encontrados diretórios de
saves conhecidos em `~/emulation/frontend`; isso não prova ausência de saves em
outros emuladores. Inventarie/copiei esses dados separadamente para destino
privado se precisar deles. Cache, `.venv`, `/opt`, chaves SSH/GPG e login Codex
não são migrados. O desenvolvimento do código pode continuar sem esses dados;
a biblioteca pessoal não será recuperada apenas pelo Git.

Depois de obter a cópia no host novo, sem restaurar sobre dados existentes:

```sh
rtk proxy .venv/bin/python tools/export_host_handoff.py verify --directory /caminho/privado/private-backup
rtk proxy .venv/bin/python tools/export_host_handoff.py restore \
  --directory /caminho/privado/private-backup --destination /caminho/novo/staging
```

O staging contém `data/`, `state/`, `config/` e `continuity/`. Inspecione antes de
qualquer adoção: caminhos absolutos do acervo antigo precisam de mapeamento
controlado, preservando IDs, preferências e mídia. Não faça substituição global
de caminhos, downgrade do schema 23 ou cópia cega sobre o perfil novo.

## Próxima entrega concreta

**Prioridade vigente — plataforma de temas, 30/10/2026:** checkpoint técnico
`e7bb579cda1e549a5f287b06bb3b9731dea72f25` aprovado antes da wheel exigida na seção 22.5.
Integral: 7117 passed/48 skipped/19 warnings/2326,94 s; supervisor 0, sinais vazios,
fontes/testes e perfil inalterados. Cobertura 85,70961552128492% contra
85,66169677501884%, oito hashes e guardas críticos preservados. Runner agora
encerra/aguarda pytest e conclui a guarda de estado no cancelamento; fixture
Cast restaura sinais e não depende da ordem. Ausência de DISPLAY desta tarefa
foi reproduzida; Xvfb privado já instalado validou as mesmas 20 fixtures Qt e
65 casos de interface. A origem do sinal externo histórico ao RTK segue desconhecida.

[Evidência e recibo](../../09-operations/evidence/2026-10-03-journey-engine-preview/README.md#checkpoint-técnico-aprovado--e7bb579c).
Fechar documentação, push nominal/PR #268/SHA remoto e registrar novo CI, sem
repetir integral entre microedições documentais. Depois, assumir prospectivamente
os claims necessários e implementar a wheel nativa genérica, biblioteca canônica
com masters preservados, receitas e movimento, round-trip e mesmo consumo no
Launcher. Não criar controles exclusivos do demo, outro catálogo/executor ou
importar acervo pessoal em massa. Essa wheel ainda não foi entregue.

Continuar pelo perfil e runner oficiais. Nesta tarefa sem DISPLAY, a invocação
validada usa `rtk proxy xvfb-run -a -s '-screen 0 1920x1080x24 -nolisten tcp'` envolvendo
`.venv/bin/python tools/run_tests_isolated.py`, sem alterar o desktop ocupado.
Preservar a `.venv` e as guardas de 3 GiB/8 GiB; uma operação pesada por vez. Sem auth,
instalação privilegiada, release, merge, deploy ou boot. Os aceites de sessão/R3,
prova instalada e hardware abaixo conservam suas pendências independentes.

### Histórico de próximas ações anteriores a este checkpoint


**Seguimento de cobertura do retorno — 30/10/2026:** teste
`0749d8e80ad8c97e422e81883181f735ca1fdd2b`. A fonte de produção continua idêntica ao checkpointf3139596,
árvore src c987db69ad965f9ef344e47500337b4709d0d9e9; produto Launcher integrado em `f6738ec4`.
CI40997943230 teve oito jobs aprovados, mas o comparador adicional coreCI caiu
85,485453%<85,486462% da baseac41c04c. Artefato original preservado; não reexecutar
para tentar obter um número favorável nem usar a base menor.

Testes agora usam volumes SATA/NVMe/MMC sintéticos e mantêm provider até fim
observado do handler HTTP. Um heartbeat real antecede desconexão na escrita;
relógio da fixture só virtualiza a espera, sem alterar produção ou prazos5s.
76 focados/37,34s;9casos5x/45 aprovações;4 casos novos. Integral do seguimento7.073 passed/48 skipped/0 failed/19 warnings/2.762,51s; runner/observador0, signals vazio,2.774,28s monotônicos. Cobertura integral85,658854% >=85,650326% da integral anterior, delta+0,008528pp.
Arcos críticos presentes,9 hashes, estado pessoal preservado, Ruff736/mypy307/
independence/boundaries/status verdes. Sem promoção de eixos ou aceite físico.

Fechar documentação e publicar checkpoint do seguimento/PR268; conferir remoto,
novo CI terminal e artefato coreCI contra a mesma base aprovada, com arcos críticos.
O resultado remoto será registrado no PR, sem commit circular. Sem instalação/
auth/release/merge/deploy/boot; host somente readlink59ecc2d8f0f6, runtime/rollback
não revalidados. Causas do SIGTERM anterior e episódio Saves seguem abertas.

Próximo baseline seguro: seção de origem inteira removida ou catálogo vazio antes da reabertura após closed com GET perdido. A projeção HTTP já cobre esses destinos; falta percorrer o Qt com resposta ausente e comprovar foco utilizável. Na Home vazia, Enter deve acionar a recarga existente library.add/library.retry pelo _retry, mantendo zero launches/recoveries automáticos e a referência canônica exata. Registrar comportamento antes de presumir defeito; reutilizar mapa/domínio e canais existentes, sem novo catálogo ou writer. Após carregar .steamzero-dev/env.sh: rtk proxy env -u PYTHONPATH .venv/bin/python tools/run_tests_isolated.py tests/integration/test_launcher_app.py tests/integration/test_launcher_owner_loss_qml.py tests/integration/test_launcher_focus_bootstrap.py -q. Manter claims e integração compartilhada por último; não editar domínio reservado sem handoff prospectivo. V1, Steam sem recibo, provas/contextos ausentes, outro boot/namespace e instalação/hardware continuam independentes; GAP-AURA-LAUNCHER-SESSION-ACK-LIFETIME aberto. Sem instalação/auth/release/merge/deploy/boot.

Blocos seguintes são históricos.

**Fechamento do retorno com jogo removido — 30/10/2026:** produto
`edcfc20256d574e068406c8ac8a15d729327e559` e integração compartilhada final
`f6738ec498ab0ccfbf6c5bccc6b4220695d8a5b2`. O modelo reutiliza restore_context para publicar
returnFocus/returnDiagnostics, sem alterar returnContext/launchRecovery, arquivo
owned ou linha canônica. Duas respostas closed perdidas e remoção do jogo antes
de reabrir retornam ao vizinho da seção de origem; gestos iniciam uma única
sessão nova desse jogo e seu término retorna ao cartão. Nenhuma adoção de latest,
outro catálogo/supervisor/schema ou edição do domínio reservado.

Baseline1falha/6,88s;93 focados +9 shell,10 novos. Integral7.069 passed/48 skipped/0 failed/19 warnings em3.096,25s. Runner e observador0, signals vazio; observador3.106,75s. Cobertura integral85,650326% >=integral85,647076% da baseac41c04c, delta+0,003251 ponto percentual.
Ruff736/mypy307/independence/boundaries/status verdes; sete hashes e estado
pessoal preservados. Primeira integral interrompida143/Qt-15 não conta como
aprovação; ES-DE original1passed/34,38s e retomada integral0, sem fonte/teste/
timeout alterados. A causa do sinal continua não confirmada. Seis PNGs fonte
Qt/offscreen no CHECKPOINT R3; sem prova instalada/hardware ou promoção de eixos.

Próximo baseline seguro: seção de origem inteira removida ou catálogo vazio antes da reabertura após closed com GET perdido. A projeção HTTP já cobre esses destinos; falta percorrer o Qt com resposta ausente e comprovar foco utilizável. Na Home vazia, Enter deve acionar a recarga existente library.add/library.retry pelo _retry, mantendo zero launches/recoveries automáticos e a referência canônica exata. Registrar comportamento antes de presumir defeito; reutilizar mapa/domínio e canais existentes, sem novo catálogo ou writer. Após carregar .steamzero-dev/env.sh: rtk proxy env -u PYTHONPATH .venv/bin/python tools/run_tests_isolated.py tests/integration/test_launcher_app.py tests/integration/test_launcher_owner_loss_qml.py tests/integration/test_launcher_focus_bootstrap.py -q. Manter claims e integração compartilhada por último; não editar domínio reservado sem handoff prospectivo. V1, Steam sem recibo, provas/contextos ausentes, outro boot/namespace e instalação/hardware continuam independentes; GAP-AURA-LAUNCHER-SESSION-ACK-LIFETIME aberto. Sem instalação/auth/release/merge/deploy/boot.

Fechar documentação e publicar um checkpoint/PR268, conferir remoto/CI terminal
no PR. Baseac41c04c teve CI40981206167 com oito jobs aprovados na primeira
tentativa, core85,486462%; comparar CI↔CI separado da integral local. Host só
readlink59ecc2d8f0f6, runtime/rollback não revalidados. Sem instalação/auth/release/
merge/deploy/boot. Blocos seguintes são históricos.

**Fechamento de sucesso closed após GET perdido e reinício — 29/10/2026:**
`a9a2e8edbf85b912a8a346bd2ca19949cfbe52e1`. O GET terminal conserva a referência v2 owned/recibo
confirmado até o próximo launch explícito validado. Duas bridges perdem as
respostas; a terceira restaura o mesmo cartão sem erro ou launch automático.
O owner de fixture permanece até o término natural. Não converte sucesso em
ORPHANED nem fabrica saída/tempo; registro canônico e contextos alheios intactos.
Migração explícita das assertivas de consumo v2; v1 one-shot independente.

Baseline1falha/1,50s;122 focados,17 novos. Integral7.059 passed/48 skipped/0 failed/19 warnings/2.490,81s; núcleo6.652 passed/48 skipped/407 deselected/19 warnings/746,04s. Runner e observador0, signals vazio. Core85,519153% >=CIverde85,478942% (base24b3dcb9/run40966373727/artifact12939315169) e >=core local85,514477%; integral85,647076% separada.
Ruff736/mypy307/independence/boundaries/status verdes, sete hashes e estado
pessoal preservados. Seis PNGs fonte Qt/offscreen no CHECKPOINT R3; sem prova
instalada/hardware ou promoção de eixos. Host só readlink59ecc2d8f0f6;
runtime/rollback não revalidados. Fonte/testes/commits/push/PR268 autorizados;
sem instalação/auth/release/merge/deploy/boot.

Próximo baseline seguro: catálogo alterado/jogo removido antes da reabertura após closed com GET perdido. Observar prova canônica exata, retorno a foco válido e zero launches automáticos; preferir vizinho da mesma seção conforme o contrato existente. Registrar primeiro o comportamento, sem presumir novo defeito, adotar a sessão latest ou criar outro catálogo. Após carregar .steamzero-dev/env.sh: env -u PYTHONPATH .venv/bin/python tools/run_tests_isolated.py tests/integration/test_launcher_restart.py tests/integration/test_launcher_return_cycle.py tests/unit/test_launcher_session.py -q. Reservar prospectivamente qualquer path adicional antes de editar. V1, Steam sem recibo, provas/contextos ausentes, outro boot/namespace e prova física seguem independentes; GAP-AURA-LAUNCHER-SESSION-ACK-LIFETIME aberto. Sem instalação/auth/release/merge/deploy/boot.

Publicar um checkpoint e conferir SHA remoto/CI terminal no PR268. A base24b3dcb9
teve CI40966373727 aprovado após única reexecução visual; primeira falha Saves
não reproduzida e causa não confirmada. Não tratar como corrigida, nem repetir
cegamente se recorrer. Blocos seguintes são históricos.

**Fechamento de GET terminal perdido e retomada do erro órfão — 29/10/2026:**
`997c3cd9391ae88960c7ba5797413140fc5acbe8`. A bridge retém contexto v2 owned e recibo exato
após failed/E-SESSION-ORPHANED, mesmo se o GET terminal se perder e houver novo
reinício. Leitura do contexto não consome/repara arquivos. O retry revalida
estado e identidade e só então consome o registro próprio; preserva contexto
alheio/substituído/ilegível, não fabrica notStarted nem dispara launch automático.
Mantém ausência de arquivo compatível com um novo pedido explicitamente validado.
Sucesso closed e outros erros não ganham esse aceite por inferência.

Prova:baseline1falha/1,04s;84 focados,18 novos. Qt/HTTP com duas perdas de GET,
terceira bridge restaura erro/foco, um retry por Enter e retorno. Integral7.042
passed/48 skipped/0 failed em2.297,92s; núcleo6.636/48/406 em613,21s. Core85,514477%
>=CIverde85,477196% (base490b4722,run40952684734,Python3.14). Ruff736/mypy307,
independence/boundaries/status verdes;5 hashes e estado pessoal preservados.
Cinco PNGs de fixture Qt/offscreen persistidos no CHECKPOINT R3; sem prova instalada
ou hardware. Nenhuma promoção dos cinco eixos; WORKLOG só recebe fechamento.

Próximo baseline seguro: término normal closed com GET terminal perdido e novo reinício, observando foco/contexto e zero lançamentos automáticos. Manter o owner de fixture até o término canônico; não converter sucesso em erro órfão nem fabricar exit/tempo. Reutilizar contexto, recibos e serviço existentes. Após carregar .steamzero-dev/env.sh: env -u PYTHONPATH .venv/bin/python tools/run_tests_isolated.py tests/integration/test_launcher_restart.py tests/integration/test_launcher_return_cycle.py tests/integration/test_emulation_session_lifetime.py -q. V1, provas/contextos ausentes, Steam sem recibo, outro boot/namespace e prova instalada/física permanecem independentes; GAP lifetime aberto. Sem instalação/auth/release/merge/deploy/boot.

Fechar documentação e publicar uma vez a continuidade/PR268; conferir remoto e
CI novo em estado terminal. O resultado remoto será registrado no PR. Host só
readlink59ecc2d8f0f6; runtime/rollback não revalidados. Blocos seguintes históricos.

**Fechamento da recuperação após perda do owner — 29/10/2026:** produto
`116815d118dc6f26dcf7d2f0960ba9761eaae8ae`; integração compartilhada por último
`7c63f4f079af0106e3d3fcb74e298a170637832d`. Depois de running confirmado, perda do owner
preserva jogo/descendentes. A sondagem exige identidades tipadas do mesmo
boot/namespace e grupo/sessão vazios; prova insuficiente permanece unknown.
Verificar sessão é explícito e usa o controlador/CLI/RPC existentes, guardando
identidade na transação. Marca failed/E-SESSION-ORPHANED sem inventar exit/tempo;
GET não reconcilia lifecycle. POST perdido é recuperado pelo GET canônico;
outro Enter cria uma única sessão nova e retorna ao mesmo cartão.

Prova:53 novos,116 focados/handheld; integral7.024 passed/48 skipped/0 failed
em2.247,58s, núcleo6.619/48/405 em617,84s. Core85,509905% >=85,431457% do
CIverde40906842436/base969933a1. Ruff736/mypy307/independence/boundaries/status
verdes,17 hashes/estado pessoal preservados. Um harness antigo indexava o retry
por posição; reprodução1falha, busca por nome mantendo assertivas e integral
final aprovadas. A passagem interrompida e a regressão parcial não são aprovação.
Cinco PNGs de fixture Qt/offscreen persistidos no CHECKPOINT R3, sem prova física.
Claim antigo do harness cedido à R3 após conflito de status, sem concorrência;
sequência registrada nos workstreams. Nenhuma promoção dos cinco eixos.

Próximo baseline seguro: recuperação canônica concluída, GET terminal perdido e outro reinício do Launcher. Observar mensagem/foco/contexto e zero lançamentos automáticos antes de alterar contrato; não inferir notStarted para jogo que já executou. Reutilizar contexto e serviço canônicos, sem outro supervisor/banco. Após carregar .steamzero-dev/env.sh: env -u PYTHONPATH .venv/bin/python tools/run_tests_isolated.py tests/integration/test_launcher_owner_loss.py tests/integration/test_launcher_owner_loss_qml.py tests/integration/test_launcher_restart.py -q. Registros sem prova tipada, outro boot/namespace, perda antes de running persistido, V1, Steam sem recibo e prova física continuam independentes; GAP lifetime aberto. Sem instalação/auth/release/merge/deploy/boot.

Publicar o fechamento documental na continuidade/PR268, conferir SHA remoto e
CI novo em estado terminal. Host apenas readlink59ecc2d8f0f6; runtime/rollback
não revalidados. Os blocos seguintes são procedência histórica.

**Fechamento da recusa recuperável — 29/10/2026:** produto em
`e30bd4f98468e2077b077e97fdb9809deaab6dc5`; fixture CI em
`aed4856afd0c69922872d635b3ab1c33359dd038`. O owner que recusa uma tentativa
pré-alocada antes do spawn persiste failed com prova tipada e código registrado,
sem detalhe privado, tabela nova ou mudança do SQLite 23. A bridge reaberta
recupera a recusa exata, mantém contexto entre GET perdido e outro reinício e
consome somente seu contexto ao receber um novo pedido explícito validado.
Falta de prova permanece não confirmada; não há POST automático ou adoção por jogo.

Prova: 59 focados sem PYTHONPATH inicial, 26 casos novos; integral 6.971 passed,
48 skipped, zero failed em 2.067,19 s; núcleo 6.567/48/404, cobertura 85,464311%
>= 85,423695% do job Python 3.14 aprovado da base c9345cf1. Esse workflow
anterior teve sete jobs verdes e falhou nos dois testes visuais cujo subprocesso
dependia do perfil local. A reprodução sem PYTHONPATH e a fixture corrigida estão
no CHECKPOINT R3. Ruff check/format731, mypy306, independence/boundaries/status
passaram. Um núcleo interrompido por SIGTERM143 sem resumo ficou desconhecido;
a repetição supervisionada e a integral concluíram com o mesmo fonte. Sem
atribuir a causa do sinal ou promover runtime/hardware.

Próximo baseline seguro: encerrar apenas o owner de uma fixture depois de
confirmar running, preservar o jogo sintético e reabrir a observação antes/depois
do seu término. Não inferir closed/notStarted pela ausência de PID, criar outro
supervisor ou tocar o desktop/perfil do operador. Ler contratos/reconciliadores
existentes. Primeiro comando, após carregar .steamzero-dev/env.sh:
`env -u PYTHONPATH .venv/bin/python tools/run_tests_isolated.py tests/integration/test_launcher_restart.py tests/integration/test_launcher_refusal_restart.py tests/integration/test_emulation_session_lifetime.py -q`.
GAP-AURA-LAUNCHER-SESSION-ACK-LIFETIME, Steam sem recibo e instalação/prova física
seguem independentes e abertos. Sem instalação/auth/release/merge/deploy/boot.
Conferir CI do novo checkpoint publicado. Os blocos abaixo são procedência.

**Fechamento da retomada entre processos — 29/10/2026:** implementação em
`b9f190f7026bc0e064096f25adc6a3ac5e74558f`. Novos lançamentos de emulação
publicam contexto v2 owned com ULID pré-alocado, passado à CLI e ao lifecycle
existente. A bridge reaberta consulta somente a sessão exata por ID/jogo/owner,
com guarda de PID/start_ticks, preserva o foco e não faz outro lançamento.
Ausência/divergência continua não confirmada. V1 mantém consumo único; banco
permanece no schema 23. O término canônico consome somente o contexto próprio.

Prova fonte: 33 focados de retomada/lifetime, dois Qt/HTTP com processos distintos
e dois reinícios. Integral: 6.945 passed/48 skipped/0 failed em 2.197,55 s;
núcleo: 6.542/48/403 e cobertura 85,466579% >= CI verde 85,412847% da base
b55890b0, run 40845684020. Ruff check/format (730), mypy (306), independence,
boundaries e status-check passaram. Uma integral terminou com SIGTERM 143 sem
resumo e permanece desconhecida; a repetição supervisionada concluiu com saída
0 e mesmo fonte. Não se afirma a causa do sinal. Evidência no CHECKPOINT R3.

Próximo baseline seguro: recusa pré-spawn com resposta perdida após encerrar o
Launcher originador, sem linha canônica. Preservar a incerteza; não fabricar
notStarted ou permitir retry pela mera ausência de registro. Reutilizar fontes
existentes; não criar outro supervisor/banco. Primeiro comando, após carregar
.steamzero-dev/env.sh:
`.venv/bin/python tools/run_tests_isolated.py tests/integration/test_launcher_restart.py tests/integration/test_emulation_session_lifetime.py -q`.
GAP-AURA-LAUNCHER-SESSION-ACK-LIFETIME segue aberto nesses limites, para Steam
sem recibo e provas instaladas/físicas. Sem instalação, autenticação, merge,
release, deploy ou boot. Conferir CI do novo checkpoint publicado. Os blocos
seguintes preservam a procedência dos lotes anteriores.

**Atualização de 28/10/2026:** o gap abaixo foi reproduzido e corrigido em fonte
na continuação do PR #268, commits `d41923f4` e `eb39b4b6`. O loader descartava o archive recuperável; não foi
observada troca de ID. A projeção agora exige manifesto com hashes por entrada e
resolve um alvo base único no preflight compartilhado. Scan, preparo, rescan,
reabertura, erro e recuperação usam fixtures isoladas; LauncherMain também foi
exercitado em Qt/offscreen com o materializador real. Resultados e limites em
[CHECKPOINT R3](../../09-operations/evidence/2026-10-24-r3-launch-readiness/CHECKPOINT.md).
Prontidão/progresso do cartão foram entregues em fonte em `d9d8f42b`/`d93bae2e`;
consulta da bridge em `b4b7196d`, com retry preservando shell/contexto.

**Atualização de 29/10/2026:** ACK perdido com a bridge viva entregue em
`36e01f70`. A identidade criada antes do POST se vincula ao recibo do servidor;
leitura posterior recupera running/notStarted sem repetir POST automaticamente.
Apenas o último pedido aceito é retido nesta execução. Foco de erro/retry e
retorno foram verificados com Enter real. 145 integrações Launcher; integral
6.912 passed/48 skipped/0 failed em 2.857,35 s; núcleo 6.511/48/401 e cobertura
85,447227% >= CI verde 85,398687%. Gates estáticos/status aprovados. Uma integral
interrompida por SIGTERM ficou desconhecida; somente a passagem concluída conta.

CI da base `4c829a87`: oito jobs verdes no run 40831063419. Conferir o CI do
novo SHA publicado. Fonte Qt/offscreen com dados controlados; sem instalação.
Próximo lote seguro: reproduzir continuidade após recriar a bridge de fixture.
LaunchPlan.context_payload guarda só jogo/foco; não há clientRequestId persistido.
Usar contexto e estado canônico existentes antes de escolher migração; não adotar
sessão por nome/PID/gameId. GAP-AURA-LAUNCHER-SESSION-ACK-LIFETIME, Steam sem
recibo e provas instaladas/físicas permanecem abertos. O roteiro abaixo
permanece como diagnóstico histórico.


Feche primeiro o PR/checkpoint deste handoff conforme os recibos atuais. Depois
retome R3 com reprodução de `GAP-LAUNCH-PREPARE-GAME-ID-AFTER-RESCAN` em um archive
temporário. A leitura do código sugere que o problema pode estar na projeção do
alvo de execução, e não numa troca de ID: `EmulationController.prepare_game`
materializa e revarre, mas `_launch_preflight` ainda recusa a origem compactada;
`ArchiveMaterializer.inspect` pode continuar retornando `needs-extraction` mesmo
com marker. Isso é hipótese de diagnóstico, não reprodução concluída.

Pontos de entrada: `src/steamzero/controllers/emulation.py` (`prepare_game`,
`_launch_preflight`, `current_game`),
`src/steamzero/adapters/multidisc_materializer.py` (`inspect`, `prepare`) e
`tests/unit/test_multidisc_materializer.py`. Confira os paths no fonte atual.
Preserve o ID canônico do archive e seus metadados; resolva somente o alvo
efetivo no preflight compartilhado, usando ownership, fingerprint da origem,
manifesto e hashes das entradas. O marker atual não prova hash individual.
Recuse symlinks, divergências e seleção ambígua; multidisco exige o contrato C2,
nunca escolher arbitrariamente o primeiro arquivo. Reutilize materializador e
serviços existentes, sem novo catálogo/supervisor/jobs.

Instalação de produto em host vazio é outra pendência: o controlador conhecido
exige rollback instalado. **Não invente uma release anterior** nem copie `/opt`
para satisfazer preflight. Desenvolva no fonte isolado; trate suporte à primeira
instalação como entrega própria antes de uma ativação autorizada.

## Prompt para o novo agente

```text
Continue SteamZero no único checkout criado pelo bootstrap, na branch
codex/product-recovery-2026-10-16. Leia AGENTS.md, RTK.md e
docs/recovery/2026-10-16/RETOMADA-HOST-NOVO-2026-10-24.md; depois DIRECAO.md,
PLANO.md, catálogo de status e workstreams. Confira HEAD, PR e CI remotos.
Preserve mudanças e claims; um executor e um lote por vez, sem worktrees ou
branches por lote. Não peça senha nem inicie autenticação, sudo, release,
serviço ou boot até nova direção. Não recrie ambiente não gerenciado.
Carregue .steamzero-dev/env.sh; use rtk e o runner isolado, nunca pytest contra
dados reais. Diferencie fonte, CI, instalação, fixture e hardware. Resolva o
checkpoint de handoff que ainda estiver aberto; depois reproduza o gap da
preparação de archive indicado no documento, sem mudar a identidade do jogo.
Documente baseline, correção mínima, sucesso/erro/recuperação e leitura de volta.
No fechamento estável, gates integrais e cobertura equivalente, status coerente,
commits funcionais/documentais separados, push e PR governado, sem bypass.
Logs duráveis em build/agent-runs; WORKLOG append-only no fechamento. Backup
privado só é externo após upload e leitura de volta comprovados. Não promova
instalação ou gameplay a partir de fixtures. Prossiga no trabalho seguro elegível.
```


### Continuidade R3 — seção/Home vazia e guardas de leitura,30/10/2026

Fonte/testes `ed6064a3f7126e1ecfd34380e5b5c3c1260e8c47` e `b399ab21ddf73d0bd129053b6bd029ff634ccb25`, mesma branch/checkout/executor.
Baselines de seção removida, Home vazia e recarga503 já passaram com o
runtime de7bb07ea7; não se inventou defeito de produto. Três regressões Qt
adicionadas à jornada real existente, com contexto/linha terminal preservados,
recarga por teclado e um único novo launch somente por gesto quando há jogo.
Captura passa a salvar o snapshot QtTest validado; dez PNGs800×800 revisados.

Duas execuções integrais de teste passaram em comportamento, mas reprovaram
a comparação de cobertura:7076 e7078, ambos85,65601148428728%<85,65885412965305%,
por bitrot336 e depois resource_probe57. Exemplos JSON determinísticos e
snapshots públicos em proc_root temporário cobrem os guardas sem consultar
/proc real para essa prova. Fuzz64 e limiar85% preservados, fontes read-only.

Final:7088 passed, 48 skipped, 19 warnings in 2598.81s (0:43:18);85,66169677501884%>=85,65885412965305%, sem perdas por
módulo; runner/observador0, signals vazio. Ruff736/mypy307/fronteiras/
independência/status verdes,4 hashes e dados pessoais monitorados preservados.
Toda a produção continua na árvorec987db69ad965f9ef344e47500337b4709d0d9e9.
Sem instalação/auth/release/merge/deploy/boot ou promoção de eixos/gaps;
readlink59ecc2d8f0f6, runtime/rollback não revalidados. Fechar o checkpoint
documental e push/PR268; CI novo comparará a mesma base core85,49540202112085%
com guardas explícitos. Resultado terminal fica no PR, evitando SHA circular.

Próximo baseline seguro: repetir owner loss e recuperação órfã quando o jogo ou a seção de origem já não estão no catálogo. Confirmar que a observação/recovery usa o gameId/sessionId original, que resposta perdida não libera lançamento automático e que somente um gesto posterior abre o destino válido do domínio. Reutilizar a mesma jornada Qt/HTTP/CLI e os paths existentes; não presumir defeito nem editar launcher/session.py ou navigation.py reservados sem handoff prospectivo. Após carregar .steamzero-dev/env.sh: rtk proxy env -u PYTHONPATH .venv/bin/python tools/run_tests_isolated.py tests/integration/test_launcher_owner_loss.py tests/integration/test_launcher_owner_loss_qml.py tests/integration/test_session_recovery_identity.py -q. V1, Steam sem recibo, prova/contexto ausentes, outro boot/namespace e instalação/hardware continuam independentes; GAP-AURA-LAUNCHER-SESSION-ACK-LIFETIME aberto. Sem instalação/auth/release/merge/deploy/boot.

[Evidência, falhas preservadas e capturas](../../09-operations/evidence/2026-10-24-r3-launch-readiness/CHECKPOINT.md).


### Continuidade R3 — checkpoint intermediário órfão/catálogo,30/10/2026

Commits locais `89a2c7164af614c2a078335deec517e96df9a3aa` (seis novos percursos Qt) e
`8f5f2a89e02b4b66c439695ff51a01419feff1fc` (13 casos públicos determinísticos de bateria/processos).
59 focados/149,43s,6 capturas/63,96s;15 PNGs800×800/512.097bytes revisados.
Guardas:27 focados/1,59s e13x5/65 aprovações. Quatro hashes commitados,
produção c987db69ad965f9ef344e47500337b4709d0d9e9 inalterada, eixos/gaps preservados.

Primeira integral7094/48/0/2545,99s passou comportamento, mas cobertura
85,65601148428728%<85,66169677501884% reprovou. Perda em emulation9045/9046
e linux_runtime397/398; novos casos determinísticos cobrem essas linhas.
Diagnóstico restrito27/4,58s também reprovou limiar85% em20,26%; não conta
como gate. Logs/JSON before-guard-* e guards-focused-* preservados.

Segunda integral não iniciou: RAM2,3–2,6GiB por300s<3GiB do preflight,
helper75 antes do runner. Pedido de liberação de memória sem resposta; sem
processos alheios encerrados ou swap/guarda alterados. Estáticos e status verdes.
Sem push novo; remoto/PR268 permanecemfba166f8, CI anterior apenas histórico.
Novos commits ainda não constituem backup GitHub. Instalação/auth/release/
merge/deploy/boot não executados; runtime/rollback não revalidados.

Retomar apenas após MemAvailable>=3145728KiB e>=8GiB livres: uma integral serial/nice10 no runner isolado oficial, quatro hashes congelados, cobertura integral>=85,66169677501884% da basefba166f8 e guardas9045/9046emulation,397/398linux mais todos os anteriores presentes. Não repetir mesma fonte por sorte nem baixar base/limiar. Depois fechamento documental e um push nominal da continuidade/PR268, conferir SHA remoto e oito jobs terminais/coreCI>=85,50677260258396%. Sem instalação/auth/release/merge/deploy/boot; GAP-AURA-LAUNCHER-SESSION-ACK-LIFETIME aberto.

[Comando exato, históricos e capturas](../../09-operations/evidence/2026-10-24-r3-launch-readiness/CHECKPOINT.md).


### Foco expresso no Theme Studio —30/10/2026

Fonte/testes locais `40988da9fdf2cda16ef8256057392091dbcec23f`. O proprietário redirecionou a continuidade ao
Studio; Launcher permanece estacionado com integral/cobertura/push pendentes.
Assunção serial do workstream existente e handoff prospectivo de
src/steamzero/domain/theme_editor.py/tests/unit/test_theme_editor.py registrados.
Único checkout/branch/executor, sem outra instalação ou catálogo.

Defeito real: salvar tema apagava artes em subpastas, conservando referências
inúteis no manifesto. Baseline4 unitários falhos/1 aprovado e Qt com preview
indisponível depois do save/reopen. Salvamento agora reutiliza fs.iter_files,
preserva caminhos relativos e precedência exata de upload.100 testes de domínio
(7,46s) e3 Qt/HTTP (30,97s) passaram; nomes iguais em pastas distintas,
bytes/export/import, histórico, idempotência e leitura negada com retry.
Dois PNGs1100×900/230.857bytes revisados, fonte/offscreen/software, sem aceite
instalado ou de hardware. Uma coleta falhou por tratar retorno void de save
como booleano; logs e baseline posterior do produto preservados no registro.

Estáticos verdes,8 hashes commitados conferidos (4Studio+4Launcher). Integral
não iniciou:7 leituras/300s,2475856–2837792KiB<3GiB; helper75.
Sem push/CI novo; remoto/PR268aindafba166f8, commits locais ainda sem backup
GitHub. Sem instalação/auth/release/merge/deploy/boot; runtime/rollback não
revalidados. Eixos/gaps preservados. Erro de escrita/crash durante a publicação
existente não foi certificado por este lote de paths/leitura.

Checkpoint local Studio 40988da9fdf2cda16ef8256057392091dbcec23f:103 focados aprovados (100 domínio/7,46s+3 Qt/30,97s),2PNG230.857bytes revisados,8hashes commitados incluindo4 Launcher pendentes. Integral não iniciada:7 leituras/300s,2475856–2837792KiB<3145728KiB, helper75. Retomar após MemAvailable>=3GiB/disco>=8GiB: uma integral serial/nice10 no runner isolado, cobertura>=85,66169677501884% e guardas antigos/novos presentes, então checkpoint documental e um push nominal da continuidade/PR268/SHA remoto, CI terminal/core>=85,50677260258396%. Sem instalação/auth/release/merge/deploy/boot ou novo aceite físico. Próximo baseline só depois desse gate: falhas de escrita/publicação preservando tema anterior.

[Prova, capturas e comando exato](../../09-operations/evidence/2026-10-03-journey-engine-preview/README.md).


## Continuidade de02/11/2026 — mídia contextual, herança e publicação técnica

Executor serial na raiz canônica/branch de continuidade, base93fdc318, PR268
aberto em rascunho no snapshot público. O WIP de31/10 foi identificado pelo
workstream codex-central-executor e preservado na assunção; as correções desta
rodada não autorizam tratar sua origem como implementação nova do sucessor.
O [recibo atual](../../09-operations/evidence/2026-10-03-journey-engine-preview/studio-native-context.json)
e a seção final do README dessa evidência discriminam causa, correção, testes e
limites por recurso. Reutilizar os itens existentes e WS-STUDIO-DRAFT-HISTORY.

Foram implementados papéis comuns de mídia e fronteira de bindings/URIs,
texto literal sem fetch HTTP por markup, cor/alpha normalizados no renderer,
diagnóstico dos cortes16/32 e de eventos/easing não traduzidos, contorno nativo
por dilatação de alpha e demanda física de decode, transporte de herança
personalizada e recusa de apagar base com filhos instalados. A Central lê o
primário explícito do bundle e copia só o filho, preservando pais/revisões.
As baterias finais focadas foram131,54 e127 testes aprovados, com escopos e
sobreposição explícitos; não são um total de suíte integral.

A primeira integral foi cancelada controladamente em1157,71s para corrigir a
integração descoberta em revisão; exit143,1308 fontes e state pessoal13013
arquivos inalterados. A r2 terminou7219passed/48skipped/3failed/22warnings em
2989,55s: somente as três referências antigas de contorno falharam. Cobertura
85,75578539652244%>=85,72395128552097%;294 módulos inalterados sem perda de
linhas/arcos e171 guardas críticos aprovados. Essa rodada não é gate verde.

A orientação posterior do operador para prosseguir tratando pendências foi
registrada como autorização das três referências revisadas: commit1f6be082,
com imagens anteriores no histórico e mesmas tolerâncias/assertivas.22 testes
finais de pixels/contagem/contexto passaram em6,43s. Após r2, um teste Qt
reproduziu o rótulo usando contagem estimada apesar de falha de decode; a UI
passou a mostrar renderedCount (33 focados/2,33s). requirements-runtime.in foi
alinhado ao Pillow13 já pinado no lock; não houve upgrade de runtime.

R3 iniciada09:27:20UTC02/11 pelo supervisor existente, manifesto privado
build/agent-runs/continuity-20261102/tested-files-r3.json com1309 entradas.
Conferir resultado/coverage e hashes antes de fechar; não editar fontes nem
repetir a execução enquanto ativa. Commits locais:0cfd1b62CI,
fddf91c0domínio/herança/mídia,1f6be082referências. Integração compartilhada
aguarda gate final; nenhum desses commits foi enviado ainda.

O helper Git existente permitiu ler o log histórico sem iniciar login ou
persistir credencial: hostUbuntu26.04.1/image20261025.179.1 reutilizou
Python3.14.9 do cache montado dentro do container24.04.4 com
OpenSSL/libssl3t64 3.0.13-0ubuntu3.16. pip informa módulo SSL indisponível;
o log não traz o símbolo dlopen exato. A candidata fixa runner24.04 e verifica
ldd/ssl/sqlite/CA antes do pip, com backend pinado/hash-locked. CI candidato e
inspeção binária histórica continuam pendentes; não atribuir símbolo não visto.

A release apontada continua2.0.0rc1-59ecc2d8f0f6; nenhuma instalação, rollback,
boot, merge, deploy, release ou interação no desktop ocupado foi executada.
Convergência de daemon/sessão e rollback não foram requalificados. Os dois
pacotes novos do lock de desenvolvimento entraram na .venv existente; nenhum
pacote global ou marcador fictício foi instalado. Backup privado externo segue
sem readback/restore comprovados, sem upload ou restauração por esta tarefa.

Após o checkpoint, conferir SHA/commits e resultado real no recibo antes de
publicar. Autorizações de instalação/boot não foram ampliadas. Reprodução de
timelines/eventos/easing/menu/som importados, associações integrais, todos os
consumidores de remoção, capacidades C0–C6 e aceites instalados/físicos continuam
nos itens respectivos, sem selo de paridade por cobertura de parser.

A orientação posterior exige fechar integralmente o pedido anterior antes de
ler/executar prompt-pos-entrega-revisao-visual.txt e adotar os nove mockups.
Essa revisão está enfileirada, sem frente concorrente. O fechamento deste lote
não encerra todas as lacunas do programa; prosseguir nas próximas elegíveis.

A inspeção exata do binário histórico tem dependência externa delimitada: asset
oficial Python3.14.9/linux26.04/x64,110.842.162bytes, SHA256
4e2490da062ec2e6d80da14bad1ea61820b04acea50719004f3599f76a5386d2.
URL, destino e comando de validação estão em historicalPythonBinary no recibo.
Nenhum download do arquivo foi iniciado: supera70.000.000bytes e deve ser
manual pelo operador; não fragmentar nem extrair por streaming para contornar
o limite. O hash do cache efetivamente usado no job antigo não foi registrado,
portanto versão/plataforma não certificam identidade byte a byte desse cache.


Atualização após R3: **7.221 passed,48 skipped,1 failed documental,22 warnings/
3.058,56s**, saída1, sem sinais,1309 entradas congeladas e estado pessoal
inalterados. Cobertura85,74876854203798%>=85,72395128552097%;171 casos críticos
passaram. Em294 módulos inalterados, duas linhas de retry SQLite(cache84/85)
não foram exercidas nesta rodada; não houve regressão agregada. A única falha
é test_committed_catalog_and_generated_views_are_consistent: atualizações desta
própria documentação durante a execução tornaram digests/visões obsoletos.
Corrigir e repetir somente a validação de status, conforme exceção explícita do
AGENTS§6; manter o resultado integral com saída1, sem chamar essa rodada de verde.

Depois da integral, o novo teste exclusivo de pixels RHI recebeu o mesmo guard
de seleção por backend dos testes RHI anteriores. A imagem canônica8b832 é de
software; sonda mínima nela reproduziu falha de inicialização OpenGL, sem baixar
imagem nova. Todas as assertivas e tolerâncias de pixels permanecem. Quatro
focados RHI passaram em7,66s com estado real preservado. Nenhuma fonte de runtime
mudou após R3. Manifesto público studio-native-context-tested-files-r3.json e
recibo discriminam o delta exclusivo de teste e os limites da prova.

A falha documental foi corrigida:13 testes oficiais de status passaram em19,86s,
estado pessoal inalterado, make status-check OK. RHI4pass/7,66s e software1pass/
3pulos explícitos/2,82s após o único delta de teste. Conferência pós-R3 confirma
que todas as outras entradas congeladas permanecem idênticas. Integração
compartilhada commitada por último em4236bde0f9e3f476eb9634861271ac3092b4c5dd.
Este é checkpoint de fonte: pacote não editable/Qt instalado e CI ainda pendentes;
WORKLOG de fechamento será acrescentado ao concluir o lote aplicável.


Aceite adicional do pacote não editable: wheel limpo do commit
1dbbdfa16be9e64ed515661a7d5e2a3cd7a35bc6,4.002.807bytes, SHA256
 d3b51a889420ddb1a82f031eec6552b2c2bdfaf2e503c3732947bf1f071441e9.
TLS/defaultCA, dependências somente binárias com hashes, instalação não editable,
pipcheck, versão, doctor, portas e2jornadas Qt passaram em78,96s.644 recursos
empacotados batem com o manifesto testado;237 módulos de aplicação vieram
exclusivamente do pacote instalado. Os percursos de teste existentes foram
reutilizados com os imports QML apontando ao pacote. Perfil/venv temporários
removidos e estado real inalterado. Quatro capturas adicionais08–11 revisadas.
Isto comprova pacote/Qt em perfil sintético, não ativação em/opt, acervo real,
gameplay, hardware ou desempenho. O TLS local usa OpenSSL3.6.4; Ubuntu exige CI.

Observação preservada: resposta GET/themes a cliente Qt já encerrado registrou
BrokenPipeError na bridge, sem reprovar os dois percursos. Tratar fechamento
controlado do cliente em próximo incremento; não apresentar transporte sem erro.
A revisão dos nove mockups permanece posterior ao fechamento integral do pedido
anterior. Nenhuma permissão de host foi ampliada.


## Checkpoint serial de consumidores e recuperação — 02/11/2026

Remoção e rollback que excluem um tema agora recusam preferência ativa, rascunhos
de tema/Jornada e dependências salvas/undo/redo; contexto desconhecido ou acima
do orçamento recusa sem apagar. GC inclui os manifestos anteriores do staging
no mesmo conjunto de digests vivos. Prévia de importação distingue manifesto
instalado de dados preservados, oferece confirmação explícita e permite reimportar
antes de desfazer a preferência. Planos antigos revalidam ID/versão; rollback
de preferência valida ownership. Busca e metadados permanecem texto literal;
cliente desconectado recebe diagnóstico fixo sem traceback ou token.

Domínio/testes0ab4bbc7, integração compartilhada5dbfda30 e documento980b477c.
Integral oficial7260passed/48skipped/22warnings/3310,94s, exit0;3747arquivos de
fonte/documentação e state pessoal13013arquivos inalterados. Cobertura com
branches85,75618340013686%>=85,74876854203798%;172guardas críticos passam
sem skips.301módulos inalterados: uma aresta incidental de saída do loop de
sessão não exercida; sem regressão agregada. Ruff742/mypy307, independência,
fronteiras e status passaram. Evidência/fechamento documental posterior validado
separadamente conforme AGENTS§6; a fonte continua idêntica ao gate congelado.

Wheel não editable980b477c,4.007.822bytes, SHA256
680ceefb55dd565e3867685b78c60cec3741eb9913b9b45dc924392d90479a3c:
9etapas e12jornadas aprovadas/88,88s,644recursos e237módulos exclusivamente
instalados; confirmação pela UI/HTTP/importador e rollback com readback em
1280x900 e840x900. Capturas12–13 e fontes exatas dos auxiliares preservadas no
recibo studio-native-context. As primeiras falhas pertenciam ao roteiro que
digitava antes do posicionamento do campo (width0); os registros permanecem,
sem alteração da aplicação nem redução de assertivas. Perfil/venv removidos e
state real preservado. O aviso DESKTOP-CLIENT-DISCONNECTED-001 foi observado
no encerramento Qt sem traceback, confirmando a correção do defeito anterior.

CI anterior41460758888 terminou success8/8 para head370b59e5. Checkout sintético
fcfe145d tem a mesma árvore20f30053855376b16d9d43fb59668278a9c21242; não houve
merge. Ubuntu SSL/CA/hashdeps/noneditable/pipcheck/smoke passou; cobertura core
85,53545616571003%>=85,50828822733423%, arquivos de cobertura com SHA conferido.
Isto fecha o bloqueio candidato SSL, não comprova o símbolo dlopen histórico.
O arquivo110842162bytes continua manual e não foi baixado.

Host59ecc2d8f0f6 intacto, rollback/runtime/hardware não requalificados; sem login,
senha, instalação de host, boot, merge, release, deploy ou backup privado enviado.
O push limpo deste incremento reutiliza PR268, e seu próprio CI ainda deve ser
conferido. Seguem elegíveis proveniência de rollback, associações canônicas,
composição/autoria ampliada e executor de playback importado;9mockups seguem
posteriores ao pedido original.


## 2026-11-03 — recuperação com vínculo à operação

Fonte f7d2d2cc e integração CLI eb41577f. O checkpoint R4 aprovou 7.308
testes, com 48 skips e cobertura de 85,7842796%. O wheel b183a3fe passou
em nove etapas e 58 casos com perfis descartáveis, incluindo a aplicação
Qt e leitura de volta. A release observada em /opt permanece
2.0.0rc1-59ecc2d8f0f6. Ativação e hardware aguardam aceite próprio.
[Recibo e evidências](../../09-operations/evidence/2026-10-03-journey-engine-preview/studio-native-context.json)

O próximo lote do pedido original é o vínculo de fontes canônicas a jogo e
papel de mídia pelo Studio, com leitura no Launcher e recuperação pela
transação existente. O catálogo de mídia e os masters preservados já existem.
Os nove mockups pertencem à revisão posterior.
