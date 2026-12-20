# Verificação local do ambiente visual em 20/12/2026

Fonte em recuperação sobre `0e914255`, com alterações locais. O PR 269 tem outra ponta. As provas abaixo são de desenvolvimento offscreen. Não demonstram instalação, desempenho da GPU ou funcionamento de um periférico real.

## Ambiente reproduzível

A imagem usada pelo CI é `ghcr.io/misael-art/steamzero-qml-visual@sha256:8b832ec124ae72aa59a4de3b5c00ccf3f03b41a7e688f45c10daf767290041cd`. O inventário, `pacman -Q python` e o interpretador indicaram Python 3.14.7 (pacote 3.14.7-1). O lock declarava 3.14.6-1. A verificação anterior por substrings não conferia o Python e podia aceitar o valor de um pacote em outro. Os dois workflows agora usam o mesmo verificador por nome, com igualdade de valor e recusa de duplicatas.

O host usava Qt 6.12.0, FreeType 2.15.0 e HarfBuzz 15.1.0. A imagem usa Qt 6.11.2, FreeType 2.14.3 e HarfBuzz 14.4.0. O executável QML conferiu com o SHA-256 do lock. A mudança de ambiente eliminou as diferenças sem trocar referências, fontes ou tolerância. A comparação não isola o efeito individual de cada biblioteca.

## Importação pelo Editor de Temas

Os dois casos `test_capturas_de_evidencia_dos_dois_viewports` passaram no runner isolado. Em cada pasta de `build/visual-evidence`, `metrics.json` registrou zero pixels diferentes e delta máximo zero.

| Fluxo | Cenários | Capturas idênticas |
|---|---|---:|
| ES-DE | Ações e corpo, 24 esquemas, rodapé com foco no nome, relatório extenso compacto e largo | 5 de 5 |
| RetroFE | Ações e corpo, rolagem até o foco, relatório extenso compacto e largo | 4 de 4 |

Inspeção dos dois estados iniciais compactos confirmou campo de origem com foco, ações inferiores visíveis e indicação do esquema ou layout. As capturas usam dados de teste.

## Isolamento

O primeiro ensaio ampliado foi interrompido. Um subprocesso do Launcher substitui `PYTHONPATH` pela fonte e perdeu acesso ao pacote `jsonschema`. O erro foi reproduzido importando a CLI com o mesmo caminho. Para a repetição, o diretório privado preparado com `pip --require-hashes` ficou acessível por um arquivo de caminhos somente leitura dentro do contêiner descartável. O CI já instala as dependências no ambiente da imagem. Nenhum pacote global do host foi alterado.

## Studio e inspetor compacto

No ambiente canônico, passaram 17 casos de Launcher. O teste de autoria por mouse falhou, entre outros pontos, em alinhamento de texto, foco de efeitos, seleção de variante e âncora. Na captura original, glifos ausentes alteravam a largura implícita dos controles e projetavam parte do conteúdo para fora do inspetor.

![Antes, com glifos ausentes](01-sem-fonte.png)

Com os mesmos arquivos e apenas `FONTCONFIG_FILE` apontando para a configuração gerada pelo harness, os dois testes visuais passaram. A comparação identificou ainda símbolos não cobertos pela fonte. O editor agora usa caracteres disponíveis nas quatro variantes de Liberation Sans e desenha o cadeado e a alça de rotação. A autoria verifica a presença da família antes da primeira interação. Ambos os testes usam `CanonicalEnvironment` e a paridade preserva a escolha explícita de backend.

Após a correção, sem injetar a variável na linha de comando, `python tools/run_tests_isolated.py tests/integration/test_studio_scene_authoring_e2e.py --tb=short -q` passou nos cinco casos em 57,42 s. Fôlego com 1800 MiB de RAM e 3000 MiB de disco, contêiner sem rede, um núcleo, Qt offscreen. O teste confere o resultado da ponte, a leitura após salvar, o posicionamento e a interação por mouse e teclado. O backend de software indica efeitos indisponíveis. Não há aceite de áudio, aceleração ou fidelidade de GPU nesta prova.

![Árvore de camadas e alça de rotação](02-camadas.png)

![Foco em Editar efeitos com a janela reduzida](03-foco.png)

## Fechamento dos gates em fonte

A primeira execução integral na imagem terminou com 7.875 aprovados, 71 pulados e quatro falhas. Dois testes precisavam de GNU Make. A montagem incompleta omitia 14 arquivos versionados de `.zcode`, `test-reports` e `wheelhouse`. O Git os via como exclusões. No caso Bedrock, a imagem não trazia Bubblewrap e o processo falhava antes de chegar ao provedor de teste.

A repetição usou o checkout com esses caminhos e GNU Make em leitura, a mesma imagem pelo digest acima, a Python 3.14.7 da `.venv`, rede externa desabilitada e um núcleo. O teste Bedrock passou a distinguir a falta de isolamento da recusa do provedor. Confere a ausência do marcador de entrada no primeiro caso e a saída 75 no segundo, sempre preservando o mundo recente. No host com Bubblewrap também passou o caminho com namespace. Nenhum fluxo real ganhou exceção de isolamento.

| Prova local | Resultado | Reserva pedida ao Fôlego |
|---|---|---|
| Quatro casos que falharam | 4 aprovados em 7,54 s | 790 MiB de RAM e 650 MiB de disco |
| Suíte integral com cobertura de branches | 7.879 aprovados, 71 pulados, 28 avisos, 85,72% em 3.592,79 s | 1.560 MiB e 4.500 MiB |
| Seleção visual separada, Qt 6.11.2 | 423 aprovados, 19 pulados, 2 avisos em 2.269,66 s | 1.450 MiB e 3.000 MiB |
| Qt 6.12.0 offscreen no host, RHI e áudio isolado | 24 aprovados e 1 pulado em 76,79 s | 1.152 MiB e 1.200 MiB |

O invólucro de terminal foi interrompido durante os gates longos. Os processos dos contêineres continuaram. O resultado de cada suíte vem do resumo do pytest, dos relatórios JUnit completos com zero erros e falhas e da comparação do estado XDG. Rodadas interrompidas antes de gerar os relatórios foram excluídas. As execuções foram seriadas e monitoradas, com pausa diante de pressão ou concorrência e reserva mínima de 4 GiB no host.

A comparação dos identificadores JUnit confirmou que a rodada do host cobriu os 16 casos RHI e os dois de áudio pulados pelo gate de software. O módulo restante, `test_media_fit_parity.py`, passou isoladamente com PySide6 e Shiboken 6.12.0 disponíveis no host, confrontando 512 combinações de enquadramento. Os totais das rodadas se sobrepõem. Nenhum skip foi contabilizado como sucesso no ambiente de origem.

Após as integrais, a URL fictícia recusada em `test_core_net.py` foi construída com `urlunsplit` para que o arquivo não contenha uma URL literal com credenciais. A entrada produzida e o código de erro exigido permanecem iguais. Os 20 casos do módulo passaram em seguida. Não houve alteração do runtime nessa etapa.
