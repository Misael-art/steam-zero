# Recorte e máscara na Cena

Fonte e Qt offscreen, 2026-11-28. Não é release instalada nem medição de GPU.

A receita de foto aceita `crop` (frações do master por lado, até 45 %, omitido
quando neutro) e `mask` (`rounded` com raio relativo ao menor lado, `ellipse`),
ambos em documento v2. O master não é alterado. A compilação publica o recorte
com as dimensões do master; editor e Launcher aplicam o recorte por
`Image.sourceClipRect` e a máscara pelo mesmo `SceneMaskEffect` (MultiEffect
carregado por um `Loader` irmão do conteúdo).

`test_07` do E2E pela ponte real recorta 20 % à esquerda e aplica a máscara
arredondada pelo inspetor; o `Image` passa a desenhar exatamente 80 % da largura
do master.

| Captura | Backend | Paridade Studio × renderer | Canto mascarado |
| --- | --- | --- | --- |
| [01](01-paridade-recorte-mascara-software.png) | 1, software | 105/24.453 | foto (máscara não desenhada, `partial`) |
| [02](02-paridade-recorte-mascara-rhi.png) | 3, RHI OpenGL offscreen | 191/24.453 | fundo do palco (máscara desenhada) |

A primeira versão usava `layer.effect` lendo a forma do item pai e não
mascarava em nenhum dos dois consumidores; a paridade passava porque os dois
falhavam igual. O teste agora verifica o pixel do canto por backend.
