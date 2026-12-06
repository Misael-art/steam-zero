# AGENTS.md — Governança para agentes trabalhando neste repositório

Regras obrigatórias para qualquer agente (IA ou humano) atuando no SteamZero,
especialmente em trabalho paralelo. Cada regra existe por causa de um incidente
real; violar uma delas já quebrou o boot do host em produção.

## Retomada prioritária em host novo (2026-10-24)

Leia primeiro `docs/recovery/2026-10-16/RETOMADA-HOST-NOVO-2026-10-24.md`.
O proprietário perderá acesso ao disco antigo. Código, diagnóstico e próxima
ação devem estar commitados e recuperáveis pelo GitHub; arquivo local do Codex
não constitui backup externo. Dados privados nunca entram no repositório público.

No host novo, o único checkout autorizado é
`$HOME/Projects/SteamZero` (ou o destino explicitamente
escolhido pelo operador no bootstrap), mantendo a branch de continuidade.
Isso permite reconstruir o checkout depois da migração; não autoriza clones ou
worktrees adicionais neste host. Use o `RTK.md` do repositório como instrução
portável quando a referência externa antiga não existir.

`bootstrap-dev.sh` prepara desenvolvimento em `.steamzero-dev/` e `.venv`
gerenciadas. O operador pode iniciar `--apply --system-packages` **somente no
host novo vazio** para os pré-requisitos mínimos; `--ui` acrescenta Qt nativo
no Arch/Manjaro. Essa exceção de preparação inicial não autoriza o agente a
executar sudo, instalar releases, configurar boot ou solicitar senhas. Direção
mais recente: **não pedir senha nem iniciar autenticação até nova orientação**.
Ambiente existente sem marcador é preservado, nunca recriado para facilitar gates.
Não copie `.venv`, caches, serviços ou `/opt` do host antigo. Provas de instalação,
hardware e restauração externa continuam independentes dos testes de código.

## Direção vigente do produto desde 2026-10-16

Antes de planejar ou implementar UI, Launcher, temas, emulação ou experiências,
leia `docs/recovery/2026-10-16/README.md` e `DIRECAO.md` no mesmo diretório.
Essa direção registra a correção expressa do proprietário: **Central Desktop** e
**Launcher** são as duas superfícies; **Aura é o tema demonstrativo fullscreen**,
consumido pela Theme Engine. Ela prevalece sobre definições conflitantes de
“AURA UI” e “AURA Launcher” em documentos anteriores. `PLANO.md` ordena a
recuperação e `PROXIMO-AGENTE.md` define a próxima entrega concreta.

A ampliação da mesma data está em `CAPACIDADES-COMPONIVEIS.md` e
`ESTADO-E-EXECUCAO.md` nesse diretório: recursos publicados pelos serviços devem
ser componíveis pelo Studio em instâncias visuais, com ações e fontes tipadas.
Compartilhamento, multidisco, saves/replay, melhorias e periféricos não podem
ficar presos a um único menu. O catálogo de experiências por plataforma é
planejamento condicionado a evidência; não habilita capabilities de runtime.

Preserve IDs, preferências, contratos técnicos e evidências históricos até uma
migração explícita. A conclusão deste plano documental não promove capacidades
de runtime, instalação ou hardware. O catálogo `docs/status/items/` continua
sendo a fonte do estado atual; o baseline da recuperação é uma fotografia datada.

## Execução centralizada por orientação do proprietário em 2026-10-16

O diretório oficial de desenvolvimento é
`/home/misael/Projects/SteamZero`.
Leia `docs/recovery/2026-10-16/PROMPT-EXECUCAO-CENTRALIZADA.md` para assumir a
continuidade. O proprietário determinou um único checkout, um executor e um lote
funcional por vez. Não crie worktrees/clones de desenvolvimento ou branches por
lote. A regra geral de branch própria abaixo cede, neste programa, à assunção
serial da linha já existente, com procedência e handoff registrados. Workstreams
continuam registrando escopo e estado, sem exigir diretórios ou branches novos.

