# Social Selling: detecção de seguidores e abordagem pelo homelab — design

Data: 10/12/2026 · Pedido de Ricardo (Incon) · Status: rascunho para aprovação

## 1. Intenção

O agente de social selling da Incon precisa abordar quem segue o @incon.vendas. Hoje o módulo Social Selling da
Evo CRM já faz triagem, fila, horário comercial, follow-ups, funil e conversa com IA, mas **não sabe quem segue a
conta** e **não consegue mandar a primeira DM** a quem nunca escreveu. Os dois bloqueios são da Meta:

- A API oficial só informa o **número** de seguidores (`followers_count`); não lista quem segue nem avisa de follow.
- A API de mensagens só envia a quem escreveu para a conta nas últimas 24 h (ou comentou, respondeu story etc.).

A solução: uma aplicação no **homelab** (IP residencial) mantém a sessão do @incon.vendas num navegador real e faz,
sob comando da Evo, o que a API não permite: ler seguidores, ler perfis e mandar a primeira DM. A Evo continua sendo
o cérebro e a tela. Nada roda no Mac de Ricardo; nada é script solto.

### Por que o homelab e não o servidor da Evo
A Evo roda num data center (Hetzner). O Instagram desconfia de sessão em IP de data center: em 09/12 uma sessão
exportada e usada fora do navegador original foi recusada (401/429). O homelab sai pelo IP residencial de Ricardo,
o mesmo perfil de acesso de uma pessoa usando a conta em casa.

## 2. Objetivos, não objetivos e anti-objetivos

**Objetivos**
1. Na primeira execução, importar **todos** os seguidores atuais, triar cada um e: no ICP → fila de abordagem;
   fora do ICP → card em **Perdido** e nunca abordar.
2. A cada 10 min, detectar seguidores novos e colocá-los no mesmo caminho. Fora do horário comercial (08–21 h,
   Brasília) eles esperam; triagem pode acontecer a qualquer hora, envio só no horário.
3. Mandar a abertura pelo navegador do homelab, com ritmo humano e limites; quando a pessoa responder, a conversa
   segue pela API oficial com o agente "Incon - Instagram Social Selling" (como já funciona).
4. Funil gerido automaticamente: Novo Lead (abordado) → Qualificação (respondeu) → Ganho (lead entregue ao time/SDR)
   / Perdido (fora do ICP, recusou, desqualificado ou sem resposta após os follow-ups).
5. Tudo visível e controlável na tela `/social-selling`: estado da conexão, última leitura, seguidores, fila,
   perdidos com motivo, pausar/retomar, entrar na conta.

**Não objetivos**
- Agendar reunião (decisão de 09/12: o agente leva ao time comercial; o SDR agenda).
- Curtir, comentar, seguir de volta, detectar unfollow, abordar quem não segue a conta.
- Follow-ups pelo navegador: follow-up só pela API oficial, dentro da janela de 24 h (regra atual mantida).

**Anti-objetivos (seria fracasso mesmo funcionando)**
- A conta @incon.vendas cair em verificação/bloqueio por excesso de automação.
- Abordar duas vezes a mesma pessoa, ou abordar quem foi marcado como fora do ICP/desqualificado.
- Lógica de negócio espalhada fora da Evo, ou algo que só funciona com o Mac ligado.
- O agente responder sem saber que a abertura foi enviada.

## 3. Restrições

- Envio só 08–21 h Brasília; limite diário de aberturas (hoje 15) e intervalos aleatórios já existentes.
- O homelab suspende de propósito das 01:00 às 05:00 (fora do horário de envio). A Evo deve tratar "homelab fora"
  como estado normal, não como erro que pausa o ciclo.
- Login, 2FA e qualquer verificação do Instagram são feitos por Ricardo, pela tela remota do navegador. Nenhum
  agente digita senha nem resolve captcha.
- Conta de teste aprovada para receber mensagens: `oricardohenrique_`.
- Perfis de marketing/agência/tráfego/consultoria/mentoria nunca são abordados (regra já em `SocialSelling::Decision`).
- Config nova não pode morar em `agent_bots.bot_config` (o core-service reescreve esse campo).

## 4. Abordagens consideradas

| Abordagem | Prós | Contras | Escolha |
|---|---|---|---|
| A. Navegador real (Chromium + perfil persistente) no homelab, comandado pela Evo | IP residencial, sessão de navegador comum, login/2FA por Ricardo | Mais trabalho que uma API paga; homelab precisa estar ligado | **Escolhida** (Ricardo, 10/12) |
| B. API privada do Instagram (instagrapi) | Leve e rápida | É o que o Instagram mais detecta; maior risco de bloqueio | Descartada |
| C. Serviço pago (HikerAPI/Apify) para ler seguidores + navegador para enviar | Menos exposição da conta na leitura | Dependência de terceiro; envio continua no navegador | Plano B só para leitura, se A falhar |
| Tudo dentro da Evo (Hetzner) | Um lugar só | IP de data center; risco à conta | Descartada |

