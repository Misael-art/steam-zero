# Navegação por qualquer controle no Launcher — 22/12/2026

## Lacuna

O Launcher só respondia ao teclado. O controle funcionava quando o Steam
Input emulava teclas (G47). Neste host, com o Steam fechado, o próprio controle
do Steam Deck (`28de:1205`, hid-steam) não navegava o Launcher. Um controle
externo também exigia o Steam ou uma configuração manual.

## Entrega

`src/steamzero/adapters/gamepad_navigation.py` usa o mesmo método do EmuAtlas
(`~/emulation`): identidade por sysfs, layout lógico posicional do SDL e
ilustrações do acervo canônico. Não há dependência nova.

- Gamepads são reconhecidos pela capacidade `BTN_SOUTH` no sysfs, sem abrir o
  dispositivo. Sensores de movimento, touchpads, o relay do Minecraft e o
  próprio teclado virtual ficam fora. A identidade é a mesma do painel de
  controles, que associa o jogador e a ilustração.
- Inferior confirma (Enter), direito volta (Esc), superior busca (F), Start
  abre o menu da sessão (Menu) e Select abre os controles (F2). Direcional, hat
  e analógico esquerdo movem. A zona morta do analógico é de 60% e segurar
  repete após 350 ms, a cada 90 ms.
- As teclas saem por um teclado uinput privado. Os gamepads são abertos sem
  `EVIOCGRAB`, só enquanto a janela do Launcher envia o pulso de foco a cada
  700 ms, sem lançamento pendente. Sem pulso por 1,5 s, ou com outra janela em
  primeiro plano, as teclas são soltas e os dispositivos fechados. No Deck,
  a emulação de mouse do kernel volta assim que o Launcher sai da frente.
- Com o Steam aberto ou um Steam Virtual Gamepad (`28de:11ff`), o serviço fica
  inativo porque o Steam Input já navega. `STEAMZERO_GAMEPAD_NAVIGATION=0`
  desliga o serviço.

O catálogo `controller-artwork.json` do EmuAtlas passou a ser lido também pelos
`patterns`, depois dos IDs USB e antes da coincidência de nomes. Isso evita que
o 8BitDo Ultimate 2C apareça como Ultimate 2. Cada controle publica a família
de botões. Com o controle em uso, o Launcher mostra a ilustração do acervo e a
legenda: A/B/Y, ✕/○/△ ou B/A/X, conforme a posição em controles Nintendo.
As imagens continuam na instalação do EmuAtlas; nenhuma foi copiada para o
repositório.

## Verificação

Prova no kernel real (`SZ_UINPUT_PROBE=1`): um controle virtual criado por
uinput gerou `↓ → Enter Esc` a partir de hat, analógico, botão inferior e botão
direito. O teclado de navegação foi capturado pelo teste antes de qualquer
tecla, sem entregar entrada ao desktop. Só o controle de prova foi descoberto;
o controle do Deck não foi aberto. Ao sair da frente, os dispositivos foram
liberados e o teclado removido.

No host, o catálogo identificou o controle como `Steam Deck`, célula `[1, 1]`
do atlas e botões estilo Xbox. A descoberta evdev encontrou `event7` com a
mesma identidade do painel. O Steam Input não estava ativo.

Testes: 13 de navegação e painel, 13 de perda de dono no QML e 220 casos
das demais suítes de integração do Launcher. A primeira execução encontrou dois
`onActiveChanged` na mesma janela, que o qmllint não acusou; foram unidos.
O teste de perda de dono falhava também sem esta mudança. Ele esperava que a
ação vazia recarregasse o modelo, mas a candidata de 20/12 passou a abrir a
Central. O teste agora segue esse contrato.

## Pendências

- Aceitação com controles físicos externos e com o controle do Deck com o Steam
  fechado, na janela real.
- Captura visual da legenda e da ilustração no Launcher.
- Comportamento com o Steam no modo Jogo, em que o serviço fica inativo.

## CI de 64e7591c

O gate visual QML falhou em seis casos. Cinco eram os de perda de dono, já
alinhados em `b7ea8e30`. O sexto, `test_controller_board_opens_on_frontend_and_from_session`,
clicava na linha do controle enquanto a leitura periódica de `/controllers`
estava pendente. Com a leitura pendente, a linha fica desabilitada. O teste agora
aguarda a linha habilitada e a ausência de leitura pendente antes do clique;
a seleção esperada não mudou. O job de wheel segue bloqueado pela
GHSA-rr9w-vmjp-9cg9 do Pillow 13.0.0, ainda sem versão corrigida.