O proprietário autorizou implementar, preparar artefatos, instalar/atualizar e
testar os lotes deste programa na própria máquina. Ao assumir essa continuidade,
registre a autorização e a candidata concreta; não peça novamente permissão de
instalação a cada lote. Isso supre o pedido de build necessário à instalação.
A interação de UI para prova está abrangida, preservando dados e evitando entrada
no desktop ocupado. Senha, janela de teste e ação física do operador geram
pendência explícita e retomável. Preflights, tokens, CI, ownership e preservação
de dados permanecem obrigatórios. Autorização de instalação não concede push,
merge, publicação pública ou mudança de proteção remota; o prompt descreve o
checkpoint de main/CI e como tratar a autorização remota que faltar.

Este regime específico prevalece sobre instruções antigas de abrir nova branch
por agente ou de apenas preparar a prova física sem instalação autorizada.
Não se aplica a tarefas alheias ao programa, nem elimina o fluxo governado de
instalação e recuperação das seções seguintes.

## 1. Instalação no host exige autorização explícita

Por padrão, agentes não instalam nem revertem releases no host. A exceção é uma
autorização explícita do operador, na thread atual, para instalar ou atualizar o
SteamZero com `bigsudo`. Fora do programa de execução centralizada acima, essa
autorização vale somente para a release, branch e sessão indicadas; não se
transfere para outros agentes ou trabalhos futuros.

Quando autorizado, o agente pode executar exclusivamente `bigsudo
/usr/bin/python3 tools/install_host.py install/rollback ...` e as verificações
read-only necessárias. Continua proibido executar `sudo`, usar `bigsudo` para
comandos arbitrários, chamar `steamzero-host` para mutações ou editar diretamente
`/opt/steamzero`, `/usr/local`, `/etc` ou `/boot`.

O caminho preferencial é `tools/release_host.py`. Ele se localiza pelo próprio
arquivo, valida commit/bundle/rollback e gera os únicos argv privilegiados
permitidos acima. A automação não amplia autorização: `install`, `rollback`,
`cycle` e `publish` continuam exigindo autorização explícita na thread atual e
o token exato mostrado pelo comando. Falha de autenticação, CI, hash,
proveniência, convergência ou idempotência encerra o fluxo; o agente não continua
com comandos manuais equivalentes.

### Continuidade durante autenticação pendente

Uma instalação governada que permaneça aguardando aprovação interativa do
`pkexec` não deve paralisar o restante do trabalho. Se a autorização não for
concluída dentro de um timeout operacional curto (por padrão, 90 segundos), o
agente pode interromper somente a tentativa de instalação que ele próprio
iniciou, incluindo seus wrappers descendentes (`release_host.py`, `bigsudo`,
`pkexec` e `install_host.py`), usando os PIDs/PGID identificados na própria
execução. Não pode encerrar processos de terceiros, usar outro caminho
privilegiado, nem deixar uma tentativa sem supervisão que possa aplicar uma
release horas depois.

Após o cancelamento, o agente deve confirmar de forma read-only a release ativa,
o estado do serviço e `state audit`, registrar a tentativa como
`authentication-pending`/bloqueada e prosseguir imediatamente com tarefas
independentes que não mutem o host. A autorização posterior não é consumida
retroativamente: quando o operador aprovar, o agente retoma em um novo ponto de
checagem, repete os preflights obrigatórios e solicita/exibe um token novo para
uma nova tentativa governada. Nenhuma instalação é considerada concluída antes
de `current`, daemon, versão e convergência confirmarem a release esperada.

Esse mecanismo não reinicia, finaliza ou altera a sessão do KDE; também não
altera a exigência de que reboot físico e ações exclusivas do operador
continuem sendo feitos pelo operador.

> Incidente 2026-07-19: um agente de UI instalou uma release construída de árvore
> desatualizada (sem os entry points de Game Mode). O boot direto caiu no greeter
> por dois dias de trabalho. O preflight do instalador hoje bloqueia essa ativação
> (`recusando ativar release sem binários exigidos pelo boot direto ativo`), mas o
> bloqueio é a última linha de defesa — não substitui os preflights abaixo.

Antes de instalar ou reverter, todos estes preflights são obrigatórios:

- branch e commit de origem identificados, sem base obsoleta;
- quatro gates da seção 6 verdes no commit que será instalado;
- wheel e wheelhouse gerados de fonte commitada, com hash e entry points de boot
  conferidos; nenhuma release é construída de alterações não commitadas;
