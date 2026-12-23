# Studio · Autoria visual de experiências

O autor começa pela cena. Escolhe fotos de uma biblioteca ou pasta, arrasta para a área de criação, posiciona, redimensiona e alinha. Depois compara o resultado em prévia e decide se precisa de um tratamento visual. A janela do Studio e o tamanho de um objeto são controles independentes. Ampliar o espaço de edição muda a escala de trabalho e preserva a composição.

Abra `index.html` no navegador com a pasta vizinha `assets` disponível. O estudo cobre a autoria em 16:9, com três cenas demonstrativas, incluindo a moldura da sessão, e uma cena em branco. O Launcher existente é o destino da experiência quando a integração com o SteamZero for feita. O estudo é uma ferramenta local de revisão do fluxo e da interface.

## Funções e aceites do protótipo

| Etapa | Função | O que observar |
| --- | --- | --- |
| Trazer mídia | Escolher fotos ou uma pasta acessível, arrastar fotos do sistema para a cena, filtrar por origem ou nome. | Foto disponível na biblioteca. Soltar na cena cria uma instância naquela posição. |
| Compor | Selecionar na cena ou nas camadas, mover pelo corpo e redimensionar pelas alças. | Resposta durante o gesto. Cantos podem manter a proporção. Guias aparecem ao aproximar bordas e centros. |
| Alinhar | Selecionar várias camadas com Shift e usar comandos visuais. | Uma camada se alinha à cena. Um grupo usa os limites da própria seleção. |
| Organizar | Mudar de cena, adicionar texto, ordenar, ocultar e bloquear camadas. | Os objetos ficam acessíveis pela árvore, inclusive quando estão cobertos. Desfazer e refazer preservam o contexto da cena. |
| Refinar | Aplicar preset de cor, ajustar brilho ou saturação e escolher o enquadramento. | Cada instância muda na hora. A foto original pode ser reutilizada com outro tratamento. |
| Conferir | Abrir a prévia e percorrer as cenas com a mesma composição do editor. | A prévia oculta guias e alças. A volta ao editor mantém a seleção e os ajustes. |
| Levar adiante | Baixar um arquivo de revisão e reabri-lo no mesmo protótipo. | A geometria, o tratamento e as fotos importadas acompanham o projeto. |

A aba **Jornada** acrescenta o grafo de menus e etapas ao mesmo projeto. Veja [estrutura, exemplos e limites da Jornada](JORNADA.md).

## Limites e decisões

- **Pasta compartilhada.** O protótipo lê as imagens das pastas às quais o navegador e o sistema dão acesso, inclusive uma pasta de rede montada que apareça no seletor. O arquivo de revisão pode ser levado a uma pasta comum pela pessoa. Acesso remoto, permissões, sincronização e edição por várias pessoas ainda exigem decisão de produto.
- **Arquivos locais.** PNG, JPEG e WebP, até 8 MiB por imagem, 24 milhões de pixels, 30 fotos e 32 MiB de fotos importadas no projeto. Uma pasta é lida na hora da seleção. Alterações posteriores na pasta precisam ser importadas de novo. Use fotos que você tem autorização para transportar.
- **Retenção.** As alterações vivem na aba. Baixe e confira o arquivo de revisão antes de fechar. Ao reabrir, o arquivo substitui o projeto em edição após confirmação quando há alterações. O histórico de desfazer pertence à aba. Cada projeto comporta 20 cenas e 60 camadas por cena.
- **Compartilhamento do master.** Uma fonte pode servir a várias camadas e cenas. O arquivo de revisão carrega cada foto importada uma vez. As duas artes fictícias vêm dos recursos distribuídos junto ao protótipo.
- **Dados e execução.** O documento é um formato local de demonstração. A prévia usa a mesma composição visual do editor no navegador. Validação no Theme Engine, execução no Launcher, qualidade em hardware, controle físico e compatibilidade com RetroFE ou ES-DE têm aceites próprios.
- **Filtros.** Separei filtro de biblioteca, que ajuda a localizar uma foto, de tratamento visual, que muda como uma instância aparece. A biblioteca começa com fotos de demonstração e usa as mesmas ações para as fotos da pessoa.

## Verificação da experiência

- No navegador, arrastei fotos da biblioteca para a cena, movi uma foto e redimensionei pelo canto mantendo a proporção. Selecionei duas camadas e confirmei que o alinhamento igualou a posição vertical.
- Conferi a composição em 1440 × 900 e 1024 × 740. A área de edição encolheu e as posições relativas se mantiveram. A janela menor permaneceu sem rolagem horizontal.
- Testei a entrada de um PNG pelo seletor, o filtro Minhas fotos, o tratamento monocromático, desfazer e refazer. A prévia preservou o tratamento, e o editor retomou a seleção ao voltar.
- Reabri no navegador um arquivo produzido pelo serializador com três cenas e uma foto incorporada. A geometria e o tratamento foram restaurados. Um arquivo inválido preservou o projeto aberto. O navegador de teste não confirmou a gravação via botão de download. Seleção de uma pasta de rede e arraste vindo do gerenciador de arquivos precisam de prova no ambiente de uso.

## Trabalho para o produto

1. Levar a autoria direta ao canvas do Theme Studio. Conectar seleção, alças, encaixe, alinhamento, camadas e histórico às instâncias e IDs existentes. Aceite com cenas nativas e importadas.
2. Conectar o seletor de mídia à biblioteca canônica. Definir autorização, propriedade e como lidar com fonte compartilhada indisponível, movida ou alterada. Confirmar em separado a política de compartilhamento do projeto.
3. Persistir posições, receitas, bindings e cenas no contrato nativo. Provar rascunho, reabertura, conflito, recuperação e exportação transportável conforme as dependências e licenças.
4. Exercitar a mesma revisão na prévia do Theme Studio e no Launcher. Verificar proporções, estados de erro, acessibilidade, entrada e degradação do tratamento visual. Atribuir cada divergência ao editor, renderer ou serviço responsável.

Referências de produto em `docs/recovery/2026-10-16/DIRECAO.md`, `docs/07-ui-ux/STEAMZERO-EDITORIAL-DESIGN-BIBLE.md` e seção 22 de `docs/01-product/THEME-ENGINE-AND-STUDIO.md`.
