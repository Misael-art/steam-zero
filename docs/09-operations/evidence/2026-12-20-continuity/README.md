# Continuidade da jornada em 20/12/2026

## Checkpoints do RetroArch

Na implementação anterior, um slot 31 existente impedia a criação de
checkpoints mesmo com slots anteriores livres. O adaptador agora escolhe o
primeiro slot comprovadamente ausente. Arquivos vazios, diretórios e links
ocupam o destino e continuam preservados.

O teste `tests/unit/test_session_peripherals.py` verifica um link quebrado no
slot 0, um checkpoint no slot 31, gravação no slot 1 e recusa quando não há
destino livre. O canal de comandos é controlado pela fixture. A bateria focada
no runner isolado passou em 32 casos, com estado XDG antes e depois idêntico.
Também passaram sete casos de galeria e da rota de checkpoints. Ruff e
formatação dos dois arquivos passaram. Esta prova não verifica gameplay
ou a release instalada.

## PR histórico

A API pública do [PR 258](https://github.com/Misael-art/steam-zero/pull/258)
retornou `merged=true`, em 19/10/2026, com merge
`6475947c189f2d903b83f7f242a2c5ca535fb14c`. A próxima ação histórica de merge
foi reconciliada. Os aceites físicos permanecem independentes.

## Limites do host

O checkout e o remoto estavam em `50162e1f`. O PR 269 estava aberto em rascunho.
Os runs 50667209767 e 50667204430 retornaram `completed/success` nesse SHA.
O Fôlego recusou a capacidade integral de 1.560/4.500 MiB por RAM insuficiente,
paginação observada e histórico de temporários cheio. A reserva de RAM é
4.096 MiB. O gate integral deste incremento continua pendente. Nenhuma política
do Fôlego foi alterada e nenhuma carga externa foi encerrada.

`make independence boundaries component-lock capability-matrix` e
`make status-check` passaram. `folego jobs status --json` informou 1.024
registros para um limite de 256, em estado de revisão. O sensor indicava
62 °C e trip passivo de 100 °C na última consulta. O Fôlego exige nova
medição antes do gate.

O próximo ponto da auditoria é a seleção de checkpoints antes de iniciar
o jogo. A galeria atual usa o canal da sessão ativa. A reabertura pelo
Launcher com seleção de um checkpoint persistido ainda exige integração e
prova do estado efetivamente restaurado.

## Adição de diretório pelo Launcher

A ação da biblioteca vazia abre a Central no seletor de diretório existente.
O usuário escolhe a pasta e confirma pelo fluxo normal da Central. Ao retornar
ao Launcher, o catálogo canônico, a busca, as rotas de lançamento e as fontes
públicas da Jornada são relidos. Um índice anteriormente válido que fique
ilegível preserva o catálogo publicado e informa a falha.

Sete casos focados passaram no runner isolado, cobrindo os endpoints autenticados,
a abertura da Central, a atualização com inclusão e remoção, a preservação após
índice inválido e as fontes da Jornada. A execução posterior da CLI real para
as duas seções e da recarga passou em três casos. O estado XDG observado
permaneceu inalterado. Ruff e formatação passaram. O Qt 6 qmllint terminou
com código zero e avisos preexistentes nas áreas não alteradas. A seleção
nativa de pasta e a jornada visual ainda exigem prova com Qt em execução.

Na nova consulta, o Fôlego manteve `wait` por reserva de RAM, paginação e
histórico de temporários cheio. A RAM disponível observada foi de cerca de
3,5 GiB, com reserva de 4 GiB. Os gates integrais continuam pendentes.

## Revisão de checkpoints e anotações

A galeria do RetroArch agora inclui uma identidade derivada dos metadados
observados do arquivo. A seleção e a restauração recusam uma revisão trocada
mesmo quando o slot e o horário de modificação são iguais. Essa identidade
detecta mudanças de metadados do sistema de arquivos e não comprova o conteúdo
ou a compatibilidade com um núcleo.

O teste de migração expôs ainda uma falha na segunda gravação de anotações.
A escrita verificada exigia uma área de custódia e usava BLAKE2b para comparar
o arquivo. A correção fornece a área privada e calcula o mesmo digest. As
anotações antigas são preservadas na primeira edição da nova identidade.

Os dois testes de revisão e os dois testes de rota/operação existentes passaram
em execuções isoladas. A primeira tentativa expôs a falha de gravação descrita
acima. Uma tentativa anterior não coletou testes por nome incorreto. Ruff
passou. A seleção antes do lançamento e a confirmação pelo núcleo seguem
pendentes. O Fôlego voltou a informar `wait` para o gate integral.

## Temporários do runner

Neste host, `/tmp` é tmpfs e `/var/tmp` está no volume Btrfs. O runner
passou a aceitar `STEAMZERO_TEST_TEMP_PARENT` para selecionar um pai gravável
em disco com caminho curto. A raiz criada pelo `TemporaryDirectory` continua
privada. As verificações de isolamento e os limites não mudaram.

Os primeiros testes pequenos usaram o padrão anterior em `/tmp`. A execução
seguinte usou `STEAMZERO_TEST_TEMP_PARENT=/var/tmp` e passou cinco casos de
isolamento e checkpoints. Um teste inicial do padrão herdava a variável do
ambiente e falhou. A fixture agora a remove ao verificar o padrão.

A compatibilidade da galeria agora permanece desconhecida enquanto a origem
do núcleo não for registrada. A confirmação de gravação compara a revisão
completa do arquivo e exige uma observação estável, inclusive quando uma
substituição preserva o horário. Isso não comprova o conteúdo do estado no núcleo.
Os 34 testes do adaptador passaram com temporários em `/var/tmp`, assim como o
Ruff após a formatação.

## Resposta de restauração na interface

O Launcher e a Jornada mantêm a galeria aberta quando o adapter não confirma
que o núcleo restaurou o estado. A interface mostra a resposta do pedido para
que o jogador confira o progresso. A resposta do protocolo 1.22.2 pode ser
emitida mesmo quando a carga falha, portanto ela não serve como prova do núcleo.
Sete casos de integração QML passaram em execução serial e isolada, incluindo
os novos cenários de restauração sem confirmação. O estado XDG observado não mudou.

## Salvar antes de sair

A confirmação de saída da sessão oferece um checkpoint em slot livre quando
o adaptador informa disponibilidade. A opção exige confirmação explícita e
só solicita o encerramento depois da gravação confirmada pelo adaptador. Falha
ou ausência de slot mantém a sessão aberta. O identificador repetido devolve o
mesmo resultado sem repetir a operação. O fluxo de saída simples permanece.

Dois casos focados passaram em execução isolada, cobrindo a ponte e a superfície
QML. O qmllint e o Ruff passaram. A experiência física e a alternativa na Jornada
personalizada permanecem pendentes.

A Jornada personalizada também oferece salvar antes de sair quando há slot
livre e controle de sessão. O pedido atravessa o mesmo fluxo de confirmação e
checkpoint do OSD. O teste de integração confirmou a ordem de gravação e saída.
O prazo das operações de checkpoint passou a considerar a seleção de até 31
slots, com limite de 180 s no canal e 190 s na interface. Uma resposta perdida
informa que o resultado é desconhecido. Cinco casos focados passaram após
corrigir uma referência de ação fora do escopo no refresh da interface.

## Continuidade antes do lançamento

A página do jogo oferece a galeria e a ação Continuar. Continuar escolhe o
checkpoint mais recente cuja revisão do núcleo corresponde à observada na
gravação. Arquivos sem origem registrada permanecem com compatibilidade
desconhecida e podem ser escolhidos na galeria. Uma revisão de núcleo diferente
bloqueia a carga. A identidade usa caminho resolvido e metadados do arquivo do
núcleo, sem ler seu conteúdo. Ela não comprova que o núcleo aceita o estado.

A solicitação aguarda o conteúdo esperado no canal da instância, verifica
a identidade do processo e relê o checkpoint antes de enviar a carga. Uma
ação manual ou pausa cancela a solicitação inicial pendente. O OSD informa
quando a carga foi solicitada, falhou ou foi cancelada. A resposta do comando
do RetroArch não comprova a alteração do estado. O teste instrumentado foi
ampliado para verificar o quadro após a carga pelo controle de sessão.
A execução real desse teste permanece pendente.

A recuperação de backup exige confirmação e copia a versão verificada para
um slot livre sem substituir o backup ou os checkpoints existentes. A galeria
anterior ao lançamento mostra backups associados a slots e backups órfãos.
A recuperação cria uma versão sem
proveniência de núcleo até que haja uma gravação gerenciada posterior.

A rodada focada passou em 99 testes de controle, periféricos, galeria,
anotações e integração QML/HTTP. Um teste adicional da CLI passou. A rodada
anterior de 14 casos também passou. O estado XDG observado pelo runner permaneceu
inalterado. Ruff passou. O qmllint terminou sem erros e registrou avisos de
acesso não qualificado na galeria. O teste real instrumentado, os gates
integrais e o aceite físico seguem pendentes.

O Fôlego voltou a indicar espera para 260/128 MiB e 1560/4500 MiB. Foram
observados paginação ativa, outra carga local e histórico de temporários cheio.
A consulta maior também indicou RAM insuficiente após o pico. A execução
integral e a prova real foram adiadas. O teste histórico do RetroArch continua
sendo evidência da versão e ambiente em que foi realizado.

## Verificação final do delta

A primeira execução dos gates leves encontrou quatro violações de fronteira.
A cópia exclusiva foi movida para a porta de arquivos e a execução da CLI
para o adaptador de processos. O gate de fronteiras passou após a correção.
A rodada final passou em 104 testes focados, incluindo cancelamento de
restauração inicial, preservação de destino existente e recibo de recuperação.
A prova real instrumentada permanece sem execução nesta candidata.

## Biblioteca e derivados

A varredura retorna o identificador de uma tarefa com progresso e cancelamento.
Pedidos repetidos para as mesmas raízes compartilham a tarefa. O cache anterior
é preservado quando a tarefa é cancelada ou as raízes mudam. Alterações na
Central também solicitam a atualização em segundo plano. Uma atualização que
não pôde iniciar é informada após a alteração já salva.

Derivados de arquivos, conjuntos multidisco e pacotes Vita passam a registrar
origens e hashes dos arquivos publicados. A auditoria apresenta o grupo e sua
origem. A quarentena exige seleção explícita, confere os hashes e inclui o
manifesto para permitir rollback. As origens permanecem no lugar. Pacotes Vita
anteriores podem ser vinculados pela ação de empacotamento após comparação
integral dos membros com a origem. Arquivos divergentes são preservados.
Arquivos compactados previamente verificados podem registrar o vínculo ao repetir a ação.
Derivados sem vínculo comprovado permanecem fora da seleção automática.

Passaram 44 testes focados de derivados, biblioteca e varredura, e 52 casos da
Central com QML offscreen. Uma rodada anterior passou em 60 casos de varredura
e Central. Fronteiras, independência, component-lock e matriz de capacidades
passaram. A suíte integral, a prova instrumentada real e a validação instalada
continuam pendentes. Nenhuma alteração foi instalada no host.

Oito testes adicionais de aplicação, rollback e auditoria do controlador
passaram. O Ruff verificou todo o código e os 829 arquivos já estavam formatados.

## Estado remoto observado

O [PR 269](https://github.com/Misael-art/steam-zero/pull/269) permanece aberto
como rascunho. O SHA remoto observado foi
`50162e1fe1a8b9c97d711f0eb2b71628b8fc1bdb`. Os workflows `50667209767` e
`50667204430` terminaram com sucesso nesse SHA. As alterações locais desta
candidata ainda não estão nesse commit e não têm resultado de CI remoto.

## Paginação de superfícies

A galeria e o menu de sessão agora mantêm a seleção global ao atravessar
páginas. Os controles de página permitem alcançar itens além do limite visual
do tema. A projeção da prévia informa a quantidade de páginas e aceita a página
solicitada por slot. Assets de bezel continuam validados em todas as páginas.

O contrato público de checkpoints aceita até 1.000 slots distintos, dentro do
intervalo já permitido de 0 a 999. Slots duplicados degradam a galeria e impedem
a criação de novo checkpoint. A revisão e o estado de restauração publicados
estão descritos no schema.

Passaram 34 testes de contrato e QML de galeria e superfícies, 80 testes de
estados e periféricos e 3 casos de integração QML do menu. As rodadas se
sobrepõem. Autoria livre completa, prova física e gates integrais continuam
pendentes.

## Ações em camadas de texto

Duas camadas com o mesmo vínculo de checkpoint preservam identidades próprias
no ciclo de serialização. O renderizador executa a ação uma vez por clique,
inclusive quando a ação está indisponível. A alteração do estado compartilhado
atualiza os dois textos. O teste QML offscreen e o teste de autoria passaram.
A validação integral da autoria no Studio e da execução instalada segue pendente.

## Raízes registradas indisponíveis

A varredura preserva os registros de raízes registradas temporariamente
inacessíveis e os identifica como indisponíveis. O lançamento é bloqueado até
uma nova varredura após a reconexão. A remoção explícita do registro da raiz
continua removendo seus jogos da visão canônica na próxima varredura.

Os seis testes focados de varredura passaram, incluindo erro de leitura,
desconexão, reconexão e remoção do registro. Outros 12 testes focados de
emulação e armazenamento passaram na mesma rodada. A prova com unidade externa
real permanece pendente.

O reparo transacional da projeção também preserva registros de raízes
indisponíveis. O teste aplica o plano de reparo durante a desconexão e confirma
que o jogo continua no catálogo após a aplicação.

## Verificação final do host

Na última consulta, o Fôlego retornou `wait` para 1.560 MiB de RAM e
4.500 MiB de disco. A consulta registrou histórico de temporários cheio,
cargas concorrentes cc1 e sdcc e reserva insuficiente de RAM após o pico.
A suíte integral e o mypy completo não foram executados. A prova instrumentada
real também permanece pendente. Não houve instalação, commit ou push desta
candidata. Os resultados remotos citados acima pertencem ao SHA de base.

## Retomada em 22/12/2026

### Catálogo durante o lançamento

A primeira bateria focada da candidata passou em 402 casos e falhou em um.
`test_parallel_launches_remain_single_while_catalog_requests_continue`
falhou de forma determinística em três repetições isoladas. O `model()` do
Launcher passou a usar o mesmo lock da sessão. Esse lock permanece retido
durante o callback de lançamento, por isso a consulta do catálogo esperava
o término do lançamento. O catálogo agora usa um lock próprio e curto.
A recarga da biblioteca adquire o lock da sessão e depois o do catálogo.
Os 69 testes do Launcher, da varredura e dos processos passaram.

### Prova real instrumentada

O wrapper `../2026-12-20-studio-preview/retroarch.sh` executou o RetroArch
1.22.2 Flatpak sem rede, com vídeo e áudio nulos e um núcleo instrumentado.
A primeira execução expôs o seguinte comportamento: sem arquivo de
informações do núcleo, o RetroArch não responde ao `GET_STATUS` e o laço
principal para. Os quadros pararam em 135 e não houve resposta em 2 s.
O código da versão 1.22.2 usa o `system_id` da entrada do núcleo nessa
resposta. Com `probe.info` no diretório de núcleos, a resposta foi
`GET_STATUS PLAYING probe,counter,crc32=c1229478` e o núcleo continuou.

O fixture agora declara `libretro_directory` e `libretro_info_path` com o
arquivo de informações. A prova passou duas vezes. O processo reaberto
restaurou o slot 1 pelo `SessionControlOwner.restore_checkpoint`, com
solicitação inicial pendente. Os quadros observados foram gravado 28,
restaurado 28 e seguinte 29. A primeira parte repetiu gravado 13,
carregado 13 e seguinte 14. O HOME real não foi acessado.

O ambiente usa um núcleo instrumentado, controle de propriedade simulado e
nenhum jogo legítimo. A prova não cobre a release instalada, o hardware ou
a interface.

### Proteção da retomada ao abrir o jogo

No host, o Flatpak publica 318 arquivos em `share/libretro/info` e o núcleo
instalado tem o seu. Um núcleo instalado sem esse arquivo tornaria a
partida irresponsiva na retomada inicial. Antes do `GET_STATUS`, o
controlador agora procura `<núcleo>.info` ao lado do núcleo, no pacote
Flatpak e em `/usr/share/libretro/info`. Sem o arquivo, a solicitação é
registrada como falha e a partida segue sem a consulta. A galeria publica
`startupRestoreAvailable` e o motivo. O Continuar do Launcher mostra esse
motivo sem lançar com checkpoint, e a galeria inicial fica sem carga.
A galeria durante a partida continua disponível.

Três testes novos cobrem a busca, a recusa e o campo da galeria. Passaram
131 casos de checkpoints, periféricos, controle de sessão e Launcher.
Ruff passou e o qmllint do `LauncherMain.qml` não registrou erros.
A presença do arquivo não comprova que o RetroArch o carregou: a resposta
continua sendo verificada.

### Fôlego

A capacidade de 1.560/4.500 MiB retornou `wait` somente por histórico de
temporários cheio, com 1.024 execuções concluídas e RAM disponível de
6,3 GiB. A retenção oficial `folego jobs retain --confirmar` recusou a
operação por propriedade de consumidores desconhecida e preservou os
temporários. A suíte integral local continuou adiada. As baterias focadas
foram executadas em série, uma por vez, e o estado XDG observado pelo
runner permaneceu inalterado.

### CI do checkpoint e regressões da candidata

O primeiro run do checkpoint falhou no status-check porque esta evidência
não tinha item responsável. A pasta foi atribuída a `SZ-AURA-SAVE-STATE-GALLERY`.
O run seguinte expôs dois erros de mypy da candidata: `hashlib.file_digest`
com o fluxo do ZIP e um `Mapping` atribuído a `dict` na rota de checkpoints.
O ZIP agora é lido em blocos de 1 MiB e a rota publica uma cópia do resultado.

Duas regressões da candidata apareceram nas suítes locais relacionadas.
O teste de delegação esperava a varredura síncrona; agora verifica que a Central
usa a tarefa em segundo plano. O `trackLibraryScan` tratava qualquer resposta
sem `jobId` como falha e deixava de atualizar o status após uma varredura já
concluída. As duas respostas agora são tratadas, e os casos RC-01 passaram.

O job de wheel falhou na auditoria OSV por GHSA-rr9w-vmjp-9cg9
(CVE-2026-137940), publicado em 22/12/2026 às 00:26 UTC para Pillow até
13.0.0. A versão 13.0.0 é a mais recente no PyPI e não há correção. A falha
afeta `ImageMath`, que o código do SteamZero não usa. O gate não foi alterado;
o job permanece vermelho até existir versão corrigida para atualizar o lock.

### Adicionar arquivo individual

A página da plataforma na Central oferece `Adicionar arquivo`. O seletor usa
as extensões declaradas pela plataforma, e a plataforma da página identifica o
arquivo. O caminho resolvido entra em `files` na configuração da biblioteca.
O original é apenas lido; não é copiado, renomeado nem movido, e a pasta dele
não vira raiz. As gravações de raízes preservam essa lista.

O arquivo passa pela mesma classificação da varredura. Recusas cobrem formato
não aceito pela plataforma, plataforma desconhecida, link simbólico, arquivo
ausente, arquivo gerenciado pelo SteamZero, registro repetido e arquivo já
publicado por uma pasta. A varredura cria o registro com a mesma função usada
para as pastas. Um arquivo ausente conserva o registro como indisponível,
bloqueia o lançamento e sobrevive ao reparo da projeção. A reconexão restaura
o mesmo identificador.

Jogos adicionados assim oferecem `Remover da biblioteca`, que só apaga o
registro. A exclusão do original não é oferecida, e o backend a recusa.
A resolução de origem aceita o arquivo registrado, mas não os vizinhos dele.

Cinco testes novos cobrem esse ciclo. Também passaram 321 casos de controlador,
contratos, cartões de armazenamento, plataformas, QML offscreen e checkpoints,
além dos seis casos QML de varredura e mutação. A primeira rodada mostrou
que `_current_game` recusava arquivos fora das pastas; a correção está coberta.
A seleção nativa de arquivo, a jornada visual e a release instalada continuam
sem prova.

### Miniaturas e saves do jogo na galeria

A galeria anterior ao lançamento passou a publicar a miniatura que o RetroArch
grava ao lado de cada checkpoint. Ela usa a mesma função do OSD, que publica
`file://` de um PNG verificado, como as capas locais. Uma miniatura mais antiga
que o estado, além da tolerância de 2 s, pertence a uma gravação anterior do
slot e não é publicada.

Os saves próprios do jogo (`.srm` e `.rtc`) são procurados no diretório de
saves configurado no RetroArch Flatpak e nas pastas por núcleo. Antes de cada
lançamento pelo RetroArch, uma cópia verificada por SHA-256 entra no cofre
privado em `native-saves`, com até cinco cópias por arquivo. A galeria mostra
o save, a data e as cópias. Restaurar exige confirmação e nenhuma sessão ativa
do jogo, guarda o save atual antes da cópia e confere o resultado. Um save
apagado continua listado enquanto houver cópia. O modelo público não contém
caminhos. A restauração passa pela CLI `emulation restore-native-save` e pela
rota `/checkpoints/native/restore`, idempotente por pedido.

O núcleo instrumentado passou a expor 8 bytes de SRAM. A prova real, executada
duas vezes no RetroArch 1.22.2, mostrou:

- miniatura PNG de 91 bytes gravada ao lado do estado e publicada como
  `file://` após reabrir o frontend;
- SRAM gravada na saída da primeira sessão com o valor 14 e carregada pela
  sessão seguinte;
- a segunda sessão gravou 29; a cópia do cofre foi restaurada e a terceira
  sessão carregou 14.

A primeira tentativa não encontrou SRAM porque o teste encerrava somente o
`bwrap`, que é o PID 1 do namespace, e o RetroArch era morto sem gravar.
Dentro do sandbox Flatpak, o grupo e a sessão do processo aparecem como 0,
porque os líderes ficam fora do namespace. O Flatpak não criou uma sessão nova.
O teste passou a usar o mesmo `killpg(SIGTERM)` da saída de sessão, e o
RetroArch gravou a SRAM.

Passaram 5 testes do cofre, 1 de miniaturas, testes de ponte, processo e CLI,
e a galeria QML com a seção nova. A rodada combinada aprovou 487 casos com o
estado XDG inalterado. O qmllint não registrou erros. Não houve prova com
jogo legítimo, núcleo distribuído, release instalada ou hardware.