- release canônica vinculada ao `--source-commit` completo;
- inspeção do estado atual e confirmação de que os artefatos tocados têm os
  marcadores de ownership do SteamZero;
- plano de rollback conhecido antes da ativação.

O agente nunca contorna falha de preflight. Após a instalação, valida versão,
doctor, units e sessões de forma read-only. Reinicialização física continua sendo
ação do operador, depois que o agente declarar o host pronto para o teste.

## 2. Trabalhe só na sua branch e nos seus arquivos

- No programa centralizado, assuma serialmente a linha existente conforme a
  seção acima. Nos demais trabalhos, crie sua branch a partir da base indicada
  pelo operador e trabalhe SOMENTE nela.
  Fora da assunção serial autorizada, nunca commite em branch de outro agente
  nem em branch já mergeada.
- Respeite o escopo de arquivos da sua tarefa. Se precisar mudar algo fora dele,
  registre no relatório final em vez de editar.
- Arquivo compartilhado entre frentes (ex.: `desktop_dashboard.py`, QML consumido
  por múltiplas tarefas): isole a mudança em commit próprio, por último.
- Antes de delegar ou iniciar uma frente, registre/atualize o `workstream` em
  `docs/status/workstreams/` e leia `docs/ACTIVE-WORK.md`. Caminhos exclusivos
  não podem ser compartilhados por duas frentes ativas; arquivos compartilhados
  só entram no commit final de integração.
- Toda capacidade e toda alteração normativa precisa ter um item em
  `docs/status/items/` com escopo, evidência e próxima ação. Rode `make
  status-check`; não alegue estado a partir de um relatório, roadmap ou WORKLOG.
- `docs/WORKLOG.md`: não toque durante o trabalho; ao final, apenas ACRESCENTE a
  sua própria sessão de fechamento (nunca edite sessões anteriores). A reserva
  de início pertence ao workstream, não a um bloco provisório no WORKLOG.

## 3. Base atualizada é pré-requisito, não detalhe

Antes de começar, confirme que sua branch descende do tip atual da linha
principal de desenvolvimento indicada pelo operador. Sintomas de base obsoleta
neste repo (pare e peça rebase se encontrar qualquer um):

- `src/steamzero/__init__.py` com `__version__ = "0.1.0.dev0"`;
- `tools/install_host.py` gerando `"schemaVersion": 1` ou sem `--source-commit`;
- ausência de `src/steamzero/adapters/steam_boot.py` / `steam_session.py`.

> Incidente 2026-07-19: a branch `codex/ui-emulacao` estava sobre base obsoleta;
> o wheel construído dela não tinha a cadeia de boot. Build de árvore velha +
> instalação = host quebrado.

## 4. Não construa artefatos de release fora de pedido explícito

`pip wheel`, wheelhouse e manifestos são parte do fluxo de release do operador.
Agente não roda build de release "para testar" — os testes do repo não precisam
de wheel. Se um wheel aparecer em `dist/` no seu diff, remova-o do commit.

## 5. Artefatos de host têm dono único

- Instalador (`tools/install_host.py`) é dono de: `/opt/steamzero`,
  `/usr/local/bin|libexec|sbin` (symlinks), sessão em
  `/usr/share/wayland-sessions/`, units de usuário, polkit.
- `steam_boot` é dono de: unit oneshot do sistema, entrada GRUB, autologin SDDM,
  `/etc/steamzero/gamemode-user`.
- Todo arquivo publicado carrega marcador (`# SteamZero-Boot-Managed: true` /
  `X-SteamZero-Managed=true`) e o código recusa tocar arquivo sem marcador.
  Preserve esse padrão em qualquer artefato novo; nunca escreva remoção/troca
  de arquivo de host sem checagem de ownership.
- Nunca edite configuração de terceiros (`/etc/sddm.conf`, units alheias). Se a
  precedência do host vencer um drop-in próprio, mude a colocação do NOSSO
  artefato (lição do incidente SessionDir/BigLinux de 2026-07-18, ADR-0020).

## 6. Gates são inegociáveis — com checkpoint definido

