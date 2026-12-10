# Social Selling por seguidores: implantação (10/12/2026)

Design: `docs/superpowers/specs/2026-12-10-social-selling-seguidores-design.md` (seção 7, fase 4).
Gateway: `services/instagram-gateway/` (homelab, `ig-gateway.agenciavetorial.com`, tela remota `ig-login.agenciavetorial.com`).

## Imagens em produção (Swarm Hetzner, Portainer)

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
