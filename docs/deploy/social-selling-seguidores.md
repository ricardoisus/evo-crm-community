# Social Selling por seguidores: implantação (10/12/2026)

Design: `docs/superpowers/specs/2026-12-10-social-selling-seguidores-design.md` (seção 7, fase 4).
Gateway: `services/instagram-gateway/` (homelab, `ig-gateway.agenciavetorial.com`, tela remota `ig-login.agenciavetorial.com`).

## Imagens em produção (Swarm Hetzner, Portainer)

> Atualizado em 10/12/2026, ~16:20 BRT: CRM em `vetorial-546b7c9` (etapa 11: trava no envio em partes e novas
> tentativas do lead). Ver a última seção. A tabela abaixo é o estado da virada inicial.

| Stack | Imagem nova | Anterior (rollback) |
|---|---|---|
| `02_evo_crm` (77) e `03_evo_crm_sidekiq` (78) | `ghcr.io/ricardoisus/evo-ai-crm-community:vetorial-217c181@sha256:d49b80d7115a28aca2984e63257fb76c686dd4b066d5b1c6e0c58920908b864c` | `vetorial-9e1cd93@sha256:db580f7243c14b8bfb621cd91fb951ed626a86c28437952899deb98892d30788` |
| `08_evo_frontend` (83) | `ghcr.io/ricardoisus/evo-ai-frontend-community:vetorial-d620c15@sha256:997451591fca718e4600e1c4970c15cc01658964a72a4cf0485d31c62363ccb2` | `vetorial-dab5fbb@sha256:bfd4888377e9b84c9533d9d81a8816659b96f6981df26f0b3afc277a96361c2e` |

- CRM `217c181` = merge do PR evo-ai-crm-community#84 (`548754e`) + correção #85 (conexão do banco devolvida ao pool
  antes de esperar o gateway; sem ela a 1ª leitura de seguidores, ~1 min, falhava com `PQconsumeInput() SSL SYSCALL error`).
  A `vetorial-548754e@sha256:538ec034…` ficou ~10 min no ar e foi substituída.
- Migração `20261210180000_add_follower_sync_to_social_selling_prospects` aplicada pelo web (`RUN_MIGRATIONS=true`).
- Envs novas no compose do web e do sidekiq (ao lado de `SOCIAL_SELLING_GRAPH_TOKEN`): `SOCIAL_SELLING_GATEWAY_URL`
  e `SOCIAL_SELLING_GATEWAY_TOKEN` (= `IG_GATEWAY_TOKEN` de `/etc/instagram-gateway/env` no homelab). Trocar imagem
  sempre substituindo só a linha `image:`: o PUT da stack recria o serviço só com o compose.

## Backup e rollback

Backups em `manager01:/root/evo_crm/backups/social-selling-seguidores-20261210/`:
`<stack>-antes.yml` (estado anterior, sem as envs do gateway) e `<stack>-548754e.yml` (estado intermediário).

Rollback: PUT da stack com o `-antes.yml` (mesmo padrão de `deploy-crm-imagem.py`: netns do Portainer,
`PullImage:true`). A coluna nova da migração não atrapalha a imagem anterior. Para só parar a detecção/abertura, basta
a configuração da caixa (`follower_sync_enabled=false`, `auto_approach=false`) pela API
`/api/v1/social_selling/<inbox_id>`.

## Virada (fase 4)

Caixa inconvendas `5d427990-8338-426f-9fc0-9b4135529c29`: `auto_approach=false` (aberturas automáticas desligadas até
Ricardo revisar a triagem), `follower_sync_enabled=true`, `browser_openings_per_day=30`,
`remote_login_url=https://ig-login.agenciavetorial.com/vnc.html?autoconnect=1&resize=scale`,
`exclude_usernames=[incon.vendas, incon.assessoria, incon.semijoias, oricardohenrique_]`.
Primeira leitura: `importacao_inicial`, 145 seguidores, completa.

## Mosaico das imagens da triagem (10/12/2026, ~13:30 BRT)