Durante um lote vertical coeso, rode testes focados e determinísticos da área
alterada e `ruff check`/`ruff format --check` nos arquivos alterados. Um item
fechado é um slice utilizável e verificável, não cada arquivo, microedição ou
commit intermediário.

Quando o lote estiver funcionalmente estável, antes do commit funcional de
fechamento, execute uma vez os gates integrais:
`.venv/bin/python tools/run_tests_isolated.py tests -q`,
`.venv/bin/ruff check src tools tests`,
`.venv/bin/ruff format --check src tools tests`, `.venv/bin/mypy src`,
`make independence boundaries` e `make status-check`. Cobertura não regride.
Nunca enfraqueça ou delete um teste para passar; se um contrato mudou de
verdade, documente no commit qual e por quê.

Não repita suíte integral, build de release, `status-check` ou gates remotos
entre microalterações. Antecipe o checkpoint somente para mudanças de
bootstrap, empacotamento, host, segurança ou contrato transversal; quando um
teste focado indicar regressão fora do módulo; ou por pedido explícito do
operador. Se só uma visão ou digest gerado ficou obsoleto, regenere-o e rode
apenas a validação de status aplicável.

Push ocorre em um único checkpoint por lote: implementação completa, testes
focados verdes, gates integrais locais, status coerente, commits funcionais e
documentais separados e worktree limpo. Depois do push, registre branch, SHA e
run e avance para trabalho seguro independente. Consulte CI no estado terminal
antes de merge/release, por notificação ou quando não houver trabalho
independente elegível; não faça polling repetitivo.

> Incidente 2026-08-03: o CI aplicou `ruff format` por conta própria no PR #46
> (CONTROLS-E2E) porque o gate de formatação rodou só lá. `ruff check` não cobre
> formatação; rode `ruff format --check` antes de commitar.

## 7. Independência de projetos de referência (ADR-0019)

PhaseZero, RetroDECK e LinuxToys foram apenas pesquisa. Nenhuma referência em
código, string de UI, unit, path ou marcador. O gate `make independence` e
`test_runtime_independence.py` exigem a AUSÊNCIA da referência — não reintroduza
nem "só um comentário".

## 8. Falha degrada, nunca trava

Qualquer caminho novo de boot/sessão deve terminar, no pior caso, em greeter ou
desktop utilizável com causa registrada (journal/status/doctor). Tela preta,
loop de login ou falha silenciosa reprovam a mudança. Padrões existentes:
fallback de desktop em `steam_session`, backoff de autologin, `ExecStartPre` de
limpeza no unit, estado `unknown`/`permissionDenied` no `status()`.

## 9. Execução autônoma, entrega física e evidência visual

O padrão deste projeto é execução contínua, orientada a entregas reais. Uma vez
definidos o item, a branch e as autorizações necessárias, o agente avança sem
pedir confirmação entre etapas ou perguntar se deve continuar. Atualizações
intermediárias devem ser curtas e sempre informar: resultado observado, bloqueio
concreto (se houver) e próxima ação.

Cada item deve seguir este ciclo, sem pular etapas aplicáveis:

1. reproduzir o defeito ou registrar um baseline verificável;
2. identificar a causa raiz e implementar a menor correção completa;
3. executar testes focados durante a investigação e os gates integrais da seção
   6 no checkpoint de fechamento do lote;
4. criar commit funcional isolado e fazer push apenas da branch autorizada;
5. acompanhar os gates remotos e, quando a thread atual autorizar explicitamente,
   publicar a release pelo fluxo governado;
6. instalar no host real somente conforme a autorização, o token e os limites da
   seção 1, sem atalhos ou mutações manuais equivalentes;
7. validar a experiência real no artefato instalado, incluindo os fluxos de
   sucesso, erro e recuperação aplicáveis, idempotência, preservação de dados e
   versão efetivamente ativa;
8. registrar evidência física, atualizar status e documentação, criar o commit
   documental isolado e fazer push da branch autorizada;
9. avançar imediatamente ao próximo item elegível.