Integração Evo ↔ homelab: **HTTP direto** (Evo chama a aplicação por túnel Cloudflare com token), não via n8n,
porque a Evo precisa da resposta na hora (lista, resultado do envio) e o n8n só acrescentaria um ponto de falha.
O n8n continua sendo a ponte para ferramentas de terceiros (ex.: o webhook do lead).

## 5. Arquitetura

```
                      Evo CRM (Hetzner)                                         Homelab (IP residencial)
 ┌───────────────────────────────────────────────────────┐        HTTPS        ┌──────────────────────────────┐
 │ SocialSelling::FollowerSyncJob (a cada 10 min)        │  Cloudflare Tunnel  │ instagram-gateway (Python)    │
 │   1. Graph API: followers_count (oficial, barato)     │ ──────────────────► │  GET  /status                 │
 │   2. mudou ou passou 6 h? → gateway GET /followers    │   Bearer token      │  GET  /followers              │
 │   3. novos → SocialSellingProspect(origin seguidor)   │                     │  GET  /profiles/:username     │
 │ SocialSelling::Cycle (a cada minuto, já existe)       │                     │  POST /messages               │
 │   triagem → decisão → fila → abertura → follow-up     │                     │ Chromium + perfil persistente │
 │   abertura sem conversa → gateway POST /messages      │ ◄────────────────── │ noVNC (login/2FA por Ricardo, │
 │ Webhook oficial do Instagram (eco da DM enviada,      │                     │  atrás do Cloudflare Access)  │
 │   respostas) → conversa → agente de IA                │                     └──────────────────────────────┘
 │ Tela /social-selling                                  │
 └───────────────────────────────────────────────────────┘
```

### 5.1 instagram-gateway (homelab)

Serviço "burro": executa comandos e informa resultados; não guarda fila, não decide quem abordar, não tem horário.

- **Código:** `evo-crm/services/instagram-gateway/` (monorepo, junto de `vetorial-agente` e `evo-processor-vetorial`).
- **Tecnologia:** Python 3.12, FastAPI, Playwright com Chromium em modo com tela (Xvfb) e perfil persistente em
  disco; x11vnc + noVNC para Ricardo ver/usar o navegador. Serviço systemd no homelab (o homelab não tem Docker;
  instalar Docker não é necessário para isto). *Decisão do construtor, ajustável.*
- **Exposição:** dois hostnames no túnel `cloudflared` que já existe no homelab:
  - API (ex.: `ig-gateway.agenciavetorial.com`): exige `Authorization: Bearer <token>`; recusa todo o resto.
  - Tela remota (ex.: `ig-login.agenciavetorial.com`): noVNC atrás do Cloudflare Access (só o e-mail de Ricardo).
- **Uma ação por vez:** fila interna de 1 (um navegador, uma aba de trabalho). Pedidos concorrentes esperam ou
  recebem `409 ocupado`.
- **Ritmo humano dentro do gateway:** atrasos aleatórios entre ações, digitação caractere a caractere com variação,
  rolagem antes de clicar. Os limites de negócio (quantos por dia) ficam na Evo.
- **Detecção de bloqueio:** se o Instagram mostrar checkpoint/"confirme que é você"/login pedido/limite de ação,
  o gateway para tudo, responde `423 sessao_bloqueada` com o motivo, e só volta depois que Ricardo resolver pela
  tela remota e a sessão for confirmada.

**Contrato (JSON):**

| Rota | Faz | Resposta |
|---|---|---|
| `GET /status` | Estado da sessão sem tocar no Instagram além de 1 checagem leve com cache de 5 min | `{session: ok\|login_necessario\|bloqueada, account: "incon.vendas", ds_user_id, motivo?, busy}` |
| `GET /followers` | Lista completa de seguidores da conta logada (paginada internamente, pela própria página logada) | `{count, followers:[{username, full_name, is_private, profile_pic_url}], read_at}` |
| `GET /profiles/:username` | Perfil para a triagem (inclusive pessoal): bio, link, contagens, privado?, até 9 imagens do grid + foto, legendas | mesmo formato do `business_discovery` usado hoje + `is_private`, imagens como data URL |
| `POST /messages` | `{username, text, idempotency_key}`: abre o Direct, procura a pessoa, digita e envia | `{status: enviado\|nao_enviado\|incerto, thread_id?, motivo?}` |

- `idempotency_key` = id do prospect. O gateway guarda localmente (SQLite) as chaves já enviadas e **nunca envia
  duas vezes a mesma chave**, mesmo que a Evo repita o pedido após um timeout; repete a resposta original.
