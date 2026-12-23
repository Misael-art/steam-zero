# Studio · Autoria visual de experiências e Jornadas

Entrega iniciada em 2026-11-06 sobre `aff0f65c52ec4d311c7d5961ee125d5ed5a19bb3`
(branch `codex/product-recovery-2026-10-16`). Item de status:
`docs/status/items/studio-visual-authoring.json`. Workstream:
`docs/status/workstreams/studio-visual-authoring-2026-11-06.json`.

## Procedência do design

A [referência aprovada pelo proprietário](../09-operations/evidence/2026-11-06-studio-autoria-visual/README.md)
está preservada como evidência de design. O protótipo navegável acompanha
os guias de cena e Jornada, duas artes fictícias e sete capturas. Os testes
do produto usam PNGs sintéticos gerados em tempo de execução.

## Decisões e contratos

| Decisão | Motivo | Contrato |
| --- | --- | --- |
| Nova versão `experience-journey-v3`, aditiva sobre v2. Documentos v2 continuam v2 e só migram quando o autor usa natureza, layout, `launchRequest` ou os eventos `complete`/`context-missing`. | v2 tem `additionalProperties: false`; gravar campos novos em v2 quebraria leitores. Migração sob demanda preserva todos os documentos e testes existentes. | `src/steamzero/schemas/experience-journey-v3.schema.json`, `migrate_journey_v2_to_v3`, `uses_v3_features` |
| Instância = menu com `nature` (`free`, `platforms`, `games`, `categories`, `direct-launch`, `transition`, `session`, `recovery`). `NATURE_EVENTS` publica as saídas de cada natureza. | O ID do menu já é a identidade estável; mover, renomear e trocar a natureza preservam o ID. | `NATURE_EVENTS`, operação `set-nature` |
| Troca de natureza não apaga ligações: a saída incompatível fica no documento com `JOURNEY-NATURE-OUTPUT-INCOMPATIBLE` até ser remapeada (`update-connection`) ou removida. | Pedido do aceite: manter a referência disponível. | `_nature_diagnostics` |
| Exclusão com impacto: `removal-impact` lista ligações de entrada/saída; `delete-instance` remove a instância e suas ligações; Desfazer restaura tudo pelo histórico transacional. A entrada não pode ser excluída sem nova entrada. | `remove-menu` existente exige substituto; a autoria visual precisa de excluir-e-desfazer. Ambas convivem. | `JourneyStudioService.removal_impact`, operação `delete-instance` |
| Lançamento pertence ao serviço. `JourneyExecutor.request_operation` registra a intenção (recusa duplicata com `operation-pending`); só `resolve_operation(token, resultado)` com o resultado observado avança para o destino de sucesso, falha ou tempo esgotado. Token antigo devolve `stale-response` e mantém o contexto atual. | Sessão confirmada somente após o resultado do serviço; prevenção de pedido duplicado e de resposta atrasada. | `request_operation`, `resolve_operation` |
| `direct-launch` lê `launchRequest` (`context` ou `fixed`). Sem jogo no contexto, segue a ligação `context-missing` (rota para escolher um jogo). | Entrada que pede lançamento. | `JOURNEY-LAUNCH-REQUEST-MISSING`, `JOURNEY-LAUNCH-CONTEXT-ROUTE`, `JOURNEY-LAUNCH-OUTCOME-MISSING` |
| Validação: ciclo exclusivamente automático continua bloqueado (`JOURNEY-AUTOMATIC-CYCLE`); ciclo com escolha da pessoa é aceito; instância alcançável sem saída gera `JOURNEY-DEAD-END` (aviso); transição sem término roteado gera erro. | Caminho sem saída segura deve aparecer ao autor sem invalidar rascunhos v2 antigos. | `validate_journey` |
| Cena: documento `steamzero-scene-authoring-v1` com mestres por SHA-256, camadas em coordenadas normalizadas do palco 16:9 e receita declarativa (brilho, saturação, preset, enquadramento, ponto focal). | "Renderize, não edite": o master nunca é reescrito; a mesma foto serve a várias camadas com tratamentos diferentes; a composição sobrevive ao redimensionamento da janela. | `src/steamzero/domain/scene_authoring.py` |
| Mídia: o serviço copia o arquivo escolhido uma vez para o armazenamento de mestres do projeto (`$XDG_DATA_HOME/steamzero/scenes/masters/<sha256>`), identifica o tipo pelo cabeçalho (PNG/JPEG/WebP) e reporta `available`, `missing` ou `changed` sem substituir a fonte. | Fonte movida ou removida não quebra o projeto; fonte alterada é detectada pelo hash. | `SceneStudioService`, `resolve_master` |
| Busca e filtro da biblioteca só localizam mestres; o tratamento visual é propriedade da camada. | Separação pedida no design. | `SceneAuthoringSession.library` |
| Inspetor em pixels de referência de um palco 1280 × 720; o documento continua normalizado. Geometria exata (`set-geometry`), tipografia de texto (`style`: tamanho relativo à altura, cor `#rrggbb`, peso, alinhamento, família), renomear, copiar/colar/duplicar (área de transferência da sessão, IDs novos, deslocamento de 2 %), remoção múltipla, renomear/remover cena. Texto legado recebe a tipografia padrão na validação; `style` em imagem é recusado. | Valores legíveis com unidade junto do controle; recusa mantém documento e histórico, e os campos voltam ao valor do documento. | `set_geometry`, `set_text`, `validate_text_style`, `copy`/`paste`/`duplicate`, `remove_layers`, `rename_scene`/`remove_scene` |
| Alterações pendentes e rascunho: `dirty` compara com a última revisão salva ou aberta. Cada edição aceita grava `<projeto>.scene.draft.json`; salvar promove e retira o rascunho. Um rascunho anterior diferente fica **pendente**: não é sobrescrito por edições novas nem por salvar até o autor recuperar (edição desfazível) ou descartar. Falha ao gravar o rascunho não reprova a edição e aparece como aviso. `create` recusa projeto já salvo; o editor abre o salvo. Fechar com alterações pede Salvar e fechar / Fechar e manter rascunho / Continuar. | Fechamento, queda do processo ou falha de escrita não perdem o que o autor viu; nunca há sobrescrita silenciosa. | `SceneStudioService._write_draft`, `_draft_pending`, operações `restore-draft`/`discard-draft`, `sceneCloseGuard` |
| Compilação para o renderer comum: `compile_scene` traduz a cena para o IR de cena compilada que o `SceneEsdeView` do Launcher já desenha (layout normalizado, `source` por master, `fontSize`/cor de texto). `SceneStudioService.compiled` lê somente a revisão **salva** e informa o hash dela. Recursos que esse renderer ainda não executa (receita de cor, `cover`, ponto focal, alinhamento/família/peso de texto) e mestres ausentes/alterados saem como perdas por camada, com estado `partial`. | Preview e Launcher devem consumir a mesma revisão persistida pelo mesmo componente (seção 22.10); perdas explícitas em vez de paridade presumida (22.8). | `compile_scene`, `SceneStudioService.compiled` |
| Bridge: rotas allowlisted `/studio/scene/{create,load,list,import-media,restore-media,transact,save}` e `/journey/studio/{removal-impact,natures}`; novas operações de Jornada entram em `_JOURNEY_OPERATION_FIELDS`. | Mesmo regime das rotas existentes: chaves exatas, recusa estruturada "nenhuma mudança foi feita". | `desktop_ui.py`, `desktop_contracts.py` |

