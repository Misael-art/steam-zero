# Retomada do Prism Launcher na CDN do Flathub

Prova executada em 12/12/2026 no Steam Deck com Flatpak 1.18.4, KWin
6.8.2 virtual via XWayland e Wi-Fi da bancada. O Flatpak e os perfis
usaram diretórios privados. A única saída externa da bancada foi uma
ponte HTTPS limitada ao Flathub. O pacote veio da CDN, com verificação
TLS e assinatura do Flathub ativas.

Depois de observar 716.263 bytes de tráfego TLS na fase de instalação,
a ponte encerrou a conexão de teste. O Flatpak registrou falha ao buscar
um objeto de `dl.flathub.org` e a Jornada mostrou espera por rede. Uma
nova instância da Jornada recuperou o mesmo pedido e o mesmo perfil.
Ao liberar a conexão, o serviço repetiu a transferência na mesma tarefa
e verificou o commit do Prism Launcher 12.0.0
`52f498f5687bd7389e6b935baf58c919f4f7bb7b3255910d1ee2125c5fbacc92`.
O assistente inicial abriu uma vez e o arquivo de teste do perfil foi
preservado.

[Assistente inicial do Prism após a retomada](01-perfil-apos-retomada.png)

O corte afetou a conexão privada com a CDN. A contagem de TLS inclui
metadados e protocolo e não mede a posição dentro de um objeto do pacote.
O teste chegou ao assistente inicial e a partida licenciada segue pendente.
