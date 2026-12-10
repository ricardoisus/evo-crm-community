# instagram-gateway

Data: 10/12/2026. Etapa 1 da cadeia "Social Selling: seguidores" (fase 1 do design).
Status (10/12/2026, fase 0): instalado no homelab e validado contra o Instagram real com o @incon.vendas
(status ok, 144 seguidores lidos, perfil com 9 imagens, 1 DM de teste enviada a `oricardohenrique_`). Ver
"Resultado da fase 0" abaixo.
Fonte: [design](../../docs/superpowers/specs/2026-12-10-social-selling-seguidores-design.md), seções 5.1, 6 e 7.

Serviço "burro" que roda no **homelab** (IP residencial) e mantém a sessão do @incon.vendas num Chromium real com
perfil persistente. Sob comando da Evo, ele lê seguidores, lê perfis e manda a primeira DM. Não guarda fila, não
decide quem abordar e não tem horário: isso fica na Evo.

| Peça | Onde |
|---|---|
| API HTTP (FastAPI, 1 processo) | `instagram_gateway/app.py`: autenticação, fila de 1, bloqueio, idempotência |
| Porta do navegador | `instagram_gateway/port.py` (interface); `playwright_browser.py` (Chromium real) |
| Seletores e formatos do Instagram | `instagram_gateway/selectors.py`: conferidos na fase 0; único arquivo a ajustar se a página mudar |
| Ritmo humano | `instagram_gateway/pace.py` |
| Estado persistente | `instagram_gateway/store.py`: SQLite em `$IG_GATEWAY_DATA_DIR/gateway.db` |
| Instalação | `deploy/install.sh`, `deploy/systemd/*.service`, `deploy/env.example`, `deploy/cloudflared-ingress.example.yml` |

## Contrato HTTP

Base: `https://ig-gateway.agenciavetorial.com` (cloudflared → `127.0.0.1:8790`). Todo pedido exige
`Authorization: Bearer <IG_GATEWAY_TOKEN>` (comparação em tempo constante). Sem ele, **qualquer** caminho,
inclusive inexistente, responde `401 {"erro":"nao_autorizado"}`. Não há `/docs` nem `/openapi.json`.

**Erros** sempre no formato `{"erro": "<codigo>", ...campos opcionais}`:

| HTTP | `erro` | Quando | O que a Evo faz |
|---|---|---|---|
| 401 | `nao_autorizado` | token ausente/errado | erro de configuração |
| 404 | `perfil_nao_encontrado` | `/profiles/:username` inexistente | triagem sem dados |
| 404 | `conversa_nao_encontrada` | `/threads/:username` sem conversa no Direct (ou `thread_key` de outra pessoa) | sem histórico a importar |
| 409 | `ocupado` | outra ação em curso (fila de 1) | tentar no próximo ciclo; não é erro |
| 422 | `requisicao_invalida` (+ `campos: [...]`) | corpo/username inválido; nunca ecoa o corpo | bug do chamador |
| 422 | `idempotency_key_reutilizada` | mesma chave com outro `username` ou outro texto | bug do chamador |
| 423 | `sessao_bloqueada` (+ `session`, `motivo`) | sessão não ok (ver abaixo) | pausar aberturas pelo navegador, notificar, mostrar "Entrar na conta" |
| 503 | `navegador_indisponivel`, `navegacao_falhou`, `api_falhou`, `api_http_<n>`, `ds_user_id_desconhecido`, `seguidores_indisponiveis`, `link_seguidores_ausente`, `modal_seguidores_ausente` | falha técnica | tentar no próximo ciclo |
| 500 | `erro_interno` | inesperado | tentar no próximo ciclo |
| — | (conexão recusada/timeout/530 do Cloudflare) | homelab suspenso 01–05 h ou fora | estado normal, **não** pausa o Social Selling |

