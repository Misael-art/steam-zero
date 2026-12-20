# Retomada da transferência do Prism Launcher

Prova executada em 12/12/2026 no Steam Deck, com Flatpak 1.18.4 e KWin
6.8.2 virtual via XWayland. A instalação e os perfis eram privados. O
repositório HTTP restrito a loopback serviu os objetos do Prism Launcher
12.0.0, commit Flathub assinado
`52f498f5687bd7389e6b935baf58c919f4f7bb7b3255910d1ee2125c5fbacc92`.
O OSTree verificou a assinatura do commit instalado.

O servidor enviou 32.768 de 303.159 bytes de um objeto e encerrou a
conexão. Depois devolveu HTTP 503 até a Jornada registrar espera por rede.
A Jornada reaberta recuperou o mesmo pedido e perfil. Ao restabelecer o
repositório, a tarefa concluiu a instalação, abriu uma janela do Prism e
preservou o arquivo de teste naquele perfil.

| Medição | Resultado |
| --- | --- |
| Objetos completos antes da nova tentativa | 10 |
| Objetos completos na nova tentativa | 239 |
| Objetos já completos solicitados e concluídos novamente | 0 |
| Nova leitura do objeto interrompido | Sem cabeçalho `Range` |

[Assistente inicial do Prism no perfil retomado](01-perfil-apos-retomada.png)

A observação cobre uma interrupção em rede local isolada. O Flatpak
reutilizou os objetos completos e voltou ao início do objeto cortado.
A repetição na CDN foi registrada em outra sonda. A partida com conta
licenciada segue pendente.
[Prova na CDN do Flathub](../2026-12-12-minecraft-prism-cdn-retry/README.md)