- `incerto` = clicou em enviar mas não confirmou na tela. A Evo trata como enviado (não reenvia) e sinaliza para
  conferência manual. Melhor perder uma abertura que mandar duas.
- Mensagens com quebra de linha (formato aprovado: uma frase por parágrafo) são digitadas com Shift+Enter.

### 5.2 Evo CRM (cérebro)

**Configuração** (`social_selling_settings.config`, editável na aba Configurações):
`gateway_url`, `follower_sync_enabled`, `follower_sync_minutes` (10), `follower_full_read_hours` (6),
`exclude_usernames` (contas próprias: incon.assessoria etc.), `browser_openings_per_day` (padrão **30**, decidido
por Ricardo em 10/12; editável na tela). O limite geral `max_openings_per_day` (hoje 15) passa a 30. Os intervalos
aleatórios entre aberturas continuam (padrão 3–8 min). Token do gateway em env `SOCIAL_SELLING_GATEWAY_TOKEN` (web + sidekiq), como já é feito com
`SOCIAL_SELLING_GRAPH_TOKEN`.

**Detecção de seguidores — `SocialSelling::FollowerSyncJob`** (Sidekiq cron a cada minuto, roda de fato conforme
`follower_sync_minutes` por caixa):
1. Lê `followers_count` pela Graph API oficial (já há token e `ig_business_id`). Barato e sem risco.
2. **Fila primeiro (regra de Ricardo, 10/12):** enquanto houver prospects na fila (triados para abordar e ainda não
   abordados, ou pendentes de triagem), **não** pede a lista ao gateway; a fila é consumida antes. Com a fila vazia,
   chama o gateway `GET /followers` se o número mudou desde a última leitura **ou** passaram
   `follower_full_read_hours` (pega o caso "um entrou, outro saiu"). A contagem pela Graph API continua a cada
   10 min nos dois casos (oficial, sem risco) e é mostrada na tela ("N seguidores novos aguardando a fila esvaziar").
   Não há leitura periódica com fila cheia (decidido por Ricardo, 10/12).
3. Para cada username ainda inexistente em `social_selling_prospects` daquela caixa (e fora de `exclude_usernames`):
   cria prospect `origin: 'novo_seguidor'`, `status: 'pendente_triagem'`, com nome e `is_private` da lista.
4. **Primeira execução = importação completa:** todos os seguidores atuais entram como `origin: 'seguidor_existente'`
   (nova origem, para separar nos números). Não existe "baseline que não aborda": Ricardo quer abordar a base atual.
5. Guarda em `settings.state.follower_sync`: última contagem, última leitura completa, total conhecido, último erro.
   Homelab inacessível/suspenso → registra e tenta no próximo ciclo; **não pausa** o Social Selling.

**Triagem** (já existe, ajuste): `SocialSelling::Triage` tenta primeiro o `business_discovery` (oficial); se falhar
(perfil pessoal/privado), pede `GET /profiles/:username` ao gateway. Perfil privado sem dados entra com a abordagem
"pergunta direta" já prevista; perfil sem nenhum sinal de marca continua indo para não abordar.
A triagem em massa da importação respeita `TRIAGES_PER_STEP` (3 por minuto) e, para leituras via gateway, no máximo
1 por minuto, para não martelar a conta (136 seguidores ≈ algumas horas, aceitável).

**Fora do ICP → Perdido:** quando a decisão é `nao_abordar`, a Evo cria um **contato** (nome + `social_instagram_user_name`,
sem conversa) e um **card só de contato** no funil Social Selling, direto na etapa **Perdido**, com o motivo da
triagem nas notas. O pipeline já aceita card sem conversa (`pipeline_items.conversation_id` é opcional).
"Abordar mesmo assim" na tela (já existe `force_approach`) reabre a triagem e tira o card de Perdido.

**Abertura** (`SocialSelling::Cycle#open!`, ajuste): hoje, sem conversa/janela → `abordagem_manual`. Passa a ser:
1. Tem conversa com janela aberta → envia pela API oficial (como hoje).
2. Senão, se o gateway está configurado e com sessão ok e o limite `browser_openings_per_day` não estourou →
   `POST /messages`. Antes de enviar, a mesma reserva atômica (`approached_at`) já usada hoje garante abertura única.
3. Senão (gateway fora/bloqueado/limite) → `abordagem_manual` como hoje ("Enviar à mão" com a mensagem pronta).

**Ligar a DM enviada à conversa da Evo:** a hipótese é que a Meta manda ao webhook do canal um **eco**
(`is_echo`) da mensagem enviada pelo app/navegador, e a Evo cria contato (com IGSID) + conversa + mensagem de saída.
Se for assim, `Sender#link` já encontra a conversa pelo username e o agente vê a abertura. Se o eco não vier, a
abertura fica registrada no prospect e é injetada como contexto quando a primeira resposta chegar (a conversa nasce
nesse momento). **Confirmar na fase 0** (seção 7).