`motivo` de bloqueio: `sessao_nao_confirmada` (instalação nova, antes do 1º `/status`), `login_necessario`,
`checkpoint` ("confirme que é você", desafio, suspensão), `limite_de_acao` ("tente novamente mais tarde",
feedback_required, HTTP 429), `conta_divergente` (navegador logado em outra conta que não `IG_GATEWAY_ACCOUNT`,
pelo nome ou por `ds_user_id` diferente do validado), `conta_nao_confirmada` (logado, mas a página não mostrou o
nome da conta e não há `ds_user_id` validado antes para comparar).

**Identidade da conta.** A sessão só fica `ok` (inclusive por `POST /session/confirm`) quando a conta aberta é
comprovadamente `IG_GATEWAY_ACCOUNT`: o nome mostrado na página é igual ao configurado — o `ds_user_id` dessa checagem
fica gravado como **validado** — ou, se o nome não aparecer, o `ds_user_id` do cookie é igual ao validado antes. Sem
nome e sem `ds_user_id` validado → `conta_nao_confirmada`; `ds_user_id` diferente → `conta_divergente`. Um banco de
versão anterior (sem a coluna de validação) volta a `sessao_nao_confirmada` até a próxima checagem confirmar o nome.

### `GET /status`
Estado da sessão. Faz no máximo 1 checagem leve (abre a página inicial) a cada `IG_GATEWAY_STATUS_CACHE_SECONDS`
(300 s); se a fila estiver ocupada, responde o último estado sem tocar no navegador. Nunca responde 423.

```json
{"session": "ok", "account": "incon.vendas", "ds_user_id": "1234567890", "busy": false,
 "checked_at": "2026-12-10T15:00:00Z"}
{"session": "bloqueada", "account": "incon.vendas", "ds_user_id": "1234567890", "busy": false,
 "checked_at": "2026-12-10T15:05:00Z", "motivo": "checkpoint", "blocked_at": "2026-12-10T14:58:00Z"}
```
`session`: `ok` | `login_necessario` | `bloqueada`. `motivo` e `blocked_at` só aparecem fora de `ok`.

**Saída do bloqueio** (persistente em SQLite, sobrevive a reinício): depois que Ricardo resolve pela tela remota,
a próxima checagem do `/status` com a página ok **e a identidade confirmada** libera sozinha `login_necessario`,
`checkpoint`, `conta_divergente`, `conta_nao_confirmada` e `sessao_nao_confirmada`. `limite_de_acao` **só** sai por `POST /session/confirm`.

### `POST /session/confirm` (rota extra, sem corpo)
Força a checagem agora (ignora o cache) e libera qualquer motivo se a página estiver ok e a identidade da conta
for confirmada (regra acima). Resposta = `/status`.
`409 ocupado` se houver ação em curso. Para o botão "Já resolvi, retomar" na tela da Evo.

### `GET /followers`
Seguidores da conta logada (a página busca de 12 em 12 ao rolar o modal, com pausas de 2–5 s; teto
`IG_GATEWAY_FOLLOWERS_MAX`). Usernames em minúsculas, sem duplicatas.

`complete: true` só quando a última página foi lida (sem `next_max_id`). Se o teto for atingido com mais páginas
disponíveis (`motivo: "teto_atingido"`) ou a lista parar de carregar antes do fim (`motivo:
"paginacao_interrompida"`), a resposta traz o que foi lido com `complete: false` e `motivo`. **A Evo só conclui a
importação inicial (e só trata ausentes como "não seguem mais") quando `complete` for `true`**; numa leitura parcial
ela pode guardar os seguidores lidos, mas não marca a leitura como completa.
```json
{"count": 136, "complete": true, "read_at": "2026-12-10T15:00:00Z",
 "followers": [{"username": "ana.semijoias", "full_name": "Ana", "is_private": false,
                "profile_pic_url": "https://scontent...jpg"}]}
{"count": 5000, "complete": false, "motivo": "teto_atingido", "read_at": "...", "followers": [...]}
```
`profile_pic_url` é a URL da CDN (expira); o perfil completo traz a foto como data URL.

