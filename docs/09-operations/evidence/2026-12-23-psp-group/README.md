# PSP em grupo com tela dividida — 23/12/2026

## Entrega

A página de um jogo de PSP oferece **Jogar em grupo (até 4)** quando o jogo
abre no PPSSPP Flatpak. A ação abre a janela do Jogador 1 com o controle que
apertou Jogar (ou o Jogador 1 do painel de controles). Durante o grupo, outro
controle que se conecta ou aperta Start vê o aviso; o Start seguinte abre a
janela desse jogador. O KWin divide a tela em metades, coluna e quartos, ou
quartos. Fechar a janela do Jogador 1 encerra o grupo, porque ela hospeda o
servidor ad hoc.

O código do PPSSPP 1.20.4 lido para esta entrega:

- `Core/Instance.cpp`: o número de cada instância vem de `/dev/shm/PPSSPP_ID`;
  qualquer instância que fecha remove esse arquivo.
- `Core/HLE/sceNet.cpp` e `proAdhoc.cpp`: a instância N usa `127.0.0.N`; com o
  servidor em loopback, cada uma se liga ao próprio endereço.
- `Core/Config.cpp`: instâncias secundárias não gravam configuração e ficam
  sem som; `--appendconfig` grava os valores anexados no ini da primeira
  instância, por isso não foi usado.
- `UI/NativeApp.cpp`: o cartão de memória é `$XDG_CONFIG_HOME/ppsspp`.

## Como cada janela é aberta

- Cada jogador tem uma pasta própria em `split/psp/seatN`, no estado privado
  do SteamZero, usada como `XDG_CONFIG_HOME`. O `ppsspp.ini` dela parte do ini
  do PPSSPP do usuário, quando existe, e acrescenta rede sem fio ligada,
  servidor em `127.0.0.1`, servidor embutido apenas no Jogador 1, nome
  `JogadorN` e janela sem tela cheia. O ini do usuário não é alterado.
- Os saves e estados do Jogador 1 ficam no cartão normal do SteamZero, por
  links; os demais jogadores mantêm saves próprios na sua pasta.
- O contador é gravado antes de cada janela, para o Jogador N receber o número
  N mesmo depois que outra janela fechou.
- O Flatpak roda com `--nodevice=all`, `--device=shm` e acesso de escrita só à
  pasta do jogador. O envoltório `bwrap` + `flock` do Minecraft expõe apenas o
  controle daquele jogador, e a reserva impede usar o mesmo controle em duas
  janelas.
- Ao fechar, o PPSSPP de cada janela recebe SIGTERM antes do envoltório. A
  primeira prova mostrou que o sandbox do Flatpak abre uma sessão própria e
  sobrevive ao sinal de grupo; os processos dessa prova foram encerrados.
- O servidor ad hoc embutido escuta em todas as interfaces enquanto o grupo
  está aberto.

## Verificação

`ppsspp.sh` executa a prova real opcional com o ambiente gráfico do host e o
estado do SteamZero isolado. O PPSSPP abre no menu, sem jogo.

- 2 jogadores: duas janelas, cada uma com um controle virtual próprio; a
  segunda se identificou como instância 2; o KWin as colocou em metades
  exatas (474×553 em 0,0 e 474,0, na área útil lógica de 948×553).
- 4 jogadores: quatro janelas em quartos exatos.
- Em ambas: o aviso e a entrada pelo Start funcionaram, nenhum processo sobrou
  e o contador foi removido ao fechar.
- Dois controles idênticos sem `uniq` nem `phys` têm a mesma identidade; a
  prova dá um `phys` a cada controle virtual.
- Passaram 13 testes de grupo e tela dividida e 342 casos do Launcher, CLI e
  Minecraft.

A primeira execução do Flatpak do PPSSPP criou `~/.var/app/org.ppsspp.PPSSPP`
com pastas vazias; o PPSSPP faz isso em qualquer primeira abertura.

## Pendências

- Partida ad hoc com um jogo de PSP legítimo, que não existe neste host.
- Prova com controles físicos e com o Launcher instalado.
- A sessão em grupo não passa pelo dono do ciclo de vida das sessões: não
  registra tempo de jogo nem saves no diário.
