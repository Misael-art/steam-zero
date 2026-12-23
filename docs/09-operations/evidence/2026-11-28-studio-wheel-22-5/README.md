# Wheel de master único pela Cena (seção 22.5)

Fonte e Qt offscreen, 2026-11-28, branch `codex/product-recovery-2026-10-16`.
Não é release instalada nem medição de GPU.

Autoria pela interface (`tests/qml/check_studio_scene_authoring_e2e.qml`,
`test_06`, ponte real, janela 1024×740): "Criar wheel com estes logos" cria a
camada com os masters da biblioteca, sem master novo; ◀ ▶ navegam a prévia sem
alterar o documento; lateral silhueta, cor do contorno por alpha; salvar,
reabrir e editar de novo. Os controles da seção terminam dentro da janela.

`tests/integration/test_scene_wheel_view.py` compila a wheel pelo serviço real
(cinco logos RGBA, um master cada) e exercita no `SceneWheelView` → `SceneRepeater`:
navegação nos dois sentidos com volta, três trocas rápidas interrompendo a
transição, movimento reduzido sem transições, arte ausente com foco preservado
e observação `missing`, e o marcador de foco sem efeito. O armazenamento do
projeto contém exatamente um arquivo por master.

| Captura | Backend | Saturação centro | Saturação lateral | Receitas |
| --- | --- | --- | --- | --- |
| [01-wheel-software.png](01-wheel-software.png) | 1, software | 0,78 | 0,74 | não desenhadas; foco por escala, opacidade e moldura |
| [02-wheel-rhi.png](02-wheel-rhi.png) | 3, RHI OpenGL offscreen | 0,78 | 0,11 | lateral grayscale e centro com contorno por alpha |

A lateral no RHI conserva um pouco do matiz do fundo azulado por ser desenhada
com a opacidade lateral; o teste exige no máximo 20 % da saturação do centro.

Paridade Studio × renderer do Launcher com a wheel na cena (mesma revisão
`168c7363…`): [software](03-paridade-cena-com-wheel-software.png) 105/24.453
amostras divergentes; [RHI](04-paridade-cena-com-wheel-rhi.png) 187/24.453
(antialiasing de texto e de borda). `tests/integration/test_launcher_authored_scene.py`
prova pelo `main` do Launcher a mesma wheel e o mesmo hash de revisão da prévia.

Pendente de hardware: desempenho e aparência em GPU real, controle físico e
Launcher instalado.