Problema: 8 triagens caíram em `erro` com `processor_400_body_too_large` (foto + até 9 posts iam uma a uma, em data URL
do tamanho original, ao `/vetorial/chat` do processor). Correção: evo-ai-crm-community#86 (`3aab85a`) e #87 (`a5ee641`,
números dos quadros em dígitos de bitmap, porque a imagem Alpine não tem fontes e `Vips::Image.text` desenhava caixas).
`SocialSelling::ContactSheet` (libvips, já na imagem) junta tudo num único JPEG de 4 colunas, quadros numerados, teto de
350 KB (~1194x894 px; amostra com 10 imagens reais: ~160–180 KB). Imagem que não decodifica é pulada; o texto ao modelo
diz qual quadro é qual e as legendas dos posts seguem numeradas (`post N`).

| Stack | Imagem nova | Anterior (rollback) |
|---|---|---|
| `02_evo_crm` (77) e `03_evo_crm_sidekiq` (78) | `ghcr.io/ricardoisus/evo-ai-crm-community:vetorial-a5ee641@sha256:cab3b9293d02f78642c18c00ffbf3e88af58177035c2c5b77ebc462b3e0fcd67` | `vetorial-217c181@sha256:d49b80d7115a28aca2984e63257fb76c686dd4b066d5b1c6e0c58920908b864c` |

- Sem migração e sem env nova; só a linha `image:` trocada (envs `SOCIAL_SELLING_*` preservadas).
- Backup: `manager01:/root/evo_crm/backups/social-selling-mosaico-20261210/<stack>-217c181.yml`. Rollback: PUT da stack
  com esse arquivo (ou trocar só a imagem pela `217c181` acima).
- Os 8 prospects em `erro` (nenhum abordado) voltaram para `pendente_triagem` por job Rails descartável e foram
  triados de novo pelo ciclo, com `auto_approach=false`: 7 `triado` (abordar) e 1 `nao_abordar`; `erro` = 0. Mosaicos
  em produção de 130 a 250 KB (10 quadros), inclusive pelo caminho do navegador. Nenhuma DM saiu.

## Conversa existente, histórico do Direct e IA liga/desliga (10/12/2026, ~15:00 BRT)

Problema: Ricardo aborda e faz follow-up à mão pelo app do Instagram. Quando a pessoa respondia, a Evo criava uma
conversa só com a resposta e o agente respondia como se fosse o primeiro contato (caso @thaisoliveira.semijoias). Ela
também continuava na fila do Social Selling, sujeita a receber uma "primeira mensagem".

PRs: evo-crm-community#53 (`e486e27`, gateway), evo-ai-crm-community#88 (`abe41f6`) e #89 (`efa2631`),
evo-ai-frontend-community#46 (`a9825e8`).

- **Gateway** (`services/instagram-gateway`):
  - `GET /threads` lista as conversas do Direct (caixa de entrada + solicitações) sem abrir nenhuma.
  - `GET /threads/{username}?thread_key=&limit=` devolve o histórico de uma conversa. Ele abre a conversa (ela fica
    "vista") sem digitar nada.
  - Contrato completo no README.
  - Reinstalado no homelab: `rsync` para `/root/instagram-gateway-src/` (cópia anterior em
    `/root/instagram-gateway-src.bak-20261210-historico`), depois `install.sh` com o Python 3.12 do uv.
- **Conversa existente:**
  - `SocialSelling::DirectSync` lê a lista a cada 6 h e guarda em `social_selling_direct_threads`. A migração é
    `20261210200000`.
  - Quem está nessa lista, ou já tem mensagens na Evo, vira `conversa_existente` ("Conversa em andamento").
  - Essas pessoas nunca recebem abertura: nem pelo ciclo, nem pelo OpenJob, nem por "Enviar agora", que responde 409.
  - O navegador só abre conversa nova depois de uma leitura completa da lista com menos de 24 h.