### `GET /profiles/{username}`
Mesmo formato do `business_discovery` lido hoje por `SocialSelling::ProfileFetcher`, mais `is_private` e
`read_at`. `@` inicial é aceito; username é normalizado para minúsculas.
```json
{"username": "ana.semijoias", "name": "Ana Semijoias", "biography": "...", "website": "https://...",
 "followers_count": 1234, "follows_count": 321, "media_count": 87, "is_private": false,
 "is_business": false, "category": null,
 "profile_picture_url": "data:image/jpeg;base64,...",
 "media": {"data": [{"caption": "...", "media_type": "IMAGE", "timestamp": "2026-12-01T12:00:00+0000",
                     "media_url": "data:image/jpeg;base64,..."}]},
 "read_at": "2026-12-10T15:00:00Z"}
```
- Até 9 itens do grid. `media_type`: `IMAGE` | `VIDEO` | `CAROUSEL_ALBUM`; `media_url` é sempre **imagem** (capa,
  no caso de vídeo) e já vem como data URL (≤ 1,5 MB cada; `null` se a imagem falhar). Não há `thumbnail_url`.
- Perfil privado: `is_private: true` e `media.data` em geral vazio.
- **Atenção Etapa 2:** `ProfileFetcher#images` hoje baixa URLs com `Net::HTTP`; com o gateway as URLs já são
  `data:` e devem ser usadas como estão.

### `POST /messages`
```json
{"username": "ana.semijoias", "text": "Oi, Ana!\nVi seu perfil...", "idempotency_key": "<id do prospect>"}
```
`username` 1–30 de `[A-Za-z0-9._]` (`@` aceito); `text` 1–1000 caracteres (quebras de linha viram Shift+Enter);
`idempotency_key` 1–128. Abre o Direct → "Nova mensagem" → busca o username **exato** → "Bate-papo" → digita
caractere a caractere → Enter → confere a mensagem na conversa: só confirma `enviado` uma **nova** mensagem de
saída — o texto saiu do campo de digitação e há um nó a mais com o fim da mensagem do que no histórico anterior ao
Enter. Uma abertura anterior igual ou uma mensagem recebida igual não confirma (vira `incerto`).

Resposta `200` (cabeçalho `Idempotent-Replayed: true|false`):
```json
{"status": "enviado", "thread_id": "340282366841710300949128"}
{"status": "nao_enviado", "motivo": "usuario_nao_encontrado"}
{"status": "incerto", "thread_id": "3402...", "motivo": "envio_nao_confirmado"}
```
| `status` | `motivo` | Significado | Repetir a mesma chave |
|---|---|---|---|
| `enviado` | — | mensagem vista na conversa | devolve a mesma resposta, não reenvia |
| `incerto` | `envio_nao_confirmado`, `falha_exibida`, `bloqueio_apos_envio`, `interrompido` | apertou Enter e não confirmou (ou caiu depois do Enter) | devolve a mesma resposta, **nunca** reenvia. A Evo trata como enviado e sinaliza conferência manual |
| `nao_enviado` | `usuario_nao_encontrado`, `erro_navegador`, `navegador_indisponivel`, `navegacao_falhou`, `botao_nova_mensagem_ausente`, `busca_ausente`, `botao_conversar_ausente`, `campo_mensagem_ausente`, `texto_nao_digitado` | falhou **antes** do Enter; nada saiu | nova tentativa real é permitida (a chave não fica presa) |

Outros retornos: `409 ocupado` (inclusive repetição enquanto o envio original ainda roda: tente de novo depois),
`423 sessao_bloqueada` (bloqueio detectado antes do Enter; nada saiu), `422`. Uma repetição de chave já
concluída responde 200 mesmo com a sessão bloqueada.

