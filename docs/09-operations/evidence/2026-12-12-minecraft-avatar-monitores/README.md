# Emblemas por painel em monitor de escala fracionária

Prova executada em 12/12/2026 no Steam Deck com KWin 6.8.2, Wayland,
uma sessão virtual privada e rede isolada. A configuração tinha uma saída
à esquerda em 125% e outra à direita em 100%. O renderizador do SteamZero
foi executado a partir do checkout. As janelas, as imagens e as identidades
eram dados de teste. A validação em monitores físicos e com contas do jogo
fica pendente.

O Spectacle capturou o quadro composto de 3600 × 1500 pixels. As
coordenadas abaixo são os primeiros pixels da cor sólida de cada emblema.

| Etapa | Primeiro emblema | Segundo emblema | Captura |
| --- | --- | --- | --- |
| Dois painéis na saída esquerda | `(98, 98)` | `(679, 98)` | [01 · Dois painéis](01-dois-paineis.png) |
| Segundo painel movido e redimensionado | `(98, 98)` | `(719, 308)` | [02 · Painel redimensionado](02-painel-redimensionado.png) |
| Janela externa cobre a posição do segundo | Visível | Oculto | [03 · Emblema encoberto](03-segundo-emblema-encoberto.png) |
| Janela externa minimizada | Visível | Visível na posição anterior | [04 · Emblema restaurado](04-segundo-emblema-restaurado.png) |
| Opção revogada no primeiro painel | Oculto | Visível | [05 · Emblema desativado](05-primeiro-emblema-desativado.png) |
