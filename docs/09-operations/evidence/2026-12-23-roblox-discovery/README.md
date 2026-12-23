# Prospecção de experiências Roblox — 23/12/2026

## Lacuna

O Launcher só aceitava experiências Roblox coladas como link. Sem links, o
diálogo abria vazio e não havia o que navegar.

## Entrega

`src/steamzero/adapters/roblox_discovery.py` lê as listas públicas do serviço
de exploração do Roblox, sem conta: **Mais jogados agora**
(`top-playing-now`), **Mais bem avaliados** (`top-rated`), **Populares**
(`most-popular`) e **Para jogar com amigos** (`fun-with-friends`). Os ícones vêm
do serviço público de miniaturas. Itens patrocinados e registros inválidos ficam
fora, e cada lista tem até 24 experiências. A aprovação é a proporção de votos
positivos; sem votos, ela não é exibida.

Somente `apis.roblox.com` e `thumbnails.roblox.com` são consultados, por HTTPS,
com prazo de 10 s e resposta de até 4 MiB. Ícones fora de `tr.rbxcdn.com` são
descartados. A última resposta válida fica em `roblox/discovery.json`, no estado
privado. O Launcher abre com essa cópia; depois de 30 min, ela é atualizada em
segundo plano. Sem rede, a cópia é mostrada como salva, e uma nova tentativa só
ocorre após 2 min. Sem cópia e sem rede, o diálogo informa a ausência de conexão.

No diálogo do Launcher, as listas aparecem primeiro. ↑↓ troca de lista, ←→
escolhe a experiência, Enter abre no Sober quando ele está instalado (ou na
página pública) e F (botão superior do controle) favorita. **Seus favoritos**
continua abaixo e ganha o nome público quando a experiência aparece numa lista.
Uma experiência listada pode ser aberta sem ser favoritada.

## Verificação

- Prova real, somente leitura, com cache descartável: quatro listas com 24
  experiências cada, todas com ícone, em 2,3 s.
- Unitários: paginação até achar as quatro listas, filtros, aprovação,
  ícones de host não permitido, cache, modo offline, intervalo de nova
  tentativa e favoritar ou abrir um item listado.
- QML: abertura com foco na primeira lista, navegação ←→↑↓, favoritar pelo
  item selecionado e Enter enviando a abertura no cliente.
- Passaram 37 testes de descoberta e favoritos e as duas harnesses QML do Roblox.

## Pendências

- Captura visual das listas no Launcher.
- Abertura real no Sober, que ainda depende do aceite dos termos e do login
  pelo responsável.