Garantias: a chave é gravada (SQLite, `synchronous=FULL`) como `enviando` **antes** do Enter; se o processo cair
depois disso, o próximo pedido com a chave recebe `incerto/interrompido`. Se a Evo desistir por timeout, o envio
continua até o fim e grava o resultado. O texto nunca é gravado (só SHA-256) nem registrado em log.

### `GET /threads?max=1000` (conversas existentes no Direct)
Abre a caixa de entrada, rola a lista de conversas (a página busca as próximas) e abre as solicitações
(`/direct/requests/`, sem aceitar nada). **Não abre nenhuma conversa** (nada fica "visto").
```json
{"count": 33, "complete": true, "read_at": "…",
 "threads": [{"username": "ana.semijoias", "full_name": "Ana", "thread_key": "104189227646994", "thread_id": "2932…",
              "folder": "INBOX", "is_group": false, "last_activity_at": "2026-12-10T16:18:02.000Z",
              "usernames": ["ana.semijoias"]}]}
```
`folder`: `INBOX` (Principal/Geral) ou `PENDING` (solicitação). `complete: false` + `motivo` (`teto_atingido`,
`paginacao_interrompida`, `solicitacoes_nao_lidas`) = lista parcial: quem está nela tem conversa, mas a ausência
não prova nada. `max` 1–2000.

### `GET /threads/{username}?limit=50[&thread_key=…]` (histórico de uma conversa)
Com `thread_key` (da lista acima) abre `/direct/t/<thread_key>/`; sem ele procura a conversa nas primeiras páginas
da caixa de entrada e nas solicitações. Lê as mensagens que a página carrega (20 mais novas) e rola a conversa para
cima com a roda do mouse até `limit` (1–200) ou o início. **Nunca digita.** Abrir a conversa a marca como vista no
Instagram.
```json
{"username": "ana.semijoias", "thread_key": "104189227646994", "count": 2, "complete": true, "opened": true,
 "read_at": "…", "messages": [
   {"id": "mid.$…", "direction": "saida", "kind": "texto", "text": "Oi, Ana!", "sent_at": "2026-12-09T15:00:00.000Z"},
   {"id": "mid.$…", "direction": "entrada", "kind": "audio", "text": "[áudio de 39s]", "sent_at": "…"}]}
```
Mensagens do mais antigo ao mais novo. `kind`: `texto`, `audio` ("[áudio de Ns]"; o áudio não é baixado),
`story` ("[respondeu a um story] …"), `compartilhamento` ("[compartilhou uma publicação] …"), `whatsapp`
("[compartilhou um número de WhatsApp] …"), `aviso` (avisos do Instagram), `midia` ("[imagem]", "[vídeo]"…).
Reações não entram. `complete: false` = havia mais antigas além do `limit`.

**Timeouts na Evo:** `POST /messages` leva tipicamente 30–120 s (navegação + digitação humana); usar read
timeout ≥ 180 s. `GET /followers` com ~150 seguidores ≈ 30 s; `GET /profiles` ≈ 10–20 s.

## Variáveis de ambiente

| Variável | Padrão | Uso |
|---|---|---|
| `IG_GATEWAY_TOKEN` | — (obrigatória, ≥ 32) | Bearer. Na Evo: `SOCIAL_SELLING_GATEWAY_TOKEN` (web + sidekiq) |
| `IG_GATEWAY_ACCOUNT` | `incon.vendas` | conta esperada; outra → `conta_divergente` |
| `IG_GATEWAY_HOST` / `IG_GATEWAY_PORT` | `127.0.0.1` / `8790` | escuta local |
| `IG_GATEWAY_DATA_DIR` | `/var/lib/instagram-gateway` | `gateway.db` e `browser-profile/` |
| `IG_GATEWAY_PROFILE_DIR` | `$DATA_DIR/browser-profile` | perfil do Chromium (sessão) |
| `IG_GATEWAY_HEADLESS` | `false` | produção com tela (Xvfb) |
| `IG_GATEWAY_PACE` | `human` | `off` só em testes |
| `IG_GATEWAY_STATUS_CACHE_SECONDS` | `300` | cache da checagem do `/status` |
| `IG_GATEWAY_FOLLOWERS_MAX` | `5000` | teto da leitura |
| `IG_GATEWAY_BASE_URL` | `https://www.instagram.com` | só testes |
| `IG_GATEWAY_LOG_LEVEL` | `INFO` | |

