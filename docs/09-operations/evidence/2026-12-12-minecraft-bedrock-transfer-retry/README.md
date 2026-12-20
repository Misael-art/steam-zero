# Retomada de uma transferência Flatpak interrompida

Prova executada em 12/12/2026 no Steam Deck, com Flatpak 1.18.4 e KWin
6.8.2 virtual via XWayland. O Flatpak, a Jornada e o repositório HTTP
rodaram em ambiente privado com rede restrita a loopback. O repositório
serviu os objetos do commit Flathub assinado do Bedrock Launcher 1.8.5,
build 119, `9aed27dcc365dbf250846ac3d97d4b930dab19c40c4cb1351f312b574d3ccaa1`.
O OSTree verificou a assinatura do commit instalado com a chave do Flathub.

O teste encerrou uma conexão depois que o servidor enviou 32.768 de
1.259.542 bytes de um objeto do pacote. O repositório retornou erro HTTP
503 até a Jornada mostrar o estado de espera por rede. Uma nova instância
da Jornada recuperou o mesmo perfil e o mesmo pedido nesse estado.
Quando o servidor voltou a responder, a tarefa executou uma segunda
tentativa de transferência, verificou o commit e abriu a janela inicial do
perfil uma vez. O arquivo de teste do perfil manteve o conteúdo original.

[Janela inicial do perfil após a retomada](01-perfil-apos-retomada.png)

A prova cobre a retomada da tarefa com transferência Flatpak real de
um repositório de teste, incluindo uma interrupção no meio de um objeto.
A resposta a uma interrupção na CDN também foi observada em um teste
com cache parcial. A contagem byte a byte e a entrada com conta
licenciada seguem pendentes.
[Prova na CDN do Flathub](../2026-12-12-minecraft-bedrock-cdn-retry/README.md)