- **Histórico antes do agente:**
  - A primeira mensagem de uma conversa sem histórico na Evo fica retida.
  - `SocialSelling::HistoryImportJob` busca o histórico (até 50 mensagens) e grava as que faltam na conversa
    (`source: imported`, `source_id ig_direct:<id>`; nada é enviado).
  - Em seguida acrescenta cada uma à sessão do agente no processor e só então entrega a mensagem.
  - Navegador ocupado ou homelab fora: tenta de novo em 20 s, 60 s e 120 s. Depois disso entrega com uma nota de
    contexto na sessão ("pode haver conversa anterior no Direct; não trate como primeiro contato").
  - Uma retenção esquecida expira em 10 min. O estado fica em `conversations.additional_attributes.social_selling_history`.
- **ARMADILHA corrigida (#89):**
  - O CRM não tem `EVO_AI_PROCESSOR_URL`, então `AgentBots::SessionSyncService` mandava todo evento para
    `localhost:8000` e a conexão era recusada.
  - Agora usa a origem do `outgoing_url` do agente (`http://evo_processor:8000`).
  - Antes disso, mensagens de humanos e de automação nunca chegavam à memória do agente. A sessão também passou a
    levar a transcrição dos áudios.
- **IA liga/desliga por conversa:**
  - O interruptor "Atendimento por IA" do topo da conversa, o mesmo da Vetorial, agora aparece também para agente
    nativo.
  - Desligar põe a etiqueta `ia-desativada` (que está em `ignored_label_ids`) com uma nota privada; religar tira a
    etiqueta.
  - O Social Selling acompanha a mudança: `ia_desativada` volta à situação anterior.
- **Triagem:**
  - Quem espera a vez do navegador não trava mais a fila (antes: "fila vazia").
  - Os tokens de cada triagem ficam em `dossier.tokens`. Medição em 10/12, gpt-5.4-mini, mosaico 1194x894: entrada
    2.573–3.587, saída 264–340. A imagem custa cerca de 1.418 tokens fixos e o texto 1.150–2.170.

| Stack | Imagem nova | Anterior (rollback) |
|---|---|---|
| `02_evo_crm` (77) e `03_evo_crm_sidekiq` (78) | `ghcr.io/ricardoisus/evo-ai-crm-community:vetorial-efa2631@sha256:3c9ba414555e9da6c668509c3c774b83fa1342b19de393d19ca20b1bd7ed8c50` | `vetorial-a5ee641@sha256:cab3b9293d02f78642c18c00ffbf3e88af58177035c2c5b77ebc462b3e0fcd67` |
| `08_evo_frontend` (83) | `ghcr.io/ricardoisus/evo-ai-frontend-community:vetorial-a9825e8@sha256:919c6d07f30ac49f8761f3909ae8adb749f9305c2d6f687bff34584cb9596740` | `vetorial-d620c15@sha256:997451591fca718e4600e1c4970c15cc01658964a72a4cf0485d31c62363ccb2` |

- Backup: `manager01:/root/evo_crm/backups/social-selling-historico-20261210/`.
  - `<stack>-a5ee641.yml` é o estado anterior a tudo.
  - `<stack>-abe41f6.yml` é o intermediário, antes do #89.
  - `08_evo_frontend-d620c15.yml` é a tela anterior.
- Rollback: PUT da stack com o arquivo `-a5ee641`. A tabela nova não atrapalha a imagem anterior.
- Para desligar só a parte nova sem rollback, use a configuração da caixa: `direct_sync_enabled=false` e/ou
  `history_import_enabled=false`.
- Validação (10/12):
  - Primeira leitura: 33 conversas, completa, 20 s.
  - 12 prospects viraram `conversa_existente`: 9 pelo Direct e 3 por mensagens na Evo. A @thaisoliveira.semijoias é
    uma delas.
  - A conversa dela recebeu as 4 mensagens anteriores do Direct (01/12 e 04/12), antes da resposta de 10/12. Elas
    também estão na sessão do agente: tabela `events`, ordem por timestamp.
  - Nenhuma DM saiu. `auto_approach=false` mantido. Nenhum sinal de restrição no Instagram.

## Cadastro do lead pelo agente e ritmo humano (10/12/2026, ~15:30 BRT, etapa 10)

PR evo-ai-crm-community#90 (merge `a1c028f8`).

| Stack | Imagem nova | Anterior (rollback) |
|---|---|---|
| `02_evo_crm` (77) e `03_evo_crm_sidekiq` (78) | `ghcr.io/ricardoisus/evo-ai-crm-community:vetorial-a1c028f@sha256:318f2eb3999361fcce1ed98e24ecd611f61e4a1f978a5f8ee3a51c86893575de` | `vetorial-efa2631@sha256:3c9ba414555e9da6c668509c3c774b83fa1342b19de393d19ca20b1bd7ed8c50` |

- Tela sem mudança (`vetorial-a9825e8`).
- Migração `20261210220000_add_reply_pacing_to_agent_bot_inboxes` (`agent_bot_inboxes.reply_pacing`, padrão `{}`).
- Envs novas no web e no sidekiq, logo depois de `SOCIAL_SELLING_GATEWAY_TOKEN`: `SOCIAL_SELLING_LEAD_WEBHOOK_URL` e
  `SOCIAL_SELLING_LEAD_WEBHOOK_TOKEN` (= `N8N_LEAD_SOCIAL_URL`/`_TOKEN` de `credenciais/Incon/n8n-lead-social.env`).
- Cron novo: `social_selling_lead_watch_job` (a cada minuto, fila `scheduled_jobs`).
- Backup: `manager01:/root/evo_crm/backups/social-selling-lead-ritmo-20261210/<stack>-efa2631-antes.yml`.
  Rollback: PUT da stack com esse arquivo (netns do Portainer, `PullImage:true`). A coluna nova não atrapalha a imagem
  anterior; a ferramenta `enviar_lead` nova passaria a dar 404, então volte também a ferramenta (abaixo).

### Como funciona
- **Cadastro** (`SocialSelling::LeadHandoff`, rota `POST /public/api/v1/agent_bots/social_lead`, `X-API-Key` do
  agente). O agente chama `enviar_lead` assim que recebe o WhatsApp e pede o e-mail. Sem e-mail em **5 min**, o lead vai
  ao n8n assim mesmo (`SocialSelling::LeadJob` agendado + vigia `LeadWatchJob`, sem depender de mensagem nova). Com
  e-mail (pela ferramenta ou escrito na conversa), vai na hora. Falha de rede: novas tentativas em 1 e 3 min; depois,
  nota privada "NÃO chegou ao time comercial" e a IA continua ligada. (Substituído na etapa 11: ver a última seção.)
- **Envio**: `segmento` + `nota` estruturada ("Origem: Instagram Social Selling (@user)" garantida na 1ª linha) ao
  fluxo `xsiNL024qAbZmSei` do n8n da Incon (mesmo caminho do formulário /social, Form2026_020).
- **Depois do envio**: card do funil Social Selling em **Ganho**, IA desligada (etiqueta `ia-desativada` + nota privada
  com o que foi enviado) logo após a despedida do agente ou em até 3 min.
- **E-mail tardio** (até 7 dias): lido da conversa, `acao: atualizar_email` ao mesmo webhook; o n8n acha o contato na
  Clint pelo telefone (`GET /v1/contacts?phone=`) e grava o e-mail (`POST /v1/contacts/{id}`). Sem lead novo.
- **Contas de teste**: `social_selling_settings.config.lead_test_usernames` (hoje `["oricardohenrique_"]`) mandam
  `teste: true`; o n8n responde sem gravar nada na Clint/SDR, e as notas saem com `[TESTE]`.
- **Ritmo humano** (`AgentBots::ReplyPacing` + `AgentBots::PacedReplyJob`, ligado só na caixa inconvendas por
  `agent_bot_inboxes.reply_pacing`): o postback do Bot Runtime quebra a resposta nas linhas `---` do agente (máx. 3
  partes, nunca no meio de frase) e entrega cada parte com `sender_action: typing_on` no Instagram e digitação de
  1500 car/min (mín. 2 s; teto 6 s na 1ª parte, 12 s nas seguintes). Para se alguém da equipe responder no meio.
- **Agrupamento** das mensagens quebradas da pessoa: debounce do Bot Runtime, `message_wait_time` do agente 5 → 20 s
  (reinicia a cada mensagem nova).
- **Meta**: há `typing_on`/`typing_off`/`mark_seen` para enviar; **não há** webhook de "digitando"/"gravando áudio"
  da pessoa (campos do Instagram Login: messages, message_echoes, message_reactions, messaging_handover,
  messaging_optins, messaging_postbacks, messaging_referral, messaging_seen, standby).

### n8n da Incon (`xsiNL024qAbZmSei`)
- Antes: versão `310a243d-d8c0-4857-90a8-0adfe8a02726` (cópia JSON fora do repositório, tem token).
- Depois: `15e16419-e7d0-45b8-9f6b-d8fc83ea2fff` (`versionId == activeVersionId`). Ramo novo "É atualização de
  e-mail?" antes do mapeamento do formulário; credencial nova `Clint API (Incon) - api-token` (httpHeaderAuth).
- Rollback: restaurar a versão `310a243d…` no histórico do fluxo (ou PUT da cópia) e publicar.

### Agente (core-service)
- Prompt v4 e ferramenta nova: `Incon/implementacao/instagram/prompt-agente-instagram-v4.md` (antes/depois e rollback).
- `message_wait_time` 5 → 20. `auto_approach=false` mantido.

### Validação (10/12, conta de teste `oricardohenrique_`)
- Ferramenta → `aguardando_email` às 15:34; sem e-mail, enviado ao n8n às 15:40 com `teste: true` (Form2026_020,
  segmento Semijoias, nota com Origem). Card em Ganho, etiqueta `ia-desativada` e nota `[TESTE]`. Depois a conversa de
  teste voltou ao estado anterior.
- Ritmo: 2 partes entregues no Direct da conta de teste com `typing_on` aceito pela Meta (200), 2 s cada.
- n8n: lead de teste (não envia), `atualizar_email` em teste (acha o contato de teste da Clint, não grava),
  telefone inexistente (404 `contato_nao_encontrado`), dados inválidos (422) e uma gravação real sem mudança (mesmo
  e-mail no contato de teste).

### ARMADILHA aberta: TLS dos containers do Swarm para `n8n.incondigital.com.br`
- De dentro dos containers (CRM no worker01/worker03, processor no worker02) o TCP conecta, mas o handshake TLS com
  `153.52.255.56` trava na maioria das tentativas (`Net::OpenTimeout`). Do host dos mesmos nós, `curl` funciona 8/8.
- Provável causa: MTU. `docker_gwbridge` tem MTU 1450 e a interface do container 1500; o container anuncia MSS 1460,
  e os pacotes grandes do certificado não passam (o servidor não reage ao PMTUD). Graph/Clint não sofrem.
- No teste, a 1ª tentativa caiu por isso e a nova tentativa de 1 min passou. Afeta também a ferramenta antiga
  (processor → n8n).
- Correção sugerida (precisa de aprovação, é mudança no host): `iptables -t mangle -A FORWARD -p tcp --tcp-flags
  SYN,RST SYN -j TCPMSS --clamp-mss-to-pmtu` nos nós, ou MTU 1450 coerente nas redes do Docker.

## Trava no envio em partes e novas tentativas do lead (10/12/2026, ~16:20 BRT, etapa 11)

PR evo-ai-crm-community#91 (merge `546b7c9e`).

| Stack | Imagem nova | Anterior (rollback) |
|---|---|---|
| `02_evo_crm` (77) e `03_evo_crm_sidekiq` (78) | `ghcr.io/ricardoisus/evo-ai-crm-community:vetorial-546b7c9@sha256:e9aacade5448dc0bcfea5f2865cd0276184ba23f3cf94528c5c20c6f36cb7391` | `vetorial-a1c028f@sha256:318f2eb3999361fcce1ed98e24ecd611f61e4a1f978a5f8ee3a51c86893575de` |

- Só a imagem mudou. Envs, migrações, tela, n8n e agente ficaram iguais.
- Backup: `manager01:/root/evo_crm/backups/social-selling-trava-20261210/<stack>-a1c028f-antes.yml`. Rollback: PUT da
  stack com esse arquivo (netns do Portainer, `PullImage:true`).

### Trava do envio em partes (`AgentBots::PacedReplyJob`)
- Problema: no teste da etapa 10, uma parte saiu duas vezes no Direct. Duas execuções da mesma parte viam "não enviada"
  durante o "digitando" e as duas criavam a mensagem.
- Agora cada parte pega uma trava no Redis antes do "digitando": `agent_bots:paced_reply:<conversa>:<chave>:<índice>`,
  SET NX com prazo de 120 s. Depois confere de novo, já com a trava, se a parte saiu (`content_attributes.paced_reply_key`).
- Uma execução concorrente não envia. Ela volta à fila em 30 s só para conferir e envia apenas se a primeira caiu sem
  criar a mensagem. A trava é solta em `ensure`.
- A busca de "já enviado" exige aspas depois do índice, para `k:1` não casar com `k:10`.

### Novas tentativas do lead ao n8n (`SocialSelling::LeadWebhook` / `LeadHandoff`)
- Calendário: o lead e a atualização tardia do e-mail tentam de novo em 1, 2, 4, 8 e 15 min, ou seja, 6 tentativas em
  cerca de 30 min. A vigia de 1 min também dispara a tentativa vencida, se o job se perder.
- Só depois de esgotar entra a nota privada "NÃO chegou ao time comercial (erro …, depois de 6 tentativas em 30 min)".
  A IA continua ligada.
- **Sem lead duplicado.** O fluxo `xsiNL024qAbZmSei` não deduplica (nem pelo `conversation_id`), então a repetição só
  acontece quando é certo que a requisição não saiu. O envio usa Net::HTTP em duas fases:
  - Falha em `start` (abrir a conexão ou o TLS, que é o travamento visto no Swarm, `open_timeout` de 15 s) ou resposta
    429/502/503 (recusado antes de processar): **repete**.
  - Falha depois de a requisição sair (`ReadTimeout`, conexão caída, 500/504): **não repete**. O estado fica
    `erro` com `uncertain: true`, e a nota pede: "pode ter chegado. Confira na Clint antes de enviar à mão."
  - Leitura em 40 s, acima dos 30 s que o n8n espera pelo webhook do /social.
- Gravar o e-mail no contato é idempotente, então a atualização tardia repete em qualquer falha. As exceções são as
  definitivas (`dados_invalidos`, `varios_contatos`).
- Para também repetir os casos incertos, seria preciso deduplicar no n8n (por exemplo, pelo `conversation_id` nos dados
  estáticos do fluxo, antes de "Gerar lead"). Isso não foi feito.

### Validação (10/12, sem clientes)
- Specs `spec/services/social_selling` + `spec/services/agent_bots`: 181 exemplos, 0 falhas. Os specs novos da
  concorrência, da falha no meio e de `k:1`/`k:10` falhavam antes da correção.
- Produção, dentro do container do Sidekiq, 5 chamadas ao webhook com `teste: true` (o n8n não envia à Clint):
  - 1ª: `http_200`.
  - 4 seguintes: `open_timeout` em 15 s, classificadas como `retryable` (TLS travado). Prova de que o caso real cai
    no caminho que repete.
- Duas execuções simultâneas da mesma parte na conversa de teste `oricardohenrique_`: 1 mensagem criada, entregue uma
  vez no Direct.
- `auto_approach=false` mantido. Nenhuma DM a clientes. `/health/live` 200, `UpdateStatus` completed nas duas stacks.