Push, publicação, instalação, rollback e qualquer outra ação externa ou
privilegiada não são implicitamente autorizados por esta seção. A autorização
deve vir do proprietário, com o escopo definido pelas seções anteriores; a
continuidade centralizada segue a autorização específica acima. Depois de
concedida, o agente não volta a pedir confirmação entre
passos já abrangidos; tokens de confirmação continuam sendo obtidos e usados
exatamente como o fluxo governado exigir. Sem autorização, o agente conclui tudo
o que for seguro até os gates e o commit local, registra o bloqueio exato e não
simula nem alega entrega física.

Não repita a suíte integral por cautela entre observações do mesmo ciclo. Se uma
falha de infraestrutura se repetir após uma tentativa, trate-a como defeito
reproduzível: teste focado, causa raiz, correção mínima e prova antes de retomar o
item. Um item cuja validação física falhou permanece aberto e volta ao início
desse ciclo; não avance apenas porque os testes automatizados passaram.

Cada etapa fisicamente entregue deve conter ao menos uma captura PNG do resultado
funcional real da release instalada. Quando aplicável, inclua também evidência do
erro controlado e da recuperação. A captura principal deve aparecer no relatório
da etapa e os arquivos devem ficar no diretório de evidências do item, com nomes
ordenados como `01-baseline.png`, `02-entrega-funcional.png` e
`03-recuperacao.png`. Mostre junto a versão/release ativa por evidência verificável
e remova ou oculte tokens, segredos e dados pessoais antes de persistir qualquer
imagem ou registro.

O agente só deve pausar por dependência realmente externa: autorização ainda não
concedida, token obrigatório, ação física exclusiva do operador (como reboot),
segredo indisponível, decisão de produto materialmente ambígua, risco destrutivo
fora do escopo ou bloqueio externo comprovado. Quando houver outro item seguro e
independente no mesmo escopo, registre o bloqueio e prossiga nele autonomamente.

## 10. Superfícies e dimensão da plataforma de temas

Antes de trabalhar em temas, UI, Launcher, scene graph, assets ou efeitos, leia
obrigatoriamente `docs/recovery/2026-10-16/DIRECAO.md`. Consulte também
`docs/01-product/AURA-SURFACES.md` e `docs/01-product/THEME-ENGINE-AND-STUDIO.md`
pelos contratos técnicos e evidências, aplicando a tabela de definições superadas
da direção vigente. **Central Desktop**, **Launcher**, **Theme Engine**,
**Theme Studio** e o tema **Aura** têm aceites independentes. Código, teste,
instalação ou captura de um deles nunca promove o estado de outro. Aura deve
executar pelo contrato público de temas fullscreen; a preferência visual da
Central deve ser independente da seleção de tema do Launcher.

A filosofia normativa é **“renderize, não edite”**: o pacote guarda o asset-fonte
e uma receita declarativa; variações de cor, contorno, máscara, composição e efeito
são produzidas pela engine e apenas cacheadas. Não aceite múltiplos assets
pré-editados como substituto de uma capacidade prometida pela engine.

