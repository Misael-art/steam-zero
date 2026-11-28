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
