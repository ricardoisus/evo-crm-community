# Social Selling por seguidores: implantação (10/12/2026)

Design: `docs/superpowers/specs/2026-12-10-social-selling-seguidores-design.md` (seção 7, fase 4).
Gateway: `services/instagram-gateway/` (homelab, `ig-gateway.agenciavetorial.com`, tela remota `ig-login.agenciavetorial.com`).

## Imagens em produção (Swarm Hetzner, Portainer)

> Atualizado em 10/12/2026, ~13:30 BRT: CRM em `vetorial-a5ee641` (mosaico das imagens da triagem). Ver a seção
> "Mosaico das imagens da triagem" no fim. A tabela abaixo é o estado da virada inicial.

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
