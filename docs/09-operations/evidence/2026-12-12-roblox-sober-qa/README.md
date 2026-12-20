# Favorito Roblox após atualização do Sober

A validação foi executada no Steam Deck com Flatpak 1.18.4 em
uma instalação privada, KWin virtual com XWayland e Wi-Fi home.
O OSTree verificou as duas assinaturas do Flathub.

| Etapa | Commit Flatpak | Resultado |
| --- | --- | --- |
| Abertura inicial pelo favorito | `a611b863277f7d33c448111a728c857b8a92cac006da0d33f6d053b1e585106a` | O Sober de 5 de novembro abriu a tela de termos e o adaptador registrou uma tentativa. |
| Atualização com a versão anterior em execução | `1a6c532f7b03b14e15e97fae97d728fd4fc6f2e307860c671f6390d724696b52` | O PID anterior continuou ativo. O Launcher invalidou a tentativa antiga. Um novo pedido indicou explicitamente o commit atualizado, com a confirmação indisponível enquanto o processo antigo permanecia aberto. |
| Nova abertura após encerrar o processo antigo | `1a6c532f7b03b14e15e97fae97d728fd4fc6f2e307860c671f6390d724696b52` | A versão de 22 de novembro abriu a tela de termos. Outra instância do adaptador recuperou a nova tentativa. |

[Captura antes da atualização](02-sober-antes-da-atualizacao.png)
· [Captura após a atualização](03-sober-depois-da-atualizacao.png)

As duas aberturas chegaram à tela de termos. A confirmação **Abre direto**
permaneceu desligada. A entrada efetiva na experiência continua pendente.

## Link copiado da página em português

A Jornada agora aceita URLs de jogos da Roblox com o prefixo de idioma.
O endereço em português e o endereço padrão identificam o mesmo
favorito pelo ID da experiência. **Abrir cliente** usa esse ID no URI
Roblox e **Abrir página** envia ao navegador o endereço público
canônico. A restrição a links públicos continua valendo para URLs
localizadas.
[Exemplo na página oficial da Roblox em português](https://www.roblox.com/pt/games/920587237/Adopt-Me)

No Deck, **Abrir página** pediu o endereço canônico ao `xdg-open`.
Um navegador com perfil privado e sem sessão chegou a
**Adopt Me!** e confirmou o ID 920587237 no endereço final. Um
favorito público `ExperienceDetails` entregou o endereço de
compartilhamento correto ao mesmo navegador, e a Roblox
redirecionou essa solicitação para a página de login.

Na rota **Abrir cliente**, esse favorito `ExperienceDetails`
abriu o Sober no commit instalado. O adaptador recuperou o
registro da tentativa, e a janela mostrou a tela de termos.
A entrada na experiência e o indicador **Abre direto**
continuam pendentes de uma sessão autorizada.
[Captura do Sober acionado pelo link compartilhado](04-sober-link-compartilhado.png)

## Confirmação durante a abertura do cliente

O Launcher aguarda a sessão do Sober associada à tentativa antes de
habilitar **Abriu direto**. Se a sessão desaparecer, o botão volta a
ficar indisponível. **Abrir página** continua disponível. A checagem do
processo libera a ação de confirmar. A entrada na experiência ainda
depende da observação do usuário.

Os testes da ponte simularam abertura atrasada, processo diferente e
saída da instância. O teste Qt reabriu os favoritos durante a espera,
recebeu a atualização sem precisar fechar o diálogo e confirmou que o
botão voltava a ficar indisponível quando a sessão saía.

No Steam Deck, uma sonda com a versão privada do Sober em KWin virtual
e rede bloqueada registrou a tentativa com a confirmação indisponível.
O Flatpak mostrou a instância correspondente cerca de quatro segundos
depois. A confirmação ficou disponível enquanto a instância existia e
voltou a ficar indisponível ao encerrá-la. O cliente mostrou uma janela
de erro nessa execução offline. O favorito permaneceu sem **Abre direto**
durante toda a prova.
