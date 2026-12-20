# Aceite de multiplayer no Minecraft

Execute a prova no Steam Deck e no desktop. Registre a release do SteamZero,
as versões dos clientes, o compositor, a resolução e os dispositivos por
jogador. Use contas licenciadas e mundos de teste. Registre a edição e o
número de participantes sem expor identificadores de conta, convites ou tokens.

Se uma abertura ficar pendente antes de surgir uma instância em
`flatpak ps`, registre também a resposta de `systemctl --user` e do
portal de documentos. No Deck, a sonda de 08/12/2026 ficou antes da
entrega do identificador de instância tanto com o runtime KDE quanto
com um aplicativo instalado. O portal respondeu e a consulta
`SystemState` do gerenciador de usuário excedeu o tempo de espera.

Em nova consulta no Deck, o gerenciador de sessão respondeu com estado
degradado, com o portal de documentos, o barramento e o auxiliar do
Flatpak ativos. A sonda inerte em KDE 6.10 publicou a instância, executou
o comando e saiu com código zero. No mesmo Deck, Flatpak 1.18.4 também
publicou a instância e executou o comando de sonda em um aplicativo
instalado, usando o deployment ativo e repetindo com commit explícito
(0,30 s e 0,27 s). As sondas usaram comandos sem rede.

Prism Launcher, Bedrock Launcher e Sober continuam ausentes nas
instalações habituais de usuário e sistema. Em 12/12/2026, o Fôlego voltou a admitir a sonda
e reservou 512 MiB de RAM e 512 MiB de disco. A Jornada ativou Temurin
25.0.5.1 a partir do arquivo verificado em 4,65 s e reutilizou a JVM
em 0,05 s, com conexões bloqueadas na sonda e sem reescrever o marcador
ativo. O JAR oficial 26.3 passou na verificação do cache. O servidor
também executou `--help` no Bubblewrap sem acesso à rede. A sonda
carregou o ponto de entrada, extraiu 39 bibliotecas na raiz descartável
e terminou com código zero. O isolamento produziu um aviso de resolução
do hostname. Não foram criados `eula.txt`, `server.properties` ou mundo.
A partida real exige o aceite da licença do servidor e o cliente de teste
com conta licenciada.