## Critérios de aceite

Níveis: **M** = modelo/serviço (pytest), **Q** = Qt offscreen pela bridge real,
**L** = Launcher instalado, **H** = hardware. Um nível não promove o outro.

| # | Cenário | Resultado observado | Prova | Pendente |
| --- | --- | --- | --- | --- |
| 1 | Autoria visual: importar foto, soltar, mover, redimensionar pela alça com proporção, Shift-selecionar, alinhar, tratar, redimensionar a janela (1440×900 → 1024×740), desfazer/refazer, salvar, reabrir. | Geometria normalizada idêntica após resize e reabertura; receita preservada; 2 mestres `available` após reabrir; fonte removida continua íntegra pelo armazenamento de mestres; arquivo inválido e falha de escrita preservam o projeto. | M: `tests/unit/test_scene_authoring.py`; Q: `tests/integration/test_studio_scene_authoring_e2e.py` (mouse pelo `qmltestrunner`) | L/H: arraste vindo do gerenciador de arquivos e pasta de rede; aparência em GPU real. A prévia do editor renderiza a receita (saturação, brilho, presets mono/quente/frio) pelo `MediaMultiEffectRenderer` compartilhado, sem alterar o master; medição em GPU real pendente. |
| 2 | Lançamento direto: entrada `direct-launch` com jogo do contexto ou fixado. | Sem contexto → rota para escolher jogo; falha e tempo esgotado → recuperação; resposta antiga descartada; segundo pedido durante o primeiro recusado; sessão só após `operation-success`. | M: `test_direct_launch_*` em `tests/unit/test_journey_authoring_v3.py` | Launcher (fonte): `JourneyRuntime` registra o pedido com token e prazo; `LauncherMain.qml` informa `operation-success` quando o shell observa o emulador visível, `operation-failure` em recusa ou estado `failed`, e `timeout` pelo `journeyOutcomeTimeout`; token antigo é ignorado (`test_observed_launch_*` em `tests/unit/test_launcher_journey_runtime.py`). Pendente: prova no Launcher instalado e hardware. |
| 3 | A plataformas → B jogos → C transição → D sessão com bezel. | Seleção leva filtro `platformId` a B; `play` gera pedido; após sucesso observado vai a C; `complete` encaminha a D; bezel `aura-default` publicado no estágio. | M: `test_platform_game_fade_session_and_shared_list_from_two_origins` | L/H: bezel no adapter real e fallback visual instalado. |
| 4 | Ramificação e retorno: A → categorias ou jogos; duas origens para a mesma lista com filtros próprios; retorno da sessão restaura menu, seleção, filtros, foco e rolagem; resposta atrasada preserva o contexto recente. | Restauração exata por histórico; `restore_return_context` com geração antiga recusado sem alterar a seleção atual. | M: `test_return_after_session_restores_selection_filters_focus_and_scroll`, bindings em `test_platform_game_fade_session_*` | L/H: foco e rolagem no Launcher instalado com controle. |
| 5 | Edição e recuperação: Jornada vazia, trocar natureza, remapear saída, excluir destino referenciado e desfazer, ciclo manual válido, ciclo automático bloqueado, salvar/reabrir em perfil isolado, regressão v2, arquivo inválido. | IDs preservados; saída incompatível sinalizada e remapeada; exclusão mostra impacto e Desfazer restaura instância e ligação; ciclo automático impede salvar; v2 permanece v2 até usar recurso v3. Mapa Qt: arrastar cartão emite `set-layout`; "Saída →" + cartão destino emite a ligação. | M: `tests/unit/test_journey_authoring_v3.py`; Q: `test_02_graph_drag_and_link`; regressão: suítes `test_experience_journey*`, `test_journey_studio*`, `test_launcher_journey*` | L/H: percurso no Launcher instalado. |

## Retomada

No host novo, siga o [guia de retomada](../recovery/2026-10-16/RETOMADA-HOST-NOVO-2026-10-24.md)
para preparar a raiz única e o ambiente gerenciado. No checkout pronto:

```bash
cd "$HOME/Projects/SteamZero"
. .steamzero-dev/env.sh
rtk proxy .venv/bin/python tools/run_tests_isolated.py -q \
  tests/unit/test_scene_authoring.py \
  tests/unit/test_scene_studio.py \
  tests/unit/test_journey_authoring_v3.py \
  tests/unit/test_launcher_journey_runtime.py \
  tests/integration/test_studio_scene_authoring_e2e.py
```