O esclarecimento expresso do proprietário de **30/10/2026** está na
[seção 22 de THEME-ENGINE-AND-STUDIO.md](docs/01-product/THEME-ENGINE-AND-STUDIO.md#22-definição-consolidada--30102026),
de leitura obrigatória antes de alterar Studio, assets, importação ou execução
de temas. Temas nativos primeiro; compatibilidade RetroFE/ES-DE deve reproduzir
seus recursos pelo mesmo motor SteamZero. Biblioteca canônica compartilha masters
sem cópia por tema; wheel monocromática/colorida e demais variações usam receitas
não destrutivas. Autoria genérica pela interface, resposta do motor por recurso
e fidelidade/fluidez comprovadas fazem parte do aceite. Não reduzir esse objetivo
a importação parcial, troca de arquivos pré-editados ou execução do frontend
original. Preview e Launcher consomem a mesma revisão de tema/Jornada, com
contextos e perdas explícitos. Requisitos não são capabilities já entregues.

Liberdade criativa não amplia a fronteira de confiança. Tema de terceiros não
executa QML, JavaScript, Python, shell, binário, biblioteca ou shader arbitrário;
usa somente scene graph, bindings, componentes e effect nodes allowlisted. Toda
afirmação de desempenho GPU, FPS, memória ou fidelidade visual exige medição no
hardware e na release indicados, nunca inferência de teste offscreen.

## 11. Ao terminar

Relatório final com: tabela item→commit→testes que provam; o que ficou fora de
escopo e por quê; ações de host executadas, release ativa e rollback disponível;
e os passos que ainda exigem o operador (especialmente teste físico de boot).
Atualize o item de status, regenere `docs/STATUS.md` e `docs/ACTIVE-WORK.md` e
então acrescente o fechamento ao WORKLOG. Push apenas da SUA branch; nunca force
push.

## Coleção Projects: organização e continuidade — 2026-10-26

- Siga a [política comum](../AGENTS.md), especialmente §§5–10, e o [registro central](../.workspace/projects.json). A raiz única neste host é `/home/misael/Projects/SteamZero`. Fontes e evidências antigas foram reunidas como material privado de recuperação; não são checkouts de desenvolvimento. Não criar clones, worktrees, versões alternativas ou branches por lote.
- Este pedido autoriza recuperar, organizar, testar e fazer commit/push/PR dos incrementos revisados na branch de continuidade, com SHA remoto conferido. Preserva a restrição vigente de não iniciar autenticação, pedir senha ou executar instalação privilegiada, release, merge, boot ou deploy nesta recuperação. Reutilize helpers válidos e registre bloqueios concretos sem interromper o trabalho independente.
- Leia direção, handoff e catálogo de status antes de implementar. Central Desktop, Launcher, Theme Engine, Theme Studio e Aura mantêm contratos e aceites distintos. Reutilize os serviços e fontes de verdade existentes; não crie outro catálogo, executor, supervisor ou fluxo de instalação para contornar uma integração.
- Prossiga até entregar o lote integrado e verificável. Resolva escolhas reversíveis pelo contexto; não peça confirmação para editar ou testar o escopo autorizado, nem reporte microavanços. Comunicação cobre descobertas relevantes, bloqueios e entrega.
- Antes de operações pesadas, confira disco, RAM e carga. Uma suíte/build pesada por vez e inicialmente um ou dois jobs; logs em `build/agent-runs/`, ferramentas/perfil em `.steamzero-dev/` e um ambiente em `.venv/`. Preserve evidências, fontes, dados pessoais e consumidores de dependências compartilhadas. Limpeza exige owner, regenerabilidade e ausência de uso comprovados.
- A `.venv` herdada foi preservada, com caminhos dos launchers corrigidos e isolamento dos pacotes globais após a mudança de raiz. As dependências seguem `requirements-dev.lock`, com hashes; não recebeu marcador fictício de ownership. Use o perfil e o runner existentes para desenvolver. `bootstrap-dev.sh --apply` continua recusando ambientes sem ownership: não recrie a `.venv`, remova a guarda ou adicione marcador para fazê-lo passar. Migração do gerenciador exige verificação própria; isso não impede os comandos de fonte já validados.
- Rode testes focados durante a implementação e os gates da seção 6 no checkpoint apropriado. Documentação isolada exige revisão de diff, referências e status. Testes usam o runner isolado e dados controlados; registre fixture/offscreen, fonte, instalação e hardware separadamente. Não toque no perfil pessoal, desktop ocupado, acervo ou boot para produzir uma evidência.
- Confira branch, remoto, PRs e checks antes de trabalhar e publicar. Revise arquivos explícitos, segredos e tamanho; não use stage global sobre resgates nem envie referências privadas de recuperação. Reutilize o PR do mesmo objetivo, sem force push ou polling contínuo. Release exige marco, artefatos, gates e autorização própria; organização documental não gera release.
- Novo arquivo acima de 10 MiB exige revisão. Downloads acima de 70.000.000 bytes são manuais, inclusive pacotes divididos; registre origem, tamanho/hash, destino e restauração, priorizando o que libera desenvolvimento. `.gitignore` não é backup: dados e contextos privados exigem proteção separada e nunca entram no remoto público.
- Atualize o handoff/status existentes com SHA, testes reais, limites e próximo comando; WORKLOG permanece append-only. Encerre somente processos temporários próprios e mantenha as fontes antigas identificadas até a reconciliação comprovada.