No primeiro uso do servidor compartilhado, o Launcher abre a licença do
Minecraft e a declaração de privacidade da Microsoft em ações separadas.
A opção de aceite começa desmarcada e a abertura do mundo depende dela
quando ainda não há um aceite registrado. O teste Qt cobre a sequência
para Java e Bedrock. A ponte local publica os dois endereços oficiais.
[Servidor Java](https://www.minecraft.net/en-us/download/server)
· [Orientação de download do Bedrock](https://help.minecraft.net/hc/en-us/articles/4408873961869-Minecraft-Performance-Tips)

Na jornada antes da partida, o Launcher usa setas para avançar ou voltar
entre controles. Confirmar abre a lista da edição ou do perfil e aciona
o botão selecionado. O teste Qt enviou teclas reais ao diálogo, escolheu
o segundo perfil, reabriu o Launcher com esse perfil lembrado e solicitou
um mundo compartilhado. Esse teste cobre os gamepads mapeados para setas
e confirmação na interface. Falta repetir com os controles físicos.

No Deck, o serviço de componentes instalou o Prism em uma instalação
Flatpak privada de QA. O plano assinado previa uma transferência de
42.150.782 bytes, com reúso do KDE Platform 6.10 já instalado. O
armazenamento Flatpak pessoal ficou montado somente para leitura. O
serviço confirmou o commit do manifesto, verificou `--help` e reconheceu
uma segunda aplicação como já instalada. Instalação, verificação e
segunda aplicação somaram 6,71 s. A prova não abriu um perfil nem iniciou
login. [Prism Launcher no Flathub](https://flathub.org/en/apps/org.prismlauncher.PrismLauncher)

A Jornada preparou dois perfis Java de QA que executaram a ajuda do
Prism no Flatpak. Ambos acessaram o mesmo binário somente leitura e
gravaram apenas no próprio perfil. Sondas sem rede executaram nos dois
sandboxes ao mesmo tempo. Uma segunda abertura do perfil em uso foi
recusada e a reserva voltou a ficar disponível na saída.

A Jornada abriu em seguida duas janelas reais de configuração inicial
do Prism 12.0.0, em KWin 6.8.2 com XWayland e rede isolada. Os perfis
abriram em 0,97 s e 0,88 s, ficaram abertos ao mesmo tempo e o último
foi lembrado. A configuração inicial surgiu em inglês porque o
download de traduções estava bloqueado. A prova parou antes de
autenticar. [Captura da configuração inicial](../09-operations/evidence/2026-12-12-minecraft-prism-qa/01-prism-configuracao-inicial.png)

Novos perfis Java publicam a configuração de aparência do Prism junto
com a instância inicial. O cliente usa o tema do sistema e o conjunto de
ícones incluído. Na sonda real, o cliente preservou esses valores no
primeiro arranque. A detecção de idioma e a autenticação continuam com o
provedor. [Configuração inicial no código do Prism](https://github.com/PrismLauncher/PrismLauncher/blob/12.0.0/launcher/Application.cpp#L1142-L1218)

Com o idioma previamente escolhido apenas no perfil de QA, a Jornada
abriu a oferta oficial de conta Microsoft do Prism. A sonda fechou o
assistente sem iniciar autenticação e confirmou na janela principal a
instância Minecraft Java preparada pelo SteamZero. O perfil permanecia
sem conta e os metadados da instância indicavam Minecraft 26.3.
[Oferta de conta](../09-operations/evidence/2026-12-12-minecraft-prism-qa/02-prism-oferta-conta.png)
[Instância inicial](../09-operations/evidence/2026-12-12-minecraft-prism-qa/03-prism-instancia-inicial.png)

A Jornada oferece ao Prism as JVMs verificadas e ativas do SteamZero.
Cada sandbox recebe somente a árvore da versão publicada, em leitura,
e o executável entra na lista de descoberta. Uma atualização em preparo
continua usando a versão ativa. Os perfis novos também recebem caminhos
fixados por versão principal para Java 17, 21 e 25. O Prism consulta
esses caminhos antes do download automático e pode seguir com sua própria
busca quando o executável ainda está ausente. Essas preferências são
gravadas na criação do perfil. Na partida licenciada, registre qual JVM
o Prism efetivamente escolhe e se houve transferência.
[Descoberta de JVM no Prism](https://github.com/PrismLauncher/PrismLauncher/blob/12.0.0/launcher/java/JavaUtils.cpp#L155-L171)
[Seleção da JVM na abertura da instância](https://github.com/PrismLauncher/PrismLauncher/blob/12.0.0/launcher/minecraft/launch/AutoInstallJava.cpp#L59-L129)

No Deck, dois sandboxes simultâneos do Prism Flatpak de QA executaram
Temurin 25.0.5.1. Os hashes do executável coincidiram com o arquivo do
cache. A sonda confirmou a montagem em leitura e a ausência de acesso
ao perfil vizinho e ao diretório da versão em preparo. Uma das JVMs
emitiu um aviso de contenção no arquivo temporário de contadores
`hsperfdata` e terminou com código zero.

O Java e o Bedrock recebem `TMPDIR=/var/tmp`. O Flatpak monta esse
diretório a partir do cache privado do perfil. No Java, a Jornada
também usa `java.io.tmpdir=/var/tmp` quando o usuário não forneceu
esse ajuste na JVM. No Linux, os contadores do HotSpot usam `/tmp`
diretamente. Para separar esse caminho, a abertura do perfil monta uma
área temporária local à execução sobre o diretório por aplicativo do
Flatpak. Os sockets da sessão e os registros numerados de instância
continuam no diretório da sessão. Quando há um gamepad atribuído,
essa montagem usa o mesmo Bubblewrap que expõe os nós do controle ao
cliente e mantém a reserva do perfil.

No Deck, a sonda sem rede iniciou dois sandboxes simultâneos para cada
cliente. Usou Flatpak 1.18.4, Prism 12.0.0 e Minecraft Linux Launcher
1.8.5. Sem a montagem, os perfis da mesma edição enxergaram os arquivos
testemunha em `/tmp` e no runtime. Com a montagem por execução, cada
processo recebeu diretórios distintos e os testemunhos ficaram invisíveis
nos dois sentidos. O `/var/tmp` continuou privado nas duas edições e
Temurin 25 confirmou `java.io.tmpdir=/var/tmp` no Prism.

Com a montagem ativa, a Jornada abriu dois assistentes Prism 12.0.0 em
KWin virtual e XWayland, em 3,37 s e 0,86 s. As duas janelas permaneceram
ativas e o segundo perfil ficou lembrado. A sessão usou uma rede isolada
e um barramento de teste sem portais. Áudio, portais e partida licenciada
exigem provas próprias.
[Captura da abertura Prism](../09-operations/evidence/2026-12-12-minecraft-prism-qa/04-prism-abertura-com-temporarios-isolados.png)

No mesmo tipo de sessão, a Jornada abriu dois clientes Bedrock 1.8.5
com a montagem ativa, em 1,82 s e 1,20 s. Ambos chegaram à tela inicial
do cliente e permaneceram abertos. O segundo perfil também ficou lembrado.
[Captura da abertura Bedrock](../09-operations/evidence/2026-12-12-minecraft-bedrock-qa/02-bedrock-abertura-com-temporarios-isolados.png)
[Montagens de temporários no Flatpak](https://github.com/flatpak/flatpak/blob/1.18.4/common/flatpak-run.c#L2359-L2390)
[Caminho temporário usado pelo HotSpot no Linux](https://github.com/openjdk/jdk25u/blob/master/src/hotspot/os/linux/os_linux.cpp#L1417-L1419)

Em outra sonda no Deck, o Qt leu as preferências de dois perfis novos.
O executável fixado para Java 25 rodou o `JavaCheck.jar` do Prism 12.0.0
nos dois sandboxes simultaneamente, em 0,49 s. O verificador retornou
`amd64` e `25.0.5.1` da Eclipse Adoptium. A JVM 21 ausente continuou
inacessível e a árvore do Java 25 foi montada somente em leitura. A
sonda desligou os contadores temporários apenas no comando do verificador.

Na prova com contas, confira o caso em que o Prism registra que uma
conta ainda está autenticada, mas perdeu acesso ao Minecraft Java. A
Jornada deve oferecer conferir o acesso no mesmo perfil e manter os
outros jogadores no mundo. Verifique também uma conta com acesso por
assinatura. O indicador do Prism para acesso ao jogo é independente
da propriedade permanente. [Formato de contas do Prism 12.0.0](https://github.com/PrismLauncher/PrismLauncher/blob/12.0.0/launcher/minecraft/auth/AccountData.cpp#L234-L261)

Em uma segunda instalação privada, um proxy local interrompeu a
transferência HTTPS real do Prism após encaminhar 2.038.676 bytes. O
Flatpak reportou falha de conexão. O mesmo job do serviço aguardou a
rede, repetiu a transferência, confirmou o commit e passou pelo smoke.
A contagem total do túnel foi de 43.412.697 bytes. A prova confirmou a
continuidade do job após queda de rede.

Outra sonda encerrou o executor do Minecraft durante o download real
do Prism, com cerca de 2 MB transferidos. Uma nova ponte HTTP do
Launcher recuperou o mesmo identificador de preparação e o mesmo
perfil. O job anterior ficou registrado como interrompido. Uma nova
tentativa vinculada concluiu a instalação e o smoke do commit. A prova
interceptou a abertura antes de mostrar o provedor de login.

No Prism real em QA, a verificação rejeitou deliberadamente uma
troca de commit. Com a rede isolada por Bubblewrap, o serviço
restaurou o commit anterior por um bundle temporário de
33.034.760 bytes, tornou a executar a ajuda do cliente e preservou o
arquivo de teste do perfil. O ciclo completo levou 61,94 s.

O commit fixado do cliente Bedrock exige 140,0 MB. O Sober exige 15,1 MB
para o aplicativo e depende do GNOME Platform 51, ausente no Deck e
estimado em 435,0 MB. Os dois caminhos têm pelo menos uma transferência
acima do limite de 70.000.000 bytes para downloads automáticos de QA.
[Bedrock Launcher no Flathub](https://flathub.org/en/apps/io.mrarm.mcpelauncher)
[Sober no Flathub](https://flathub.org/en/apps/org.vinegarhq.Sober)

Com autorização de aquisição na rede de teste, o ZIP oficial do Bedrock
Dedicated Server 1.26.66.1 ficou disponível no Deck para seleção pela Jornada.
O cliente HTTP retomável confirmou 98.095.547 bytes e o SHA-256
`e87bcd95bec5cc34b065ca956825c6abb7a0c356ae79408302845069cecaa6bf`.
Use o ZIP local em QA depois do consentimento à licença do servidor.

Um teste do supervisor com ZIP de fixture interrompeu a preparação na etapa
de rede, depois de verificar o arquivo e publicar a árvore do servidor.
A segunda tentativa chegou à mesma etapa sem pedir o ZIP, baixar ou
extrair novamente. Se o usuário selecionar o mesmo arquivo de novo, o
SteamZero confere seu SHA-256 e só reaproveita a árvore se o recibo completo
também conferir. Um ZIP incorreto continua recusado, e um recibo antigo que
contém apenas o hash do executável leva a uma nova extração quando o ZIP é
selecionado. A prova com o ZIP oficial e a rede do host continua pendente.

Se um mundo Java ou Bedrock foi copiado, mas o servidor falhou antes do primeiro
encerramento confirmado, a cópia continua disponível ao escolher o mesmo
mundo. O atalho de retomada preserva o mundo compartilhado anterior.
Os testes interromperam a preparação do pacote Java e a abertura da rede
Bedrock depois da cópia. Em ambos, a tentativa seguinte usou a cópia
existente depois que o original foi alterado. A cópia entra no histórico
após o encerramento confirmado do servidor. Cópias antigas sem recibo
continuam elegíveis pela data dos dados do mundo.

No seletor de mundo compartilhado, **Retomar cópia** abre a cópia existente
do próprio perfil, mesmo se o mundo original tiver sido removido. Quando
o original também existe, aparece uma única opção para o mundo. O Java
restringe a cópia à instância e à versão selecionadas. Uma cópia incompleta
fica fora do seletor, e se ela sumir depois da seleção o Launcher recebe
o erro de retomada em vez de iniciar uma nova importação.

O serviço de componentes instalou e verificou o cliente Bedrock fixado
em Flatpak privado, no Deck, com KWin virtual e XWayland. O segundo
pedido foi reconhecido como já atendido. Os dois pedidos levaram
9,91 s. O teste anterior, sem display, falhou porque o GTK exigiu
uma tela mesmo com o Qt offscreen. O Flatpak reverteu a instalação
e registrou `rolled-back`. O job apresentou `rollback-failed` ao
tentar reverter de novo por outro journal. A correção reconhece a
reversão confirmada pelo executor e preserva o ID da operação.
Os testes de integração confirmam a classificação durante a execução
e na retomada. Com o Flatpak simulado, o serviço de componentes restaura
o commit anterior e conclui uma nova tentativa após a falha de abertura,
tanto para Java quanto para Bedrock.

Uma nova instalação deliberadamente sem tela no Deck reproduziu a falha
real do GTK em 12,01 s. O executor e o job registraram `rolled-back`, e a
sonda confirmou que o cliente continuava ausente. Pelo mesmo serviço, uma
nova tentativa vinculada à primeira, com KWin virtual e XWayland, instalou
e verificou o Bedrock 1.8.5, commit
`9aed27dcc365dbf250846ac3d97d4b930dab19c40c4cb1351f312b574d3ccaa1`,
em 10,90 s. O journal ficou em `committed` e um terceiro pedido foi
reconhecido como já atendido. A prova usou Flatpak 1.18.4 e uma instalação
privada, sem iniciar login.

Na mesma instalação de QA, o teste de atualização partiu do Bedrock
1.8.4, commit `ce7913847af37bfba2b8c419148c3e574e5116bd0f5c6e0193770d6ad3530786`.
A primeira observação terminou durante a criação da cópia de reversão.
Ao retomar, o serviço registrou a tarefa interrompida como cancelada e
confirmou que a versão anterior continuava instalada. Com a janela de
observação ampliada, a nova tentativa chegou ao teste de abertura da
versão 1.8.5 sem tela, falhou e restaurou exatamente o commit da 1.8.4.
O job e o journal registraram `rolled-back`. O ciclo levou 265,63 s,
concentrados na preparação da cópia de reversão. A prova foi feita com
a rede disponível.

Em outra execução, a sonda isolou cada comando de reversão da rede logo
após a falha real de abertura da 1.8.5. O Flatpak instalou a cópia local
com `--bundle --no-pull`, sem recorrer à instalação remota. A inspeção
confirmou o commit exato da 1.8.4. O job e o journal registraram
`rolled-back`. O ciclo levou 279,72 s, com a preparação da cópia como
etapa dominante. O Flatpak 1.18.4 usa compressão XZ na geração desse
tipo de pacote.
[Código de geração do pacote no Flatpak 1.18.4](https://github.com/flatpak/flatpak/blob/1.18.4/app/flatpak-builtins-build-bundle.c#L292-L308)

Uma sonda separada mediu uma cópia em OSTree sem gerar o pacote XZ.
No Deck, a cópia e o `ostree fsck` levaram 2,24 s. Depois que a
atualização removeu o commit anterior do cache da instalação, a
sonda reimportou o commit com verificação GPG do Flathub e reativou
o Bedrock 1.8.4 sem rede em 0,76 s. Sem nenhum deployment ativo, a
cópia levou 2,08 s e a reinstalação local levou 1,71 s, preservando
um arquivo testemunha de dados do usuário da sonda.

Em outra execução, a sonda removeu a assinatura da cópia de teste.
O OSTree recusou a reimportação e preservou a versão ativa e a
referência local. Com a assinatura recolocada, a restauração sem
rede voltou a concluir em 0,76 s.

A reimportação por SHA tornou o objeto disponível, mas o Flatpak
respondeu que não havia atualização. A reimportação da referência
completa também restaurou a referência remota em cache e permitiu ao
Flatpak reativar o commit com `--no-pull`. Para levar essa sequência
ao serviço de componentes, é preciso reconciliar a referência se
houver interrupção entre as duas operações, testar mudanças externas
no deployment e preservar a leitura das cópias em formato `.flatpak`
já gravadas. Esses tempos são da sonda de CLI.

O serviço de componentes agora usa a cópia OSTree nas atualizações dos
clientes Minecraft gerenciados pelo usuário com origem Flathub e repo
Flatpak reconhecido. O manifesto anterior continua legível. A reversão
valida a referência da cópia, exige a assinatura do remoto, revalida
o deployment e verifica o commit ativo depois da restauração sem rede.
No Deck, o fluxo completo da versão 1.8.4 para 1.8.5 e de volta levou
7,47 s. Em outra execução, o processo foi encerrado após a importação
assinada e antes da ativação. Um novo serviço concluiu a reversão sem
rede em 1,00 s e uma nova chamada de recuperação não encontrou tarefas
pendentes. Essas duas provas reais usaram o Bedrock.

No Prism Flatpak, a sonda partiu do commit
`cccaf1e00e0e4826d615a206f71099fb8da104f5754247ccc69e094d92a37cf6`
e tentou atualizar para o commit fixado do Prism 12.0.0. O teste de
abertura induziu uma falha real do Qt ao solicitar um plugin inexistente.
Com apenas os comandos de reversão isolados da rede, o serviço reimportou
a cópia assinada e restaurou exatamente o commit anterior em um ciclo de
4,80 s. O job e o journal registraram `rolled-back`. Na tentativa
anterior, a sonda esperou uma mensagem diferente do mesmo erro Qt e
interrompeu o fluxo. A retomada usou a cópia preservada e restaurou o
commit anterior sem rede em 1,78 s. Com a configuração Qt normal,
uma nova tentativa vinculada ao job revertido instalou e verificou
o commit fixado do Prism 12.0.0 em 4,69 s.

Uma falha de abertura agora revalida o commit ativo antes de iniciar a
reversão. Se outro processo mudou o deployment, o serviço rejeita o
plano obsoleto e encerra seu journal. Dois testes de integração
reproduzem a troca externa durante a primeira instalação e durante
uma atualização. Nos dois casos, o commit externo continua ativo e
uma nova consulta não encontra recuperação pendente.

O caso de primeira instalação também foi confirmado no Deck, em
Flatpak 1.18.4 privado e sem rede. O serviço instalou o Bedrock 1.8.5
e o GTK recusou a abertura sem display. Enquanto o teste de abertura
ainda estava em curso, um processo Flatpak externo ativou o commit
assinado da versão 1.8.4. O serviço retornou `E-TX-STALE-PLAN`.
A 1.8.4 e o arquivo de teste do perfil permaneceram intactos, e a
recuperação não encontrou operações pendentes.

Na prova de atualização, o Flatpak privado partiu da versão 1.8.4,
com o Bedrock 1.8.5 como alvo do SteamZero. Depois da falha de abertura
do GTK, outro processo Flatpak ativou a versão 1.8.8, commit
`7d02dd61c8cee7f2fb1fe22e527bedd7d83addebc72dc0df8e20e8cec4dac9c5`.
Os três commits foram assinados pelo Flathub e a prova de atualização
foi executada offline. O SteamZero abortou o plano como obsoleto e
encerrou a operação sem restaurar a 1.8.4. A 1.8.8 permaneceu ativa
após consultar a recuperação, e o arquivo de teste do perfil manteve
o conteúdo original.

Outra prova offline no Deck manteve a primeira janela do Bedrock 1.8.4
aberta pela Jornada durante toda a atualização gerenciada para 1.8.5.
A janela, o PID e o commit do sandbox anterior permaneceram estáveis
durante e após a verificação. A Jornada abriu um segundo perfil na
1.8.5 enquanto o primeiro continuava na 1.8.4. Depois de fechar a
primeira janela, o mesmo perfil reabriu na 1.8.5. O Launcher lembrou
o perfil reaberto e os dois arquivos de teste permaneceram intactos.
As duas janelas estavam nas telas iniciais do cliente, em KWin
virtual com XWayland. A continuidade de uma partida e dos saves
licenciados continua com validação própria.

Ao pedir a instalação, o Launcher grava qual perfil deve abrir antes de
enviar o pedido ao serviço de componentes. Se a resposta inicial se perder,
reabrir a Jornada recupera o pedido. O Launcher pode acompanhar a tarefa
que já está em curso ou abrir o perfil se o cliente já estiver instalado.
Os testes reproduziram as duas situações no Java e no Bedrock, com uma
única instalação e uma única abertura do perfil em cada caso.

No Steam Deck, a sonda confirmou a recuperação com uma instalação
privada real do Bedrock Launcher 1.8.5. Depois de o serviço criar a tarefa,
a sonda descartou a primeira resposta do canal local. A Jornada reaberta
acompanhou a única instalação e abriu o perfil selecionado uma vez.
[Captura e procedimento](../09-operations/evidence/2026-12-12-minecraft-bedrock-lost-reply/README.md)

Outra prova no Deck cortou uma transferência Flatpak real depois de
enviar parte de um objeto do pacote Bedrock Launcher. O repositório de
teste ficou indisponível até a Jornada mostrar espera por rede. Com a rede
local restaurada, a mesma tarefa tentou novamente, verificou o commit
assinado e abriu o perfil uma vez.
[Captura e procedimento](../09-operations/evidence/2026-12-12-minecraft-bedrock-transfer-retry/README.md)

A mesma prova no Prism Launcher 12.0.0 abriu o perfil Java uma vez
depois da interrupção. O Flatpak reaproveitou os dez objetos completos
observados antes da nova tentativa. A leitura do objeto interrompido
começou de novo, sem pedido HTTP `Range`.
[Captura e contagem de objetos](../09-operations/evidence/2026-12-12-minecraft-prism-transfer-retry/README.md)

Na repetição do Prism pela CDN real do Flathub, o corte na conexão
privada provocou falha ao buscar um objeto durante a instalação. A Jornada
aguardou a rede, preservou o pedido e abriu o mesmo perfil uma vez após
verificar o commit assinado.
[Captura e registro da prova na CDN](../09-operations/evidence/2026-12-12-minecraft-prism-cdn-retry/README.md)

O Bedrock também foi testado na CDN, com dois objetos ausentes no cache
privado. O corte provocou espera por rede. Na segunda tentativa da mesma
tarefa, o Flatpak completou os objetos, verificou o commit e abriu o perfil
uma vez. A partida com clientes licenciados continua pendente nas duas
edições.
[Captura e registro da prova Bedrock na CDN](../09-operations/evidence/2026-12-12-minecraft-bedrock-cdn-retry/README.md)
[Cliente anterior aberto durante a atualização](../09-operations/evidence/2026-12-12-minecraft-bedrock-qa/03-atualizacao-janela-anterior.png)
· [Segundo perfil na versão nova](../09-operations/evidence/2026-12-12-minecraft-bedrock-qa/04-atualizacao-janela-nova.png)

Se outro perfil for selecionado durante a atualização gerenciada, a
Jornada mantém a seleção e acompanha o mesmo trabalho de atualização.
A abertura só prossegue quando a observação confirma um cliente
utilizável. Isso permite usar a versão anterior se a atualização for
cancelada ou revertida e o cliente continuar disponível. Se outro
processo trocar o deployment, a Jornada mostra que o cliente mudou
e pede uma nova tentativa. O comportamento foi coberto pela suíte de
integração nas duas edições.

O fluxo de espera foi repetido no Deck com o serviço local da Jornada
em um processo separado e a atualização real do Bedrock 1.8.4 para
1.8.5. O segundo perfil foi selecionado durante a verificação. Duas
instâncias da Jornada consultaram o mesmo trabalho sem abrir outro
cliente. Quando a verificação terminou, o segundo perfil abriu uma
única vez, na 1.8.5. O primeiro manteve a janela e o sandbox na 1.8.4.
A sonda usou Flatpak privado, KWin virtual e rede isolada.

A Jornada abriu o cliente Bedrock 1.8.5 (build 119) em dois perfis
de QA simultâneos, no Deck e sem rede. As janelas apareceram em
2,95 s e 1,27 s, e o Launcher lembrou o segundo perfil. A prova
parou na tela inicial do cliente. A conta Google Play e a partida
Bedrock ainda precisam de aceite próprio.
[Captura da configuração inicial](../09-operations/evidence/2026-12-12-minecraft-bedrock-qa/01-bedrock-configuracao-inicial.png)

Para o mundo local Bedrock, a Jornada diferencia jogo ausente, versão
incompatível e conta Xbox ausente nessa ordem. Antes de abrir ou
reconectar o cliente, confere novamente a versão, o código e a pasta
do pacote selecionado, a pasta privada de dados e a identidade Xbox.
Os testes simulam a mudança para outro código da mesma versão e a
troca da pasta de dados com a mesma conta. A Jornada rejeita os dois
pedidos obsoletos antes de abrir o cliente. O launcher Android
permite escolher a versão por código ou diretório e configurar a
pasta de dados no perfil.
[Configuração de perfil do launcher Android](https://github.com/minecraft-linux/mcpelauncher-ui-qt/blob/qt6/profilemanager.cpp#L60-L73)

A Central Desktop indica a próxima ação junto ao perfil Bedrock.
O Launcher usa as mesmas informações para orientar a abertura da
configuração e aguarda os requisitos do mundo compartilhado antes
de anunciar que o perfil ficou pronto. Os testes verificam jogo
ausente, versão incompatível, falta de identificação Xbox e pasta
de dados inválida. Os atalhos de jogo individual continuam
disponíveis quando o jogo está instalado.

Na prova da troca de Desktop para Game Mode, encerre a primeira partida
e abra outra pela Jornada. Confirme que o supervisor recebe a sessão
gráfica da segunda abertura. Registre o perfil selecionado e, no Bedrock,
se o mesmo ZIP local chegou à preparação. Depois confirme o lançamento
do cliente e a composição das janelas na sessão correspondente.

| Destino | Entrada e saída | Retomada e resultado esperado |
|---|---|---|
| Mundo compartilhado gerenciado | Abra com uma conta e acrescente uma segunda. Comprove o isolamento de entrada e meça a fluidez antes de seguir para três e quatro. Retorne a um e confirme que o anfitrião continua no mesmo mundo. | Saia, aguarde a confirmação de gravação e retome pelo perfil anfitrião. Confira um marcador colocado no mundo antes da parada. Simule uma falha de gravação e confira a mensagem da Jornada. |
| Cópia de mundo existente | Escolha um mundo privado do perfil e confirme a cópia. Faça a sequência de entrada e saída na cópia. | Compare um marcador, o inventário do anfitrião e o estado do mundo privado antes e depois. Retome a cópia pelo mesmo perfil mesmo que a origem tenha sido movida. Em Bedrock, confira também os packs e os dados do jogador. |
| Servidor externo por endereço | Abra um servidor conhecido pelo endereço ou favorito em cada perfil. Valide versão, vagas e permissões no servidor. Para certificar tela dividida externa, observe quatro perfis entrando no mesmo servidor e retornando a um sem reiniciar o primeiro cliente. | Reabra o destino recente no mesmo perfil e confirme o reingresso. Interrompa a conexão de um convidado e confira que apenas esse perfil precisa reconectar. Se o provedor pedir novo login, confira que os demais perfis continuam jogando. O servidor remoto preserva o progresso daquele mundo. |
| Realms | Abra o jogo com o perfil escolhido e entre pelo menu Realms do cliente. Cada conta precisa de acesso ao Realm da mesma edição. A prova com quatro requer um plano com pelo menos quatro vagas disponíveis. | Reabra o perfil e confirme que a conta lembrada ainda consegue acessar o mesmo Realm pelo menu do jogo. Registre separadamente qualquer prova de atalho direto ou tela dividida nesse fluxo. O provedor controla convites, vagas e persistência. |

O Minecraft Help descreve a entrada de Java e a aceitação de convites de
Bedrock pelo cliente. A página de Realms apresenta as regras e vagas de cada
plano. [Entrada no Realms Java](https://help.minecraft.net/hc/en-us/articles/360029644312)
· [Convites do Realms Bedrock](https://help.minecraft.net/hc/en-us/articles/36776460334477)
· [Planos Realms](https://www.minecraft.net/en-us/realms)

## Medições e recuperação

### Composição no Gamescope

O Deck de QA não tinha Gamescope instalado. A sonda usou Gamescope
3.17.0, seatd e xcb-util-errors extraídos em um diretório privado,
de pacotes Manjaro verificados por SHA-256 e assinatura. O Gamescope
iniciou com backend headless, selecionou o RADV VANGOGH e anunciou
`gamescope-0` e XWayland. A Jornada identificou o socket com
`--expose-wayland`, mas o KWin filho ainda não chegou ao estado
pronto. O teste parou antes da abertura dos painéis. Um controle
com KWin como compositor pai confirmou que o barramento D-Bus e o
processo filho iniciam, mas o relatório do filho chegou com
`DISPLAY` e `XAUTHORITY` vazios no ambiente de QA. A sonda seguinte
prepara o diretório X11 dentro do `/tmp` isolado e exige um marcador
explícito de sucesso, pois a saída zero do Gamescope por si só não
confirma a execução do cliente.

Com o diretório X11 preparado no `/tmp` privado, o KWin filho
anunciou seu XWayland e a sonda passou com outro KWin 6.8.2 como
compositor pai. Em 800 × 600, os clientes sintéticos ocuparam duas
metades, depois uma metade e dois quartos, depois quatro quartos.
Ao fechar os convidados, o anfitrião voltou a 800 × 600 em tela
cheia. O compositor pai observou uma única superfície durante todo
o ciclo. A prova cobriu a composição das janelas e o retorno a um
painel sem abrir o jogo.

Com o Gamescope 3.17.0 headless como pai, a mesma sequência
`1 → 2 → 3 → 4 → 1` passou pela rota XWayland designada, usando
o compositor aninhado do SteamZero e clientes sintéticos. A tentativa
apenas pelo socket Wayland exposto escolheu o socket correto, mas o
filho não ficou pronto naquele ambiente. Uma terceira execução,
oferecendo as duas rotas, confirmou que o SteamZero encerrou a
tentativa Wayland, abriu a rota XWayland e completou o mesmo ciclo.
Entrada física, áudio, avatar e cadência de jogo exigem a partida
licenciada.

Uma quarta execução misturou dois clientes GTK em X11 e dois em
Wayland no mesmo KWin aninhado. Em 800 × 600, as quatro janelas
ocuparam quadrantes de 400 × 300. Ao encerrar os convidados um a um,
a composição voltou a três e dois painéis e, por fim, à tela cheia
do anfitrião. A sonda confirmou nos registros X11 que somente os dois
clientes esperados usaram esse protocolo. O Spectacle capturou a
saída do KWin privado durante a execução.
[Captura dos quatro painéis de teste](../09-operations/evidence/2026-12-12-minecraft-gamescope-qa/01-quatro-paineis-x11-wayland.png)

O registro Wayland do Gamescope 3.17.0 com `--expose-wayland`
anunciou `xdg_wm_base` e omitiu `wl_subcompositor`, que o KWin
6.8.2 exige para aninhar pelo Wayland. Quando as duas rotas existem
e a consulta opcional com `wayland-info` confirma a ausência,
o SteamZero tenta primeiro o XWayland designado pelo Gamescope.
A rota Wayland continua disponível caso o XWayland falhe, ou como
primeira opção quando a consulta não confirma a limitação.
[Requisitos do KWin 6.8.2](https://github.com/KDE/kwin/blob/v6.8.2/src/backends/wayland/wayland_display.cpp#L220-L255)

No Deck, com ambas as rotas anunciadas, só foi necessário iniciar
um KWin filho. Pela rota XWayland, ele hospedou dois clientes X11
e dois Wayland e concluiu `1 → 2 → 3 → 4 → 3 → 2 → 1` em
800 × 600. Os clientes eram sintéticos. A partida licenciada em
Game Mode e a rota Wayland direta em um Gamescope compatível
continuam com aceites próprios.
[Captura da primeira tentativa bem-sucedida](../09-operations/evidence/2026-12-12-minecraft-gamescope-qa/05-xwayland-primeira-tentativa.png)

Em uma sonda offline no Deck a 1280 × 800, a Jornada abriu
quatro assistentes, dois Prism 12.0.0 e dois Bedrock 1.8.5.
O KWin vinculou cada janela à árvore de processos do sandbox
correspondente, e a regra de jogo preservou a geometria dos
assistentes. A repetição reconheceu a janela Bedrock pelo processo
mesmo com um título diferente do esperado na primeira sonda.
[Captura dos assistentes em dois tipos de cliente](../09-operations/evidence/2026-12-12-minecraft-gamescope-qa/06-assistentes-em-sandboxes.png)

Depois de fechar cada assistente, a sonda abriu uma janela de teste
no mesmo sandbox. A composição atribuiu os painéis aos quatro
processos corretos, mediu quatro áreas de 640 × 400 e devolveu a tela
cheia ao primeiro perfil depois da saída dos convidados. A soma do
RSS das quatro árvores no estágio dos assistentes foi de 614 MiB
em uma amostra, com 6.152 MiB disponíveis no host. A prova confirma
a atribuição de processos através dos sandboxes. Entrada em mundo,
fluidez e memória durante o jogo precisam de uma partida licenciada.
[Captura dos quatro painéis representativos nas sandboxes](../09-operations/evidence/2026-12-12-minecraft-gamescope-qa/07-paineis-em-sandboxes.png)

No mesmo ambiente do Deck, a sobreposição de avatares do SteamZero
desenhou imagens de teste de 40 × 40 apenas nos painéis 1 e 3.
Ao desativar o avatar do painel 1, o painel 3 conservou seu
indicador. Ao fechar o quarto cliente, o indicador acompanhou o
painel 3 do canto inferior esquerdo para o inferior direito. Ao
desativar o último avatar, o processo de sobreposição encerrou.
As sondas usaram imagens sintéticas, sem ler dados de contas.
[Dois avatares ativos](../09-operations/evidence/2026-12-12-minecraft-gamescope-qa/02-avatares-opcionais.png)
· [Avatar desativado no painel 1](../09-operations/evidence/2026-12-12-minecraft-gamescope-qa/03-avatar-desativado.png)
· [Avatar reposicionado em três painéis](../09-operations/evidence/2026-12-12-minecraft-gamescope-qa/04-avatar-em-tres-paineis.png)

Na sonda de foco com clientes mistos, o KWin devolveu o foco ao
cliente X11 do painel reservado ao teclado ao ativar o painel de
teste atribuído ao gamepad. Quando uma janela externa recebeu foco,
o SteamZero preservou essa janela ativa e ocultou os dois avatares.
O XWayland solicitou permissão para o evento sintético de teclado.
A sonda não concedeu essa permissão. Esta prova cobre a atribuição
de foco. A entrega de comandos e a reconexão de dispositivos seguem
para o teste com entrada física.

O teste QML offscreen verificou a coordenada exata de cada emblema após
trocar a ordem dos dois painéis e redimensionar um deles, com origem
fracionária negativa. Uma regressão no renderizador confirmou que a falha
ao decodificar uma imagem apaga apenas o emblema daquele painel. Uma imagem
válida posterior pode voltar a aparecer no mesmo painel.

No KWin virtual 6.8.2 do Deck, a saída esquerda ficou em 125% e a direita
em 100%. O renderizador exibiu os emblemas sobre duas janelas Wayland na
saída esquerda. Ao mover e redimensionar a segunda janela, o emblema dela
mudou de `(679, 98)` para `(719, 308)` na captura composta. O primeiro
permaneceu em `(98, 98)`. Uma terceira janela cobriu o segundo emblema e
somente ele desapareceu. Ao retirar essa janela, o emblema voltou à mesma
posição. Revogar a opção do primeiro painel retirou apenas o emblema dele.
A repetição em monitores físicos e em partida licenciada continua pendente.
[Capturas e ambiente da prova](../09-operations/evidence/2026-12-12-minecraft-avatar-monitores/README.md)

A leitura de dispositivos do Deck reconheceu um controle integrado,
teclado, ponteiro e tela de toque. A preparação automática do Bedrock
selecionou o controle Steam Deck. A sonda enumerou os nós do sandbox
do gamepad sem abrir os dispositivos: encontrou um único nó de eventos
autorizado, com os nós de teclado e toque fora do sandbox. Testou a
reserva em estado descartável, confirmou a recusa de uma segunda
abertura e conseguiu reabrir após liberar a primeira. Os três modos
de entrada foram preparados. A sonda não enviou comandos ao jogo.

Outra sonda abriu simultaneamente dois perfis Prism 12.0.0 e dois
Bedrock 1.8.5 pelo comando de perfil do SteamZero e pelo Flatpak
1.18.4. Os quatro processos chegaram ao mesmo servidor HTTP temporário
em `127.0.0.1`. Cada um recebeu sua própria resposta e não viu os
arquivos testemunha nos temporários dos outros perfis. A rede do
ambiente de teste só tinha loopback. O teste confirma a conectividade
ao servidor local através do sandbox. A entrada no servidor do
Minecraft segue para a prova com contas licenciadas.

No mesmo Deck, uma instância privada de PipeWire-Pulse e WirePlumber
recebeu quatro conexões simultâneas pelo socket montado pelo Flatpak.
A consulta ao servidor passou em dois perfis Prism e dois Bedrock
depois da ativação da política de sessão do WirePlumber. Em uma
segunda execução, a sonda confirmou quatro fluxos independentes,
todos direcionados à saída virtual e alimentados com silêncio.
Depois da prova, todos os fluxos fecharam. O ambiente não abriu
dispositivos de áudio físicos.

No Deck, dois perfis Prism 12.0.0 e dois Bedrock 1.8.5 usaram
o comando de perfil de produção para sondar o portal OpenURI
em paralelo. O xdg-desktop-portal 1.22.1, com backend GTK
1.15.3 em uma sessão KWin privada, expôs a interface versão 5.
Cada pedido retornou sucesso e o aplicativo de teste recebeu
o link específico daquele perfil. Os links só apontavam para
loopback e o ambiente de teste estava sem rede externa. A
abertura do login pelo cliente e a entrada em um favorito do
Roblox continuam pendentes de validação própria.

O Launcher exige que o `DISPLAY` anunciado pelo KWin filho seja
distinto do display de origem e do XWayland designado pelo Gamescope.
Os testes automatizados confirmam que um relatório vazio ou herdado
encerra a tentativa sem encaminhar os clientes ao compositor pai.
O supervisor aguarda a publicação do endpoint de scripts no mesmo
prazo da inicialização do display. Uma falha transitória no primeiro
pedido ao D-Bus deixa de derrubar um compositor que ainda está abrindo.
Na Central Desktop, o diagnóstico mostra a recusa de organização de
janelas e conserva o aviso sobre a gravação do mundo até a sessão
encerrar.

- Depois de abrir quatro painéis no mundo compartilhado, use o menu de
  participantes do anfitrião para manter três jogadores. Confirme que o jogo
  continua nos painéis do anfitrião e dos dois primeiros convidados. Adicione
  o quarto perfil novamente e repita para manter dois. Use **Voltar a 1
  jogador** e confirme que a mesma partida segue ativa. Faça também o ajuste
  pelo gamepad e confira que o controle dos jogadores mantidos continua
  funcionando.
- Interrompa a reconexão de um convidado antes de o servidor registrar a
  entrada. Teste tanto o encerramento do cliente quanto o prazo esgotado.
  Ao adicionar o mesmo perfil outra vez, confira a posição relativa do
  painel e o controle anterior. O anfitrião deve continuar na partida.
  Se uma mudança de controle falhar e o cliente também falhar ao voltar ao
  modo anterior, a próxima tentativa do mesmo perfil deve usar o modo anterior.
  Os testes de Java e Bedrock também simulam dois prazos vencidos. Se o
  primeiro cliente não encerrar, o supervisor agenda uma nova tentativa
  para ele e trata o próximo prazo vencido. O segundo convidado libera os
  recursos, e seu perfil pode recuperar a posição anterior. O processo do
  anfitrião continua ativo.
- No Java, solicite um gamepad que ainda precise de preparação. Use
  **Cancelar preparação** no menu de participantes enquanto a tarefa está
  em andamento. Confira que o perfil e o processo do jogador continuam
  na partida com o controle anterior. Faça outra tentativa e confirme que
  um pedido de cancelamento da tentativa velha não altera a nova.
- Em cada transição da partida gerenciada, registre o tempo até o primeiro
  controle responder, a cadência por painel e o pico de memória de clientes e servidor.
  Anote a posição e o compositor indicados no diagnóstico. O pico mostrado
  pelo SteamZero é o maior valor de memória residente observado em amostras da
  árvore de processos, coletadas aproximadamente a cada quatro segundos e
  quando muda a lista de clientes.
  Para publicar FPS ou latência de apresentação, associe a medição do cliente
  à da saída que mostra aquele painel.
- Na primeira entrada de um convidado Java que ainda precisa baixar os mods de
  controle, registre o tempo até o Launcher indicar a preparação e, separadamente,
  até a entrada no mundo. Cancele durante a preparação e tente novamente com uma
  interrupção de rede. Confira que o anfitrião e os demais participantes continuam
  jogando e que o convidado pode entrar quando a rede volta. Faça uma
  interrupção breve durante o download de um pacote de controle e confirme
  que o mesmo pedido tenta retomar o trecho parcial e mostra o progresso
  antes de entrar. Repita durante a preparação dos controles do anfitrião,
  antes que o servidor abra.
- Com outros participantes ativos, reconecte o controle de um convidado,
  troque o modo desse perfil e confirme que os demais painéis mantêm suas
  entradas. Reconecte o gamepad com um botão ou analógico acionado. O painel
  deve ficar neutro até soltar e acionar de novo. Confira o mesmo comportamento
  no menu de participantes. Quando o direcional usa eixos, a troca direta para o
  lado oposto antes de voltar ao centro também fica neutra. Os testes cobrem
  os dois sentidos após a reconexão. Ative o avatar em um perfil e confira em qual
  painel ele aparece. No desktop, repita com escala fracionária em um monitor
  à esquerda do principal. Confira que o emblema acompanha a janela quando
  ela muda de tamanho e some quando outra janela cobre sua posição.
- No Bedrock, entre com teclado ou toque e conecte um gamepad depois.
  Confirme que Gamepad aparece no menu quando houver um dispositivo livre.
  Se houver um gamepad salvo para o perfil, confirme que a opção espera
  por esse dispositivo. Ao mudar o modo, confira o retorno do jogador ao
  mesmo mundo e a continuidade dos outros painéis. Repita retirando o
  controle durante a troca para verificar a recuperação do modo anterior.
- No Java, abra uma instância compatível em teclado ou toque, conecte um
  gamepad livre e selecione Gamepad no menu. Interrompa a rede se o
  Controlify ainda estiver sendo preparado e confira que o jogador original
  continua conectado. Repita com a rede disponível. Depois da preparação,
  só esse cliente deve reconectar ao mesmo mundo. Retire o gamepad ou remova
  o jogador durante a preparação para conferir o cancelamento da troca.
- Salve Gamepad com **Detectar automaticamente** em dois perfis e entre pelo
  Launcher com dois controles disponíveis. Confirme que cada perfil recebe um
  controle livre. Repita com um gamepad específico salvo e verifique que o
  perfil espera por esse dispositivo quando ele estiver indisponível.
- Com **Automático**, ocupe todos os gamepads na fase entre seleção e
  abertura. Em Wayland com tela de toque e sem teclado ou ponteiro, a
  Jornada mantém o toque como alternativa. Na tela dividida, um convidado
  em Automático com toque compatível também recorre a ele se o teclado
  estiver reservado. A preferência do perfil continua Automático e o
  teclado do jogador anterior permanece no mesmo painel. As regressões
  cobrem Java com ponte de toque e Bedrock com toque nativo.
- Se a conta de um jogador precisar ser conferida após uma desconexão, use
  **Conferir conta** com outro jogador conectado ao mesmo mundo. Registre se
  apenas a janela desconectada encerra e se o provedor abre o perfil correto.
  Depois do login, volte com a mesma conta, confirme o modo de controle anterior
  e verifique se os demais jogadores permaneceram na partida.
- No Bedrock, salve um gamertag manual antes de o provedor publicar a identidade
  da conta. Quando o cliente reconhecer a conta Xbox, confira que o seletor
  mostra o gamertag detectado. Com a partida ativa, troque a conta de teste no
  mesmo sandbox e confirme que a reconexão exige a conta original e que o
  emblema antigo deixa de aparecer.
- Durante a preparação da abertura de um destino Java ou Bedrock, altere a
  identidade do provedor no perfil de teste. Confira que o Launcher pede
  uma nova escolha e que o histórico conserva o destino anterior. Reabra o
  mesmo destino após conferir qual conta está ativa no perfil.
- Repita com apenas o jogador desconectado. Confirme que o Launcher informa o
  tempo restante e que entrar novamente mantém a identidade da partida. Deixe o
  prazo acabar em outra execução e confirme o encerramento com gravação e a
  retomada do save pelo perfil anfitrião.
- Interrompa um download ou atualização da edição em uma janela de teste e
  confira que o último deployment funcional abre. Retome a transferência e
  observe a verificação antes de ativar a nova versão.
- Para o Java gerenciado, repita com o pacote completo já em cache, sem rede.
  Confirme que a extração começa sem uma nova transferência. Na bancada,
  cancele depois de publicar os arquivos e confira que a versão anterior
  continua ativa. Na nova tentativa, confirme o reúso da árvore verificada.
- Na primeira preparação do Java e do Bedrock, mantenha a rede indisponível
  até a transferência falhar e a reversão terminar. Confira a nova tentativa
  automática do mesmo pedido. Reabra o Launcher ou a Central enquanto ela
  estiver em curso e verifique que o perfil é reaproveitado e que há uma
  única tarefa de substituição.
- Com o ZIP oficial do Bedrock, provoque uma falha de rede local depois de
  verificar o pacote. Confirme que a nova tentativa usa o cache e preserva
  o ZIP original. Repita com um ZIP inválido e confira que a seleção continua
  disponível para correção.
- Confira as mesmas ações pelo menu padrão e por uma cena do Theme Studio.
  Use a Central Desktop para verificar o estado do componente e do perfil
  após a recuperação.
- Na cena criada no Theme Studio, ligue nome e avatar às quatro posições da
  partida. Na prévia, exiba e oculte o avatar de cada camada pelo inspetor e
  confira o mesmo resultado no palco e na prévia audiovisual. Depois de salvar,
  confira os vínculos das quatro posições. Compare a ordem dos nomes com a do
  supervisor durante a entrada de outro jogador. Enquanto a entrada está pendente,
  o novo perfil deve aparecer no menu de participantes. O painel recebe o nome
  após a confirmação do servidor, e o avatar aparece quando o jogador conectado
  tiver optado por ele.
  Durante a reconexão, confira que o nome conserva a posição e o avatar some
  até confirmar o retorno.
- No Java e no Bedrock, abra um destino recente e solicite outro mundo local
  do perfil. Enquanto o cliente ainda não gravou o mundo, confira que o
  destino anterior continua destacado. Depois de gravar, confira que o
  Launcher destaca o mundo mais recente e mantém os favoritos. Repita com
  uma recusa do provedor e com outro perfil para verificar a independência
  do histórico. No Bedrock, preserve também o atalho do servidor recente.
- No Java, abra uma instância pelo Launcher e escolha um mundo dentro do jogo.
  Após gravar, reabra o Launcher e retome esse mundo. Uma gravação em outra
  instância ou em outro perfil deve manter a seleção da instância aberta.

O estado observado e as evidências por cenário ficam no
[item Minecraft do catálogo](../status/items/minecraft-platform.json).
