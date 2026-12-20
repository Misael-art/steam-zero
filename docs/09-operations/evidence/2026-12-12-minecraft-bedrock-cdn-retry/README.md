# Retomada do Bedrock Launcher na CDN do Flathub

Prova executada em 12/12/2026 no Steam Deck com Flatpak 1.18.4 e KWin
6.8.2 virtual via XWayland. A instalação e os perfis eram privados. O
cache de teste continha o commit assinado do Bedrock Launcher 1.8.5,
build 119, `9aed27dcc365dbf250846ac3d97d4b930dab19c40c4cb1351f312b574d3ccaa1`,
com dois objetos ausentes. A sonda desativou deltas estáticos para pedir
os objetos faltantes à CDN, com TLS e verificação de assinatura ativos.

Depois de observar 709.490 bytes de tráfego TLS na fase de instalação,
a ponte HTTPS encerrou a conexão de teste. O Flatpak relatou falha ao
buscar um objeto de `dl.flathub.org`. A Jornada entrou em espera por rede.
Uma nova instância da Jornada recuperou o mesmo pedido e perfil. Ao
liberar a conexão, a tarefa voltou a transferir, completou os dois
objetos, verificou o commit e abriu o perfil uma vez. O arquivo de teste
do perfil permaneceu intacto.

[Janela inicial do Bedrock Launcher após a retomada](01-perfil-apos-retomada.png)

A prova usou um cache parcial, com corte restrito à conexão privada.
O tráfego TLS observado inclui metadados e protocolo. A partida com
conta licenciada segue pendente.
