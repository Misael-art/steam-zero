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