Logs: método + modelo da rota (`/profiles/{username}`, sem o username), status, duração, chave de idempotência e
resultado. Nunca texto de mensagem, token, cookies ou corpo de pedido.

## Testes

```sh
cd services/instagram-gateway
uv venv -p python3.12 .venv
uv pip install --python .venv/bin/python -e '.[test]'
.venv/bin/python -m playwright install chromium   # se ainda não houver Chromium do Playwright na máquina
.venv/bin/python -m pytest -q                      # tudo
.venv/bin/python -m pytest -q -m "not browser"     # só a camada HTTP (sem Chromium)
```
`tests/test_playwright_browser.py` roda o Chromium (headless) contra um Instagram falso local
(`tests/fake_site.py` + `tests/fixtures/site/*.html`). Isso prova o fluxo, a detecção de bloqueio e o Shift+Enter
com os seletores de `selectors.py`; **não** prova que eles servem no Instagram real.

## Instalação no homelab

Pré-requisitos: Debian/Ubuntu com systemd, Python 3.12+, o `cloudflared` que já roda no homelab.

```sh
# no homelab, a partir de uma cópia deste diretório (git clone/pull do monorepo)
sudo services/instagram-gateway/deploy/install.sh
```
O script (idempotente) instala Xvfb, x11vnc, noVNC/websockify, cria o usuário `igateway`, copia o código para
`/opt/instagram-gateway/app`, cria o venv, baixa o Chromium do Playwright, cria `/etc/instagram-gateway/env`
(root, 600) com um token aleatório **só se ainda não existir**, instala e (re)inicia 4 unidades:

| Unidade | Escuta | Função |
|---|---|---|
| `instagram-gateway-xvfb` | tela `:99` | tela virtual 1280×900 |
| `instagram-gateway-x11vnc` | `127.0.0.1:5900` | VNC da tela `:99` (só local) |
| `instagram-gateway-novnc` | `127.0.0.1:6080` | noVNC (websockify) |
| `instagram-gateway` | `127.0.0.1:8790` | API + Chromium com perfil em `/var/lib/instagram-gateway/browser-profile` |

Reexecutar o script atualiza o código e preserva sessão, banco e token. Logs: `journalctl -u instagram-gateway`.
O ciclo noturno do homelab (suspensão 01–05 h) não exige nada: as unidades voltam com a máquina.

Token para a Evo: no homelab, `sudo grep ^IG_GATEWAY_TOKEN= /etc/instagram-gateway/env`; gravar o valor em
`SOCIAL_SELLING_GATEWAY_TOKEN` (web + sidekiq) e no arquivo de credenciais privado de Ricardo, registrando o
**nome** no mapa de acessos. Nunca colar em chat, PR ou log.

### Dois hostnames no cloudflared

Ver `deploy/cloudflared-ingress.example.yml`. No túnel que já existe (sem criar outro):

1. **API** `ig-gateway.agenciavetorial.com` → `http://127.0.0.1:8790`. Protegida pelo Bearer (o gateway recusa
   todo o resto). Sem Cloudflare Access, porque a Evo chama de servidor.
2. **Tela remota** `ig-login.agenciavetorial.com` → `http://127.0.0.1:6080`. **Antes** de publicar, criar no
   Cloudflare Zero Trust uma aplicação Access (self-hosted) para esse hostname com política Allow só para o
   e-mail de Ricardo. Endereço de uso:
   `https://ig-login.agenciavetorial.com/vnc.html?autoconnect=1&resize=scale`.