O teste Qt exige `qmltestrunner` do Qt 6 (`--ui` no bootstrap do Arch/Manjaro).
No Manjaro o binário Qt 6 é `/usr/lib/qt6/bin/qmltestrunner`; o `qmltestrunner`
do `PATH` pode ser de outra versão.

### Cena de autoria no Launcher (lote 2, 2026-11-28)

A etapa de menu aceita a aparência `{"mode": "authored-scene", "projectId",
"sceneId"}` (v3; usar esse modo migra um v2). O inspetor da Jornada lista as
cenas **salvas** (`authoredScenes`) e aplica "Usar cena do Studio". A prévia
(`desktop_ui`, engine-preview) e o Launcher (`resolve_journey_theme`) chamam o
mesmo `resolve_journey_authored_scene`: `compiledScene` da revisão salva, hash
(`sceneRevision`) e perdas. A cobertura usa a chave
`authored:<projectId>/<sceneId>` (`scene_reference_key`), separada das cenas
RetroFE. O `SceneEsdeView` executa os campos nativos do IR: `fit` com `cover`
exato pelo ponto focal (mesmo cálculo no editor), efeitos da receita pelo
`MediaMultiEffectRenderer` e tipografia (peso, família, alinhamento, quebra).
No renderer de software o elemento é observado como `partial`. Provas e
capturas: [paridade Studio × renderer](../09-operations/evidence/2026-11-28-studio-scene-renderer-parity/README.md).

### Efeitos e timeline da camada (lote 3, 2026-11-28)

O inspetor abre a edição de contraste, desfoque, colorização e opacidade sobre o
master existente. Os campos usam o catálogo de efeitos permitidos pelo motor.
O canvas e a revisão publicada usam a mesma projeção da receita. O renderer
de software mantém a foto disponível e sinaliza o tratamento indisponível.

A timeline edita **Entrada**, **Saída** e **Mudança de destaque** por camada.
Cada evento aceita até 16 quadros entre 0 e 10.000 ms, com deslocamento,
opacidade, escala e curva. Em imagens, **Definir desfoque neste quadro**
controla o raio. Quadros sem raio próprio conservam o último valor explícito
ou começam pelo valor da receita. Para um logo iniciar desfocado e ganhar
nitidez entre 1 e 2 segundos, grave o mesmo raio em 0 e 1.000 ms e use 0 px
em 2.000 ms. A régua permite conferir os estados intermediários.

**Repetir** reinicia a Entrada ou a Mudança de destaque enquanto o evento
continuar ativo. A Saída executa uma vez. Na troca de menu, a cena seguinte
já recebe comandos enquanto a saída anterior termina. Com movimento
reduzido, a cena mostra o estado final do evento. Sem efeitos gráficos, o
renderer de software conserva a imagem e registra a renderização como parcial.
A prévia identifica o rascunho. Ao salvar, o Launcher resolve a mesma revisão
persistida e a mesma configuração de eventos.

Use **Ação ao ativar** em texto, imagem, vídeo ou wheel para ligar uma
camada a uma ação oferecida pelo menu da Jornada. Um logo, por exemplo,
pode abrir **Controles** com clique ou confirmação por teclado quando
esse comando estiver disponível no Launcher.

