# Game Boy e Color em dupla com o TGB Dual — pesquisa de 23/12/2026

## Obter o núcleo

- O adaptador governado dos núcleos libretro usa o pacote estável
  `RetroArch_cores.7z` 1.22.2 com hash travado: 274.237.400 bytes.
- O Fôlego respondeu `exempt: false` para downloads acima de 70 MB; por
  isso o pacote não foi baixado.
- O núcleo avulso estável não existe no buildbot (404). O nightly
  `tgbdual_libretro.so.zip` tem 47.569 bytes e data de 22/12/2026, mas o
  endereço `latest` muda sem versão fixa.
- O Flatpak do RetroArch já traz `tgbdual_libretro.info`.

## O que o código do TGB Dual mostra

- `tgbdual_gblink_enable` liga o cabo link e só vale ao recarregar o jogo.
  Não há troca de um para dois Game Boys durante a partida.
- Com um único jogo e o cabo ligado, os dois Game Boys rodam numa janela, um
  ao lado do outro (`tgbdual_screen_placement`), com dois controles. Só o save
  do Jogador 1 é gravado; o Jogador 2 começa sempre com o cartucho vazio.
- Pelo subsistema `--subsystem gb_link_2p jogo1 jogo2`, os dois saves são
  gravados (`jogo1.srm` e `jogo2.srm`). A correção que fez isso funcionar foi
  publicada em 22/08/2026 ("Persist saves for two-player link content"). Um
  núcleo anterior a essa data perde os dois saves nesse modo.
- Para o Jogador 2 ter save próprio com o mesmo jogo, o segundo arquivo
  precisa de outro nome, por exemplo uma cópia gerenciada como
  `Jogo (Jogador 2).gb`.

## Consequência para a experiência

Entrar em dupla durante a partida exige reabrir o jogo com o cabo ligado.
O progresso salvo dentro do jogo (SRAM) é mantido e tem cópia de segurança
antes do lançamento. Já o ponto exato da partida não passa entre núcleos,
porque estados salvos não são portáveis entre emuladores.

## Implementação e prova de 23/12/2026

Decisões do usuário: núcleo nightly de 47 KB; entrada do Jogador 2 com
aviso e reabertura em dupla.

### Núcleo instalado pelo fluxo governado

- Adaptador `libretro-tgbdual` com fonte `archive` travada:
  `tgbdual_libretro.so.zip`, sha256
  `161cb557bf5292cf4c9cc37d9ab3cbc00dfbaf60d6e027aebe73eb8cfdad48a8`,
  47.569 bytes. Núcleo `tgbdual_libretro.so`, sha256
  `70f09ec43da44ab690bd91efac04b6b51704e0c7d3ba48e5efb3564b96221815`,
  125.152 bytes, versão interna `v0.8.3 0392c9c`: o commit de 23/08/2026,
  posterior à correção dos saves do modo link.
- O executor dos núcleos aceita o zip de um núcleo só quando ele contém
  exatamente o membro declarado, dentro do limite de tamanho.
- `component plan` → `component apply` com confirmação. O primeiro job ficou
  órfão porque o processo da CLI saiu antes do worker; ao ser recuperado ficou
  `cancelled`, e `retry` concluiu (`completed`, operação
  `01MAH8JMWECS76QND4YHYT4DCC`). O sha256 do arquivo instalado confere com o
  pin, e o metadado gerenciado fica em `.steamzero-managed/libretro-tgbdual.json`.

### Fluxo para o jogador

1. Um jogo de Game Boy ou Color (`.gb`, `.gbc`, `.sgb`, `.dmg`, `.cgb`) roda
   sozinho pelo RetroArch Flatpak. Game Boy Advance fica de fora.
2. Um segundo controle aperta Start. O aviso diz: salve no jogo e pressione
   Start. O convite dura 45 s, tempo para salvar.
3. No novo Start, a sessão solo fecha pela saída normal, que deixa o RetroArch
   gravar o save. Em seguida o jogo reabre com dois Game Boys ligados lado a
   lado, cada jogador com seu controle.
4. O Jogador 1 leva o save do jogo solo, com cópia de segurança antes. O
   Jogador 2 joga numa cópia gerenciada `Jogo (Jogador 2).gbc`, com save
   próprio. Ao fechar a dupla, o save do Jogador 1 volta ao jogo solo,
   novamente com cópia de segurança do que é substituído. Se o jogo solo
   ganhou um save novo enquanto isso, ele não é sobrescrito.
5. Sem saber qual é o controle do Jogador 1, a dupla não é oferecida: o Start
   do próprio Jogador 1 (pausa, na maioria dos jogos) reabriria o jogo.

O RetroArch da dupla usa só a pasta da dupla para saves, estados, opções do
núcleo e configuração. Ele não grava configuração ao sair e não registra a
cópia do Jogador 2 no histórico.

### Prova real com jogo legítimo

- Jogo: µCity 1.3 (`ucity.gbc`), homebrew GPLv3+ de AntonioND, release
  oficial do GitHub, 131.072 bytes, sha256
  `9422ee2ca7b7ea1d46b58b2a429fff3f354dfd3e732dee1e7ae6220f148ce6e0`, cartucho
  MBC5 com bateria e relógio. O arquivo ficou só no scratchpad da sessão.
- Comando (`gb-link.sh`, na raiz do repositório):
  `docs/09-operations/evidence/2026-12-23-gb-link/gb-link.sh ucity.gbc`.
  Ele roda `tests/integration/test_gb_link_live.py` com a janela do usuário
  (KDE Wayland) e temporários em `build/agent-runs`, porque o Flatpak não vê
  o `/tmp` do host.
- Resultado: `1 passed in 8.73s`. O RetroArch 1.22.2 abriu o subsistema
  `gb_link_2p` com geometria 320×144 (duas telas de 160×144 lado a lado) e,
  ao fechar, gravou `ucity.srm` e `ucity (Jogador 2).srm` (131.072 bytes
  cada) mais os dois `.rtc`. O save semeado para o Jogador 1 voltou idêntico
  ao fechar. O do Jogador 2 é outro. Nenhum processo do RetroArch ficou
  aberto.
- As pastas reais `saves` e `states` do RetroArch ficaram como estavam. As
  primeiras tentativas criaram pastas vazias `saves/TGB Dual` e
  `states/TGB Dual`, que foram removidas. O motivo foi corrigido: a pasta de
  estados da dupla é criada antes da abertura.

### Correção encontrada no caminho

O sandbox do Flatpak roda em sessão própria, e o sinal ao grupo do processo
supervisionado não chega ao emulador. O fechamento agora pede a saída aos
processos do próprio emulador entre os descendentes e espera até 10 s antes
de encerrar o processo supervisionado. O PSP em grupo passou a usar o mesmo
caminho (`sandboxed_process.stop_sandboxed`). Se o RetroArch não sair a
tempo, os saves da dupla ficam onde estão e o jogo solo não é alterado.

### O que não foi validado

- O aviso e a reabertura não foram exercitados com dois controles físicos
  nem dentro do Launcher instalado. A prova automatizada cobre o fluxo com
  dublês: convite, fechamento da sessão solo e abertura da dupla.
- Uma partida trocando dados pelo cabo depende de jogo com modo link. A prova
  confirmou os dois Game Boys e os dois saves, não uma troca dentro do jogo.
- A ordem dos controles no RetroArch segue a ordem do sistema. A reserva por
  dispositivo não foi validada e ficou fora.