Conferência: `curl -s -o /dev/null -w '%{http_code}' https://ig-gateway.agenciavetorial.com/status` → `401`;
com o Bearer → `200`. `https://ig-login.../vnc.html` sem login no Access → tela do Access, nunca o noVNC.

## Como o gateway lê o Instagram (conferido na fase 0)

O gateway **não fabrica chamadas à API interna**: um `fetch` montado à mão em `/api/v1/users/<id>/info/` levou 429
de corpo vazio e `web_profile_info` levou 404 "not-logged-in", o que marcava a sessão como bloqueada sem motivo.
Agora ele navega e clica como uma pessoa e lê as respostas de rede que a própria página dispara:

- **Sessão (`/status`):** cookies `sessionid` + `ds_user_id`, página inicial sem formulário de login, sem URL de
  checkpoint/login e sem diálogo de bloqueio; nome da conta pelo link do perfil na barra lateral
  (`img alt="Foto do perfil de <conta>"`). Nenhuma chamada de API. Status 429 da própria navegação = limite.
- **Seguidores:** abre `/<conta>/`, clica em "N seguidores" no cabeçalho (`<a role="link" href="#">`) e rola o
  modal; a página busca `GET /api/v1/friendships/<id>/followers/?count=12[&max_id=…]` (`users`, `next_max_id`,
  `has_more`). Bloqueio nessas respostas (429, `feedback_required`, `checkpoint_required`) para tudo.
- **Perfil:** abre `/<username>/`; a página dispara GraphQL `PolarisProfilePageContentQuery` (`data.user`:
  `full_name`, `biography`, `external_url`/`bio_links`, `follower_count`, `following_count`, `is_private`,
  `is_business`, `category`, `hd_profile_pic_url_info`) e `PolarisProfilePostsQuery`
  (`xdt_api__v1__feed__user_timeline_graphql_connection.edges[].node`: `caption.text`, `taken_at`, `media_type`
  1/2/8, `image_versions2.candidates`). O número de posts vem do texto do cabeçalho.
- **Direct:** ícone `svg[aria-label="Nova mensagem"]` → `input[name="queryBox"]` → resultado com o username exato
  → botão "Conversa" → campo `div[role="textbox"][aria-placeholder="Mensagem..."]`. Envio confirmado quando
  cresce o número de nós de texto com o fim da mensagem fora do campo **e** o texto saiu do campo (a conversa não
  usa `role=row`).

- **Leitura do Direct (10/12/2026):** a caixa de entrada dispara GraphQL `PolarisDirectInboxQuery`
  (`get_slide_mailbox_for_iris_subscription.threads_by_folder` / `threads_by_system_folder_and_ig_inbox_folder`:
  `edges[].node.as_ig_direct_thread` com `users[].username`, `thread_key`, `system_folder`, `slide_messages`) e, a
  cada rolagem da lista, `IGDThreadListProfessionalOffMsysPaginationQuery` (`fetch__SlideMailbox`); também
  pré-carrega `IGDThreadDetailQuery` das conversas visíveis. Solicitações: `PolarisDirectMessageRequestQuery`.
  Conversa (`/direct/t/<thread_key>/`): `IGDThreadDetailQuery` (`get_slide_thread_nullable`, 20 mensagens da mais
  nova para a mais antiga, `page_info.has_next_page` = há mais antigas) e, ao rolar para cima,
  `IGDMessageListOffMsysQuery` (`fetch__SlideThread`). Direção: `sender_fbid` igual a
  `viewer.interop_messaging_user_fbid` = saída. `content_type`: `TEXT`, `AUDIOS`, `MESSAGE_INLINE_SHARE`,
  `MONTAGE_SHARE_XMA`, `WHATS_APP_NUMBER_SHARE_XMA`, `REACTION_LOG_XMAT`, `IG_DETECTED_OUTCOMES_XMAT`,
  `LINK_CTAXMAT`. `tombstone_reason: "blocked"` aparece em mensagens normais (não é apagada). Exploração com 5
  navegações, sem digitar nada, sem sinal de restrição.