A primeira edição que usa efeitos adicionais ou timeline migra o documento para
`steamzero-scene-authoring-v2`. Abertura, edição legada e regravação de v1
preservam v1. O histórico permite desfazer a primeira edição e recuperar a
revisão anterior. As capturas e verificação estão no [recibo de paridade](../09-operations/evidence/2026-11-28-studio-scene-renderer-parity/README.md#efeitos-e-timeline-da-camada).

### Wheel de master único pela Cena (seção 22.5, 2026-11-28)

"Criar wheel com estes logos" na biblioteca cria uma camada `wheel` (documento
v2) com 2 a 12 masters da biblioteca, cada um usado uma vez. O inspetor edita
a ordem e os logos, a aparência lateral (monocromático ou silhueta com cor,
opacidade e escala), o centro (escala, saturação, contorno por alpha com
largura e cor) e a transição (duração, curva, redirecionar ou encerrar ao
trocar de foco); ◀ ▶ navegam a prévia sem alterar o documento e "Usar este
foco como inicial" grava o foco inicial.

`compile_wheel` resolve a wheel uma vez por posição de foco pelo
`resolve_scene_layouts` da Theme Engine, com as receitas `side` (grayscale ou
silhouette) e `center` (saturation e outline `mask: alpha`) sobre o mesmo
master, e transições `move` do motor. Editor e Launcher (`SceneEsdeView`, tipo
`wheel`) desenham o mesmo estado pelo `SceneWheelView` → `SceneRepeater` →
`SceneRecipeImage`; as chaves estáveis mantêm os delegates e tornam a troca de
foco interrompível. O armazenamento do projeto guarda só os masters; variantes
não são persistidas. No renderer de software (ou alto contraste) as receitas
não são desenhadas: o foco continua distinguível por escala, opacidade e uma
moldura geométrica, e a observação do item é `partial`. Movimento reduzido
remove as transições.

### Recorte e máscara (2026-11-28)

"Tratamento da foto" ganhou máscara (nenhuma, arredondada com raio, elipse) e
recorte por lado em % do original. Ambos são receita v2 não destrutiva; a
compilação publica o recorte com as dimensões do master e editor e Launcher
desenham pelo `sourceClipRect` e pelo `SceneMaskEffect`. Sem MultiEffect a
máscara não é desenhada e o elemento fica `partial`, com aviso no inspetor.
[Evidência](../09-operations/evidence/2026-11-28-studio-crop-mask/README.md).

### Variantes por proporção (2026-11-28)

O seletor de proporção do canvas mostra o palco em 16:9 (Full HD, geometria
base), 16:10 (Deck) ou 21:9 (ultrawide). Fora de 16:9, mover, redimensionar,
setas e campos numéricos gravam a variante da camada com `set-geometry` e
`aspect`. Sem variante, a camada herda a composição de referência. O
alinhamento opera na base e fica indisponível, com explicação, fora de
16:9. A compilação publica `variants`. O `SceneEsdeView` escolhe a variante
da proporção mais próxima do seu tamanho.

O serviço numera cada snapshot da sessão na ordem de processamento
(`revision`). O editor descarta snapshots anteriores ao exibido e respostas
atrasadas de outra sessão. Reabrir adota uma nova sessão.

### Âncoras de composição

Use **Âncora da camada** para fixar uma camada visual a um canto, uma
borda ou ao centro. O Studio conserva o formato da camada e a distância
em relação a esse ponto, na escala em que o palco 16:9 cabe no destino.
**Proporcional ao palco** é o comportamento inicial e continua sendo usado
pelas cenas antigas. Uma variante manual para a proporção exibida prevalece
sobre a âncora. **Remover variante** volta ao posicionamento calculado.

Canvas, prévias e Launcher usam a revisão da Cena com a mesma âncora.
O renderer calcula a posição pela proporção real da tela quando a camada
herda a âncora. A timeline mantém o deslocamento relativo à posição da
camada, inclusive ao redimensionar a janela.

### Abrir projetos e ajustar opacidade

Use **Projetos** no editor de Cena para trocar para outra composição salva.
Se houver uma edição pendente, salve antes de trocar ou mantenha a edição
no rascunho do projeto atual. O Studio oferece esse rascunho quando você
reabrir o projeto.

Selecione uma camada e ajuste **Opacidade** no inspetor, entre 0% e 100%.
O palco e o renderer usam o mesmo valor. A árvore continua oferecendo acesso
à camada transparente. O valor salvo acompanha a cena no ZIP da Jornada.

### Alinhamento e espaçamento

Na árvore, use **Shift+clique** ou **Shift+Espaço** para acrescentar ou
retirar camadas, grupos e subgrupos da seleção. **Manter grupos juntos**
considera cada grupo totalmente selecionado como um bloco. Desmarque a opção
para alinhar ou espaçar os membros individualmente.

Os botões de **Alinhar** usam o palco como referência para um único item e
o contorno combinado para vários. **Espaçamento uniforme** requer três itens
ou mais e iguala os vãos entre seus contornos no eixo escolhido, incluindo
camadas ou grupos girados. A operação preserva as distâncias internas de cada
bloco, as dimensões e o empilhamento.

O ajuste usa a proporção em edição, inclusive 16:10 e 21:9. Só as camadas
movidas ganham ou atualizam uma variante. **Desfazer** reverte a operação
inteira. Desbloqueie as camadas selecionadas antes de fazer o ajuste e, para
distribuir, deixe espaço suficiente no eixo escolhido.

### Grupos de camadas

Selecione duas ou mais camadas do mesmo nível e clique em **Agrupar camadas**.
O grupo pode ser nomeado no inspetor e recolhido na árvore. No palco,
clicar em um membro seleciona o grupo mais externo. Selecione uma camada
ou um subgrupo na árvore para editar somente aquele item.

Use a alça à esquerda do item para reorganizar a árvore. Soltar no
centro de um grupo muda o grupo pai e preserva o empilhamento. Soltar
acima ou abaixo muda também a ordem de desenho. Um grupo sobe ou desce
como bloco, com a ordem interna preservada. Os comandos **Mover para…**,
**Nível acima**, **Acima** e **Abaixo** oferecem as mesmas operações pela
seleção. Um grupo pode manter um único membro e é removido se ficar vazio.

Arraste ou use as setas para mover a seleção em uma única operação.
Na proporção alternativa, o movimento grava as variantes dos membros
sem alterar a composição 16:9. **Desagrupar** mantém todas as camadas.
Uma cópia da seleção inclui cada grupo completo com IDs novos.

Selecione um grupo ou subgrupo para ver o contorno que abrange todas as
suas camadas no palco. Arraste as alças para redimensionar ou use os campos
**X**, **Y**, **Largura** e **Altura** do inspetor. **Manter proporção do
grupo** está ativo por padrão. Durante o arraste, **Shift** inverte essa
opção. Informe um ângulo e clique em **Girar (°)** para girar em torno do
centro do contorno. Se houver uma camada bloqueada, desbloqueie-a primeiro.

Selecione uma camada visual ou um grupo e arraste a alça **↻** no palco
para girar com retorno visual. **Shift** encaixa o ângulo em passos de 15°.
Use **Girar 90°** no inspetor de uma camada ou **Espelhar ↔** e **Espelhar ↕**
no inspetor da camada ou grupo. A transformação usa o centro da seleção na
proporção ativa.

Redimensionar ou girar um grupo transforma cada camada descendente uma vez.
O gesto inteiro pode ser desfeito de uma vez. Na proporção alternativa, a
operação grava as variantes daquele formato. Variantes manuais já existentes
conservam sua geometria quando a base 16:9 muda. A revisão salva e o ZIP da
Jornada guardam as transformações para o renderer compartilhado, preservando
os masters, os vínculos e a ordem de desenho.

Os grupos e os vínculos entre pai e filho são salvos na Cena e acompanham
o ZIP da Jornada. Agrupar e desagrupar preservam os IDs, o empilhamento e
a configuração das camadas. Desagrupar promove os filhos ao nível do
grupo removido. O Launcher desenha o empilhamento da revisão salva.

### Camadas com dados e ações da Jornada

O inspetor de texto permite escolher título, plataforma, ano ou gênero da
seleção atual. A camada guarda a ligação ao campo público e o texto informado
pelo autor como alternativa quando o campo estiver ausente ou com tipo
incompatível. A Cena usa dados de exemplo. O Launcher lê a seleção corrente
pelo renderer compartilhado, usando a mesma revisão salva.

A mesma camada pode pedir `select` ou `play`. A Jornada determina a
disponibilidade pelo evento publicado no menu atual e só encaminha pedidos
com seleção vigente. O serviço existente continua responsável por resultado
e correlação do pedido. A prévia mantém a ação desabilitada. No Launcher,
setas horizontais percorrem os itens e as verticais percorrem as ações
disponíveis da cena. A ponte preserva configuração e histórico ao editar,
desfazer e reabrir a cena.

O inspetor também oferece desenvolvedora, publicadora, data de lançamento e
número de jogadores. Camadas de imagem podem acompanhar capa, logo, ícone,
arte de fundo, letreiro ou captura do item selecionado. O canvas de edição
mostra o master de reserva e a prévia da Jornada usa a mídia do item atual.
Se a mídia estiver ausente ou a decodificação falhar, o renderer mostra o
master. O recorte manual pertence ao master. Cores, enquadramento e máscara
continuam definidos pela receita da camada.

Traga fontes TTF ou OTF pela biblioteca da Cena e escolha o arquivo no
inspetor da camada de texto. O projeto guarda o SHA-256 e inclui uma cópia do
original no ZIP, mesmo quando várias camadas compartilham a face. O editor e
o renderer usam o estilo da face carregada. Se o arquivo faltar, o texto
volta para a família e o peso escolhidos no inspetor. A recuperação da
biblioteca aceita somente o original com o mesmo SHA-256.

Para montar um carrossel, selecione **Capa do jogo** como fonte e escolha a
posição de cada camada em relação ao foco. Monte a capa central e as laterais
nas dimensões de cada proporção. **Prévia com a biblioteca** usa a seleção
publicada de jogos e permite trocar de item por clique, teclado ou pelos
botões **Anterior** e **Próximo**. Uma posição sem capa usa a imagem de
reserva da camada. Um catálogo curto ocupa os slots sem repetir jogos.
O ZIP leva as posições e os masters da cena. As capas dos jogos são lidas
da biblioteca quando o tema é aberto.

Com o atalho **SteamZero (Desenvolvimento)** configurado para uma coleção
local, **Prévia com a biblioteca** lê as capas, capturas e vídeos dos jogos
diretamente da coleção. Escolha a plataforma e use os botões de página
para percorrer mais de 64 jogos. A associação usa a plataforma e o nome
exato do arquivo. Jogos que têm capa e vídeo aparecem primeiro. A prévia
usa os arquivos de origem em modo somente leitura.

O atalho pode indicar a raiz com `STEAMZERO_STUDIO_PREVIEW_LIBRARY` e a
plataforma inicial com `STEAMZERO_STUDIO_PREVIEW_PLATFORM`. Essa fonte usa
o catálogo de plataformas do RetroFE e as pastas `roms` e `media` da raiz.
A seleção alimenta somente a prévia da Cena e fica fora do ZIP.

Use **Coleção…** na barra de cenas para indicar o nome de uma coleção RetroFE.
No atalho de desenvolvimento, **Prévia da coleção** usa os títulos das listas
`.sub` e oferece as plataformas que elas indicam. As camadas de texto ligadas
a **Título** podem ocupar posições acima e abaixo do jogo em foco. Cada
coleção pode ter sua própria cena editável. Para usá-la na Jornada, selecione
a cena como aparência do menu e configure a fonte desse menu.

Para coleções com `menu.txt`, a prévia mantém a ordem das entradas desse
arquivo. **Abrir** e **Enter** seguem a cena que a Jornada salva associa
à coleção ou abrem a lista de jogos da plataforma. **Voltar** recupera
a seleção anterior. Listas de opções do RetroFE aparecem como rótulos.
A navegação por esse catálogo local funciona na prévia do Studio.

No inspetor, marque uma camada de texto ou imagem com **Mostrar durante o
salto de letra** para compor o índice. Uma camada de texto pode usar
**Letra do índice** como conteúdo. **Mostrar índice** exibe as camadas
no canvas. Na prévia, **PgUp** avança para a próxima inicial e **PgDn**
volta para a anterior. O índice aparece durante o salto, some sozinho
e também pode ser fechado com **Esc**. O atalho entre iniciais atravessa
as páginas quando a prévia da biblioteca local oferece paginação.

As camadas de texto também podem voltar, pedir nova tentativa ou abrir partidas
salvas. Voltar exige histórico, nova tentativa exige evento publicado e
seleção vigente, e abrir partidas salvas exige a capacidade da sessão. Os
mesmos eventos da Jornada atendem teclado, ponteiro e acessibilidade.

### Exportar e importar no Studio

Para compartilhar uma cena, salve o projeto, vincule a cena a um menu e use
**Exportar** na Jornada. A confirmação lista o documento da Jornada, os
projetos de cena na revisão salva e as imagens originais identificadas por
SHA-256. Um original usado por vários projetos ocupa uma entrada no ZIP.
Originais ausentes ou alterados impedem a exportação. O pacote tem orçamento
de 32 projetos, 128 originais e 36 MiB para cenas e imagens.

**Importar** abre uma cópia editável da Jornada e registra cópias dos projetos
da Cena com IDs novos. As referências são atualizadas, os originais idênticos
são reaproveitados e os projetos locais ficam disponíveis com o estado
anterior. Salve a Jornada importada quando quiser guardá-la. Pacotes
anteriores continuam aceitos. A importação identifica os projetos externos
referenciados por esses pacotes.

Para um tema nativo, use **Exportar ZIP** no editor de temas e **Importar tema
ZIP** no catálogo. A Central mostra os dados do manifesto para revisão.
Quando o ID já existe ou há dados preservados, use **Importar cópia** para
receber um tema editável com ID próprio. **Abrir no editor** permite conferir
o resultado. Os temas nativos referenciados pela Jornada usam seus próprios
pacotes.

O ZIP da Jornada pode incluir cenas RetroFE já compiladas e temas ES-DE que
foram adquiridos pelo catálogo. O índice registra a identidade e a revisão,
preserva os créditos e relaciona os arquivos por SHA-256. XML, includes e
outros arquivos usados por esses temas mantêm os caminhos relativos declarados.
Um recurso compartilhado entre RetroFE e ES-DE viaja uma vez e reaproveita o
blob existente no destino. O Studio e o Launcher resolvem a mesma cena ES-DE.

A confirmação de exportação mostra o que está incluído e o que precisa ser
obtido separadamente. O transporte incorpora dependências declaradas como
CC0 1.0, CC BY 4.0 ou CC BY-SA 4.0, com os créditos do pacote. As demais
licenças aparecem como referência externa. Arquivos indisponíveis, inválidos
ou acima do orçamento também ficam como referência externa. O pacote usa
até 32 dependências, 256 recursos de tema e o orçamento compartilhado de
36 MiB para projetos, originais e recursos.

A importação confere revisões e hashes antes de publicar. Se já houver outra
revisão com o mesmo ID, o Studio recusa a cópia e preserva a revisão local.
Dependências idênticas são reutilizadas e a Jornada importada continua editável.

### Recuperar originais da Cena

Na biblioteca, marque **Só indisponíveis** para localizar originais ausentes
ou alterados. Selecione um item para abrir **Restaurar original**. O mesmo
comando aparece no inspetor de uma camada vinculada à mídia indisponível.
Escolha uma cópia exata do original. A conferência usa SHA-256, tamanho e
metadados do arquivo. A cópia pode ter outro nome ou estar em outra pasta.

Uma recuperação bem-sucedida mantém os IDs das camadas e do original, as
receitas e o histórico. A revisão salva e o rascunho permanecem idênticos.
Todas as camadas que referenciam o original voltam a usá-lo. O Launcher
encontra a mídia quando volta a carregar a Cena salva, e a exportação
volta a incluir o original uma única vez.

### Áudio e vídeo da Cena

**Adicionar mídia** aceita imagens, áudio WAV PCM e vídeo MP4 ou WebM. Clique
em um item da biblioteca ou arraste-o para inserir uma camada. A Cena guarda o
original por SHA-256 e inclui o arquivo no ZIP da Jornada. A etapa que usa a
Cena salva carrega a mesma configuração no Launcher.

A biblioteca combina busca pelo nome, origem e tipo de mídia. Com foco na
grade, use as setas para escolher um original e **Enter** ou **Espaço** para
inseri-lo no centro da cena. A wheel usa somente as imagens que correspondem
aos filtros atuais.

No inspetor, **Reprodução** permite iniciar a mídia **Ao entrar na cena** ou
**Ao mudar a seleção**. Ajuste volume, repetição e atraso (até 15.000 ms
após o evento). Use **Limite (ms)** para limitar cada reprodução a até
60.000 ms. O valor zero deixa a mídia tocar até o fim natural ou enquanto a
cena estiver ativa, conforme a repetição. Camadas antigas conservam a
reprodução automática.

O vídeo pode acompanhar o clipe publicado pelo jogo selecionado. Nesse caso,
o master do projeto volta a ser usado se a publicação estiver ausente ou
falhar na decodificação. Uma Cena aceita até quatro camadas audiovisuais e
mídias de até 8 MiB cada, dentro do orçamento existente do projeto.

Use **Vídeo da biblioteca** para inserir um quadro ligado ao jogo em foco.
Coloque abaixo dele uma camada de captura ou capa para servir de reserva.
A captura continua visível até o primeiro quadro do clipe e volta a aparecer
se o jogo estiver sem vídeo ou o clipe falhar. A prévia abre com o som
desativado e libera o vídeo quando você a fecha. O backend Qt Quick por
software mantém a imagem de reserva e informa essa limitação. Para conferir
os quadros de vídeo em fonte, o atalho de desenvolvimento pode iniciar a
Central com `STEAMZERO_DESKTOP_QT_QUICK_BACKEND=opengl`.

**Prévia audiovisual** reproduz a revisão em edição. Use **Simular mudança
de seleção** para conferir as camadas disparadas por esse evento. O som
começa desativado e pode ser habilitado pela opção **Ouvir na prévia**.
Parar ou fechar libera os players. No Launcher, a confirmação da nova
seleção dispara a animação de destaque e a trilha. O atraso da trilha
é contado a partir desse evento. A seleção inicial serve de referência.
Ao sair da cena, os players são liberados. Movimento reduzido
mantém a composição disponível sem reproduzir
vídeo. QtMultimedia ausente, erro de decodificação ou falta de saída de áudio
aparecem como indisponibilidade na prévia.

Instalação do SteamZero, boot e prova física permanecem no aceite final.

## Menus e índice da Jornada no Launcher

Na Jornada, escolha **Conexões deste menu** como fonte. Cada conexão
**Navegar** acionada pelo evento de rota vira uma linha, com o rótulo e a
ordem definidos no mapa. A linha só abre a conexão que a originou.
Menus de jogos usam a biblioteca pública e os filtros gravados na Jornada.

O Launcher abre diretamente a cena salva de menus com essa fonte e de
menus com um índice autorado. Clique sobre um título de navegação ou
selecione-o com as setas e pressione **Enter**. A visualização **Lista**
continua disponível e abre os mesmos destinos. Nos jogos, **PgUp/PgDn**
percorrem as iniciais do resultado inteiro. **Esc** fecha a letra quando
ela está visível. O próximo **Esc** volta ao menu anterior e restaura a
seleção que abriu a rota.

No atalho de desenvolvimento do Aeon Nox, o Launcher usa as revisões salvas
no Studio e um catálogo isolado em modo de leitura. Capas e vídeos são
consultados no acervo local. Os arquivos do acervo não entram no ZIP da
Jornada. As opções de configuração RetroFE têm rótulos informativos na
prévia do Studio.

## Biblioteca da cena e mídia vinculada

Use **Categoria de asset** no painel esquerdo para filtrar os originais
do projeto. A categoria inicial usa a pasta ou o nome do arquivo quando
estes indicam um tipo conhecido. Use **⋯** no cartão de imagem para
alterar a categoria. A alteração é salva com o projeto.

Arraste um cartão de imagem ou vídeo para o ponto desejado do palco.
Escolha **Fixa** para usar o original em todas as exibições. Escolha
**Dinâmica** para seguir a mídia do jogo em foco ou, em camadas de
imagem, para alternar entre dois originais conforme a plataforma ou a
hora local. A regra por horário aceita intervalos que passam da meia-noite.
A mídia do jogo ausente ou a condição não atendida usa o original.

Depois de inserir a camada, abra a configuração no inspetor para revisar
o vínculo. A camada continua disponível para ajuste de posição, tamanho
e tratamento. O vínculo ao jogo usa os papéis publicados pelo catálogo.

## Abrir o SteamZero com uma Jornada do Studio

Na Central, **Temas** abre o **Studio de temas** em **Cenas e projetos**.
Use **Projetos** para reabrir uma cena e **Jornadas** para editar os menus
e as etapas. **Editar aparência** dá acesso aos ajustes de cores,
tipografia, mídia e demais propriedades do pacote.

Salve a Jornada e escolha **Ativar no Launcher**. A Central passa a abrir
esse projeto pelo botão **Launcher**. Para começar diretamente no tema pelo
atalho de desenvolvimento ou pelo comando `steamzero desktop open`, marque
**Abrir SteamZero nesta Jornada**. Desmarque para voltar a iniciar na Central
e manter o mesmo tema disponível pelo botão.

Em tela cheia, **Voltar à Central** ou **F3** retorna à Central. Enquanto um
jogo estiver ativo, encerre a sessão pelo painel **F1** para voltar primeiro
ao tema. O comando `steamzero desktop ui` sempre abre diretamente a Central.

O Launcher lê a biblioteca indexada no mesmo perfil da Central. Se faltar
o índice, abra **Emulação**, use **Varrer** e reabra o Launcher ao concluir.

## Apresentação dos controles

No Launcher, pressione **F2** para ver os dispositivos conectados e
as portas de P1 a P8. Durante uma sessão, abra o controle da sessão
com **F1** e escolha **Controles**. O seletor troca as portas quando
a porta escolhida já tem outro dispositivo. O SteamZero salva essa
preferência para as próximas sessões.

No atalho de desenvolvimento com catálogo isolado, o painel lê os
controles conectados e salva a ordem apenas no perfil de desenvolvimento.

A apresentação padrão usa as artes instaladas localmente para o
EmuAtlas quando encontra o catálogo de controles. A arte genérica
mantém a identificação legível quando o catálogo não está disponível.

No Studio, vincule uma camada de texto a **Nome do controle** ou
uma camada de imagem a **Ícone do controle** e selecione o jogador.
A posição, o tamanho e o tratamento continuam editáveis. A camada
usa seu conteúdo de reserva quando a porta não tem o valor vinculado.
O evento **Abrir painel de controles** pode ser ligado a um elemento
da cena do Launcher. Na Jornada, escolha uma cena salva para a
aparência de **Tela da sessão** ou **Bezel**. Essas cenas podem ser
vistas nas abas de controles do Launcher e seguem com o ZIP da
Jornada. Os ícones continuam sendo obtidos no host que exibe o tema.

O RetroArch Flatpak recebe as reservas no próximo lançamento pelo
SteamZero, em configuração separada. Dois dispositivos indistinguíveis
para a reserva USB mantêm suas preferências no painel, com a atribuição
efetiva a cargo do emulador. A porta ativa no emulador, a troca de porta
com um jogo já aberto e a sobreposição física sobre o jogo dependem
de integração e prova próprias.

## Jornada de saves

Com o Launcher em foco durante uma sessão, use **Ctrl+Shift+J** ou abra
**Salvar estado** ou **Carregar estado** no painel da sessão. A visão
padrão mostra uma lista à esquerda e a captura do checkpoint selecionado
à direita, quando o adapter publica a imagem. Favoritos vêm primeiro e
os demais cartões aparecem do mais recente ao mais antigo. **F** alterna
o favorito, **F2** grava e **Marcações** permite escolher uma categoria
e escrever uma nota. As anotações são privadas e vinculadas à versão do
slot daquele jogo.

No RetroArch Flatpak gerenciado, **Gravar** usa o primeiro slot livre,
inclusive quando há espaços entre checkpoints existentes. **Retomar** preserva
o momento atual em outro slot antes de pedir que o emulador carregue o checkpoint
escolhido. A retomada permanece bloqueada se o slot selecionado mudou,
se a gravação de segurança falhou ou se não há slot livre. Nessa visão,
os slots existentes não são sobrescritos nem removidos automaticamente.
O adapter publica a miniatura nativa quando o arquivo é disponibilizado.
A solicitação de carregamento passa pelo adapter de sessão existente.

No Studio, crie uma Cena e use as fontes **Saves** do inspetor em
camadas de texto e imagem. Disponha captura, jogo, checkpoint, data,
tempo observado, marcação e nota nas posições desejadas. As ações da
camada incluem gravar, retomar, navegar entre checkpoints e alternar
favorito. **Prévia de saves** usa dados de exemplo e alterna entre
**Visão do tema** e **Visão padrão**. Salve a Cena e associe-a em
**Jornada → Etapas → Saves → Usar cena**. O ZIP leva a composição e
os vínculos. Arquivos de save, miniaturas reais, favoritos e notas
continuam no perfil de execução.

## Hierarquia livre, carregamento e arte do bezel

No mapa da Jornada, crie telas a partir da fonte escolhida em **Adicionar
menu** e use **Definir como entrada** para escolher o primeiro menu.
Plataformas, gêneros, jogos, favoritos, coleções inteligentes e **Conexões
deste menu** podem aparecer em qualquer nível. O mesmo destino pode ter
várias origens. **Voltar** recupera o menu, a seleção e os filtros da
origem. Uma tela de transição autorada também pode começar a Jornada
e oferecer **Continuar** para a próxima tela.

Em **Conexões**, **Abrir submenu** cria um atalho nomeado e independente
da seleção principal. Desmarque **Filtrar o destino pelo item selecionado**
quando o atalho for para uma lista independente, como Favoritos.
**Manter os filtros atuais no destino** controla se os filtros seguem
com o atalho. Use **Usar gênero selecionado**, **Usar coleção selecionada**
ou **Relacionar pelo gênero** para preencher os vínculos correspondentes.
O último usa o gênero principal como referência, inclui jogos com esse
gênero secundário e exclui o próprio jogo selecionado.

Crie uma Cena para **Fade de entrada** ou **Carregamento**. Use a timeline
de entrada e **Adicionar barra de carregamento**, posicione a barra e
ajuste a cor como em uma camada de texto. Camadas de texto podem mostrar
o nome do jogo e o estado observado. Associe a Cena salva em **Etapas**.
A barra é indeterminada quando o emulador não publica uma fração real.
O Launcher executa a cena enquanto aguarda a sessão, e a observação
do emulador encerra a tela. O tempo da animação não atrasa o lançamento.

Para criar a moldura de jogo no RetroArch Flatpak, componha a cena
em 16:9 usando até dezesseis imagens, deixe a região central transparente
e salve. **Verificar bezel para RetroArch** testa a composição. Em
**Etapas → Bezel**, use a cena e marque **Usar imagens da cena como bezel
do RetroArch**. A configuração da próxima sessão usa o PNG derivado da
revisão selecionada e os originais permanecem no Studio. Essa exportação
nativa aceita enquadramento, recorte, transformação e opacidade. Vídeo,
texto, máscaras, filtros e animação continuam disponíveis nas cenas do
Launcher. A composição física e o alinhamento com a janela do jogo
permanecem sujeitos à prova em hardware.

## Menu durante o jogo

Em **Temas → Jornadas → Etapas do emulador → Menu durante o jogo**,
escolha a apresentação horizontal, vertical, em lista ou em cartões. A
seleção e a ordem das ações são salvas na Jornada. Marque **Ocultar opções
indisponíveis** para exibir somente ações que a sessão oferece naquele
momento. A configuração do menu pode ser salva sem associar uma cena.

Para desenhar os próprios botões, associe uma cena à etapa e ligue as
camadas às ações em **Evento da camada → Sessão**. Ative **Usar botões da
cena** na etapa. O jogador pode abrir as opções padrão da sessão pela
própria sobreposição. Os botões da cena passam pelo mesmo verificador de
capacidades, identificação de sessão e confirmação de saída do Launcher.

F1 ou a tecla Menu alternam a sobreposição quando o Launcher tem foco.
Um atalho do compositor ou um perfil de controle que execute
`steamzero-launcher --session-menu` também pode solicitar a alternância
com o emulador em execução. A abertura do menu preserva a execução do
jogo. A ação **Pausar** suspende a sessão. **Voltar ao jogo**, Esc e o
atalho de menu retomam uma sessão pausada antes de fechar a sobreposição.
Se houver uma cena só para o menu, ela também é usada durante a pausa.
Uma aparência explicitamente configurada na etapa **Pausa** prevalece.
A ativação da janela com um jogo em primeiro plano depende do compositor.

**Controles** abre a gestão dos dispositivos. **Compartilhar tela** abre
a página Transmissão para selecionar o destino e autorizar a captura.
**Iniciar ou encerrar gravação** alterna a captura no RetroArch Flatpak
quando a variante que abriu o jogo publica suporte a FFmpeg. Os arquivos
ficam no diretório de dados do SteamZero em `recordings/<sessão>/`. O
Launcher informa o envio do comando. O estado da gravação é observado
pelo indicador do emulador.

## Revisar a experiência do Launcher no Studio

Em **Temas → Jornadas → Etapas**, use **Prévia da tela inicial** para
conferir o menu ou a transição definidos como entrada da Jornada. A
prévia de cena tem a opção **Ouvir áudio da prévia**.

No seletor **Etapa da experiência**, escolha o fade de entrada, o
carregamento, o menu durante o jogo, a pausa, os saves, o bezel ou o fade
de saída. **Usar cena** associa a cena salva à etapa. **Editar cena
vinculada** abre o projeto e a cena correspondentes no canvas, com a
proteção normal de rascunho ao trocar de projeto. Salve a cena para
atualizar a revisão usada na prévia e pelo Launcher.

**Prévia da etapa** usa dados de exemplo e a composição salva. O menu
usa os mesmos componentes e a ordem das ações do Launcher. No
carregamento, experimente uma barra indeterminada, em 50% ou concluída.
Use a camada **Barra de carregamento**, a timeline, os vínculos de
contexto e as camadas de áudio ou vídeo para compor a transição. O
Launcher usa uma barra indeterminada quando a sessão não publica uma
fração real. O fade de saída pode tocar após o encerramento de um jogo
rápido, dentro do limite do tempo de apresentação.

A prévia de bezel usa o PNG derivado da cena salva ou o recurso
selecionado. Compare a tela em 16:10 ou 16:9 com um quadro de jogo
de proporção 4:3, 3:2 ou 16:9. Essa composição ajuda a posicionar
a arte antes do teste do viewport real. O bezel nativo permanece
dependente do adapter e das capacidades do emulador. As camadas de
áudio e vídeo do menu e dos saves acompanham a exibição de suas cenas.
