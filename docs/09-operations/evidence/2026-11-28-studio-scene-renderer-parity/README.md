# Cena do Studio → Jornada → prévia → Launcher: paridade do renderer comum

Fonte, Qt offscreen, 2026-11-28, branch `codex/product-recovery-2026-10-16`.
Não é captura da release instalada nem medição de GPU.

O teste `tests/integration/test_studio_scene_authoring_e2e.py::test_saved_revision_renders_the_same_in_studio_and_shared_renderer`
cria pelo `SceneStudioService` uma cena com foto larga em `cover` e ponto focal
0,9, foto alta em `contain` com receita mono e texto centralizado (cor
`#f2b84b`, 72 px de referência), salva e publica a revisão por
`resolve_journey_authored_scene`. O `check_studio_scene_renderer_parity.qml`
desenha o palco do editor e o `SceneEsdeView` do Launcher no mesmo tamanho e
compara uma amostra a cada 4 px.

| Captura | Backend (`GraphicsInfo.api`) | Amostras divergentes | Revisão salva |
| --- | --- | --- | --- |
| [01-paridade-software.png](01-paridade-software.png) | 1, software | 105 de 24.453 (0,43 %) | `d3bc095a…` |
| [02-paridade-rhi.png](02-paridade-rhi.png) | 3, RHI OpenGL offscreen (driver não identificado) | 166 de 24.453 (0,68 %) | `d3bc095a…` |

À esquerda o palco do Studio, à direita o renderer do Launcher. A diferença
restante é antialiasing do texto. No software a receita mono não é desenhada
pelos dois consumidores (MultiEffect indisponível): o editor mostra aviso e o
renderer observa o elemento como `partial`. No RHI os dois aplicam a receita.
[03-editor-completo-rhi.png](03-editor-completo-rhi.png) mostra o editor inteiro.

`tests/integration/test_launcher_authored_scene.py` percorre o `main` real do
Launcher com perfil isolado: a etapa `authored-scene` recebe o mesmo
`compiledScene` e o mesmo hash de revisão que a prévia; cena ausente fica
`failed`, com diagnóstico e sem desenho.

A prova encontrou e corrigiu dois defeitos do renderer comum: a lista de efeitos
do IR chegava como sequência do Qt (`Array.isArray` falso, receita descartada
em silêncio) e o placeholder "Arte indisponível" cobria a foto quando o efeito a
desenhava.

## Efeitos e timeline da camada

O E2E em Qt 6.12.0 offscreen percorre a ponte real em janela de 1024×740. O
clique precisa focar os campos do inspetor. O teste adiciona um efeito, ajusta
seu valor, cria dois quadros-chave, inspeciona a opacidade interpolada em 125 ms
e o resultado com movimento reduzido. O renderer reproduz a entrada de 0 a 100%
também em modo normal. O projeto preserva o efeito e os quadros ao salvar e reabrir.

- [04-efeitos-da-camada.png](04-efeitos-da-camada.png) mostra contraste em 50%.
- [05-timeline-125ms.png](05-timeline-125ms.png) mostra a prévia do rascunho em
  125 ms, entre quadros em 0 e 250 ms.

A rodada focada de regressão registrou 68 testes aprovados. A rodada final do
arquivo E2E com paridade em RHI OpenGL offscreen registrou 4 testes aprovados.
A prova de paridade incluiu contraste e monocromia na mesma foto. Foram 166
diferenças em 24.453 amostras na revisão `076f5a386d99…`, dentro da tolerância
do teste. O driver e a apresentação em hardware ficam para o aceite físico.

### Checkpoint local do lote 3

- Código da Cena em `7c964531`, integração isolada no renderer em `12019ce6`.
- Suíte integral no host via Fôlego, um executor e orçamento de 1.800 MiB de
  RAM e 4.096 MiB de disco. O pytest registrou **7.394 aprovados, 2 falhas e
  48 skips em 44m41s**. O runner registrou estado real idêntico antes e depois.
  O comando externo terminou com código 143 após o resumo do pytest.
- As duas falhas são `test_capturas_de_evidencia_dos_dois_viewports` dos
  diálogos ES-DE e RetroFE já registrados na integral anterior. As diferenças
  foram idênticas, com 4.777 e 6.479 pixels, delta de canal máximo 150 e as
  mesmas bounding boxes. O lote preserva os goldens e os respectivos testes.
- Ruff, formatação, mypy, lint dos dois QML novos, independência, fronteiras e
  catálogo passaram. A publicação continua pendente do gate visual canônico.

O host usa Qt 6.12.0. A imagem canônica Qt 6.11.2 ainda precisa estar disponível
para testar o SHA local. A origem e o digest constam em `.github/workflows/ci.yml`.
A referência verificada foi
`ghcr.io/misael-art/steamzero-qml-visual@sha256:8b832ec124ae72aa59a4de3b5c00ccf3f03b41a7e688f45c10daf767290041cd`
com 816.702.948 bytes de camadas comprimidas. O destino é o cache Docker do
host. O limite de download manual do projeto se aplica. Quando a imagem
estiver local, confira o digest e rode `python tools/run_tests_isolated.py -m
visual --tb=short -q` dentro dela, conforme o fluxo do CI. Esse teste em fonte
é anterior à instalação e ao boot.