Formatos reais (só estrutura, valores fictícios) em `tests/fixtures/real/`; o site falso dos testes se comporta
como a página real (é ela que chama a API).

### Resultado da fase 0 (10/12/2026)

- `GET /status` → `session: ok`, `account: incon.vendas`.
- `GET /followers` → 144 (igual ao cabeçalho do perfil), ~50 s, 12 rolagens do modal.
- `GET /profiles/<seguidor>` → todos os campos, 9 imagens em data URL, foto de perfil em data URL.
- `POST /messages` (`fase0-teste-1`, para `oricardohenrique_`) → `enviado`, `thread_id` presente; conferido na tela:
  uma única mensagem.
- Nenhum sinal de restrição. Pendente: conferir o eco no canal inconvendas da Evo (passo 7 abaixo).

## Roteiro da fase 0 (prova no homelab)

Executar com Ricardo, depois da instalação e dos dois hostnames. Nenhum agente digita senha ou resolve captcha.

1. **Login.** Ricardo abre `https://ig-login.agenciavetorial.com/vnc.html?autoconnect=1&resize=scale`. Se ainda
   não houver janela do Chromium, chamar uma vez `GET /status` (com o Bearer) para o gateway abri-la. Na aba
   aberta pelo gateway, Ricardo entra em instagram.com com @incon.vendas, resolve 2FA/verificação e marca
   "salvar informações". Não fechar a janela.
2. **Sessão.** `GET /status` → esperado `session: ok`, `account: incon.vendas`, `ds_user_id` preenchido. Se vier
   `login_necessario`/`checkpoint`, refazer o passo 1 e chamar `POST /session/confirm`.
3. **Ajustar seletores.** Com o DevTools (pela tela remota ou `--remote-debugging` local), conferir cada item de
   `instagram_gateway/selectors.py`: endpoints de seguidores/perfil/info, botão "Nova mensagem", campo de busca,
   botão "Bate-papo", campo de mensagem, onde a mensagem enviada aparece, textos de bloqueio. Corrigir só lá e
   rodar os testes.
4. **Seguidores.** `GET /followers` → `count` igual (ou muito próximo) ao número mostrado no perfil
   (~136 em 10/12) e usernames reconhecíveis.
5. **Perfil.** `GET /profiles/oricardohenrique_` e o de um seguidor de perfil pessoal → bio, contagens, até 9
   imagens em data URL.
6. **1 DM de teste**, só para a conta aprovada:
   ```sh
   curl -sS -X POST https://ig-gateway.agenciavetorial.com/messages \
     -H "Authorization: Bearer $SOCIAL_SELLING_GATEWAY_TOKEN" -H 'Content-Type: application/json' \
     -d '{"username":"oricardohenrique_","text":"Teste do gateway (fase 0)\nSegunda linha","idempotency_key":"fase0-1"}'
   ```
   Esperado `{"status":"enviado","thread_id":"..."}`; repetir o mesmo comando → mesma resposta com
   `Idempotent-Replayed: true` e **nenhuma** segunda mensagem no celular de `oricardohenrique_`. A mensagem deve
   chegar em duas linhas.
7. **Eco no canal inconvendas.** Na Evo (caixa Instagram inconvendas), conferir se apareceu contato
   `oricardohenrique_` com conversa contendo a mensagem de saída (eco `is_echo` do webhook). Anotar o resultado:
   ele decide o item "ligar a DM à conversa" da Etapa 2 (seção 5.2 do design). Responder pelo celular de
   `oricardohenrique_` e conferir que a resposta cai na mesma conversa.
8. Registrar na memória (mapa de acessos e rotinas): hostnames, unidades, caminho do env e nome da variável do
   token; e o resultado do eco.
