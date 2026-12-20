# Recuperação da primeira instalação Bedrock

Prova no Steam Deck em 12/12/2026, com Flatpak 1.18.4 e KWin 6.8.2
virtual via XWayland. A instalação Flatpak e os dados dos perfis eram
privados. A rede ficou isolada e o OSTree verificou a assinatura do
pacote Flathub disponível no cache. O cliente ativo foi o Bedrock
Launcher 1.8.5, build 119, commit
`9aed27dcc365dbf250846ac3d97d4b930dab19c40c4cb1351f312b574d3ccaa1`.

O serviço recebeu o pedido e criou a tarefa de instalação. A sonda
descartou a primeira resposta ao Launcher depois que ela chegou pelo
canal local. Uma nova instância da Jornada leu o pedido persistido e
acompanhou a mesma tarefa durante a verificação do cliente. O registro do
Flatpak mostrou uma única chamada de instalação. O perfil abriu uma vez
mesmo após repetir a consulta, e seu arquivo de teste manteve o conteúdo.

A abertura chegou à [janela inicial do cliente](01-perfil-reaberto.png).
A prova cobre a perda da resposta entre o serviço e o Launcher. A queda
de rede durante a transferência e o acesso com conta licenciada seguem
pendentes nesse cenário.
