# Studio e restauração de estado no RetroArch

Verificação de desenvolvimento em 20/12/2026 sobre `8fda3886`. O código da Central foi exercitado fora da sessão gráfica, com dados de teste. A prova do RetroArch usa o executável real do Flatpak com um núcleo de instrumentação próprio. Nenhuma prova altera o aceite da release instalada.

## Studio

1. Abrir uma cena de duas imagens e selecionar a segunda camada. Antes da mudança, em 1024 × 560, os dois botões de espelhamento ficavam truncados da mesma forma. Em 1440 × 900 a barra de projeto terminava antes do limite do inspetor. A ação de reprodução exigia procurar os controles de mídia.

![Studio compacto antes da mudança](01-antes-1024.png)

[Comparar a largura de 1440 pixels](01-antes-1440.png).

2. Ativar o ícone de miniprévia ao lado de Play. Ela ocupa a extremidade direita da faixa de cenas e acompanha a proporção escolhida. A ferramenta de espelhamento mostra os dois eixos e as ações de camada ocupam a mesma linha. Os botões mantêm foco, nome e dica. A barra usa alvos de pelo menos 40 pixels.

![Studio compacto com miniprévia](02-studio-1024.png)

[Studio a 1440 × 900](02-studio-1440.png).

3. Usar Play, F5 ou clicar na miniprévia. O diálogo usa o espaço liberado pelos controles de mídia quando a cena é estática. Esc retorna à edição. A miniprévia usa o mesmo renderizador, silenciado, e descarta respostas de revisões anteriores.

![Prévia ampliada](03-play.png)

A comparação foi feita no Qt 6.11.2 offscreen com a [imagem canônica](../2026-12-20-qml/README.md), um job e 710 MiB de RAM previstos, com limite do contêiner de 580 MiB. A captura inicial usou o editor e os ícones de `8fda3886` com a instrumentação de captura nos dois tamanhos. A cena contém duas imagens de teste. Leitor de tela, controle físico, desempenho de GPU e saída de áudio no aparelho seguem sem comprovação nesta etapa.

## RetroArch 1.22.2

O script [retroarch.sh](retroarch.sh) usa o Flatpak já disponível, com o runtime KDE 6.11 montado somente para leitura. Da raiz do projeto, após o preflight do Fôlego, executar pelo launcher participante com 260 MiB de RAM, 128 MiB de disco e destino build/agent-runs. O comando é `env -u XDG_DATA_HOME -u XDG_CONFIG_HOME -u XDG_RUNTIME_DIR bash docs/09-operations/evidence/2026-12-20-studio-preview/retroarch.sh` no perfil gerenciado. São necessários Bubblewrap, namespaces de usuário e um compilador C. O frontend recebe apenas os arquivos temporários do teste. A rede privada contém somente loopback.

O teste recusa o slot ausente, grava os slots 0 e 1 por meio do adaptador de sessão, mantém o cursor no segundo e pede a carga do primeiro. O núcleo registra o contador antes e depois de retro_unserialize e a primeira execução após a restauração. A prova exige retorno ao valor do slot 0, avanço de um quadro e preservação dos bytes gravados.

| Execução | Slot 0 | Antes da carga | Restaurado | Próximo quadro |
|---|---:|---:|---:|---:|
| 1 | 11 | 33 | 11 | 12 |
| 2 | 12 | 34 | 12 | 13 |
| 3 | 12 | 34 | 12 | 13 |

Na primeira preparação faltou a plataforma Qt offscreen. Depois, uma tentativa de gravação no início da execução não produziu arquivo no prazo do adaptador. Uma repetição com diagnóstico passou. Para estabilizar a preparação, o teste passou a aguardar dez quadros antes da primeira gravação. A causa exata dessa falha inicial permanece indeterminada. O adaptador manteve seus prazos e verificações.

A prova cobre save-state e restauração pelo canal UDP na versão 1.22.2 (69a4f0ea1e). A confirmação vem do núcleo instrumentado. Não se presume confirmação universal do frontend, restauração de SRAM, miniatura, jogo comercial, outros núcleos ou caminho físico do OSD.