**Contato duplicado:** o card de Perdido usa um contato sem IGSID. Se essa pessoa um dia escrever, o canal cria outro
contato com IGSID. `Sender#link` passa a preferir o contato com `contact_inbox` e funde/move o card para ele
(usar o merge de contatos existente na Evo). Detalhe para o construtor.

**Funil** (`SocialSelling::Pipeline`): etapas configuradas como hoje; muda só que `move` aceita prospect sem
conversa (card por contato). Etapas: Novo Lead (abertura enviada), Qualificação (respondeu), Ganho (o agente chamou
`enviar_lead`, ou o desfecho por IA marcou ganho), Perdido (fora do ICP, `desativar_ia`, recusa, sem resposta após os
follow-ups). A fila (triado, ainda não abordado) aparece só na tela Social Selling, não no funil. *Decisão do
construtor; Ricardo pode pedir uma etapa "Na fila".*

**Pausa por bloqueio:** resposta `423 sessao_bloqueada` do gateway → Social Selling pausa só as aberturas pelo
navegador (follow-ups e conversa pela API seguem), notificação a Ricardo (`notify_user_ids`), e a tela mostra o
motivo e o botão "Entrar na conta".

### 5.3 Tela `/social-selling` (front-end)

- **Cartão "Conta conectada"** no topo: sessão (ok / precisa de login / bloqueada + motivo), homelab online, última
  leitura de seguidores, total de seguidores conhecidos, próxima leitura; botões "Entrar na conta" (abre a tela
  remota) e "Ler seguidores agora".
- **Contatos:** filtro por origem (seguidor novo, seguidor existente, lista, manual, teste) e por situação; cada um
  mostra se a abertura saiu pela API, pelo navegador ou à mão.
- **Aba "Perdidos":** quem ficou fora do ICP ou foi perdido depois, com motivo e data; ação "Abordar mesmo assim".
- **Configurações:** campos novos do item 5.2 (endereço do gateway, ligar detecção, intervalo, contas excluídas,
  aberturas por navegador/dia).
- Linha do tempo do prospect ganha eventos: "seguiu a conta", "perfil lido pelo navegador", "abertura enviada pelo
  navegador", "envio incerto, conferir".

## 6. Segurança e privacidade

- Token do gateway só em env (web/sidekiq) e no homelab (`/etc/instagram-gateway/env`, permissão 600). Nunca em log.
- O gateway não expõe cookies nem a tela sem Cloudflare Access.
- Logs do gateway sem conteúdo de mensagem; usernames só onde o comando exige.
- Perfil do navegador (sessão) fica só no homelab; backup não é feito fora dele.

## 7. Fases

0. **Prova no homelab (descartável):** login de Ricardo pela tela remota; ler a lista de seguidores; enviar 1 DM
   para `oricardohenrique_` e verificar se o eco cria a conversa no canal inconvendas da Evo. Resultado decide o
   item "ligar a DM à conversa".
1. **Gateway** com as 4 rotas, idempotência, detecção de bloqueio, systemd, túnel e Access; testes com página falsa.
2. **Evo back-end:** FollowerSyncJob, origem `seguidor_existente`, triagem com perfil do gateway, abertura pelo
   gateway, card de Perdido por contato, pausa por bloqueio; specs.
3. **Evo front-end:** cartão de conexão, aba Perdidos, filtros, configurações; specs.
4. **Implantação e virada:** importação dos ~136 seguidores com aberturas automáticas DESLIGADAS; Ricardo revisa a
   triagem na tela; liga a abertura pelo navegador (até 30/dia).

## 8. Deixado ao construtor

- Seletores e fluxo exato do Direct no navegador; formato interno da leitura de seguidores (endpoint da página
  logada ou rolagem do modal).
- Nomes finais de rotas, colunas e campos de config, mantendo a convenção do módulo.
- Estratégia de testes do gateway (fixtures HTML/HAR) e como simular o eco no spec da Evo.
- Merge de contato duplicado usando o que a Evo já tem.

## 9. Riscos em aberto

- O Instagram pode restringir a conta mesmo com IP residencial e ritmo humano. Mitigação: limite de 30/dia com intervalos aleatórios, pausa
  automática em qualquer checkpoint, follow-ups só pela API oficial.
- Homelab é um ponto único (energia/internet de casa). Mitigação: a Evo cai para "Enviar à mão" sozinha.
- Se a leitura de seguidores pelo navegador falhar de forma recorrente, usar o plano B (serviço pago só de leitura)
  atrás do mesmo contrato `GET /followers`.
