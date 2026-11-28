# Observação do tracking nativo da CRA no Portainer

O n8n continua como único emissor de produção. O [runbook do Rails](https://github.com/ricardoisus/evo-ai-crm-community/blob/cf9291563fbd65d340e856d224f9bdc13d400a82/docs/whatsapp-tracking-cra.md) descreve as regras, os importadores e o contrato da observação.

| Stacks do Portainer | Revisão integrada | Tag GHCR |
| --- | --- | --- |
| `02_evo_crm` e `03_evo_crm_sidekiq` | [Rails PR 49](https://github.com/ricardoisus/evo-ai-crm-community/pull/49) | `ghcr.io/ricardoisus/evo-ai-crm-community:vetorial-cf92915@sha256:74f6a88a7348f4a9b9c95bda35082363a609ed4389d18586521b3d38463567f2` |
| `08_evo_frontend` | [Frontend PR 33](https://github.com/ricardoisus/evo-ai-frontend-community/pull/33) | `ghcr.io/ricardoisus/evo-ai-frontend-community:vetorial-f94aabb@sha256:fab62737479078a9acf431e7d4ee05ad2a8810754af738623ec36a1b12e21903` |

Não use as imagens `vetorial-d6dcf6c` e `vetorial-b4fb10e`: com elas a observação não registra as mensagens da caixa.

As três stacks são gerenciadas no Portainer. Aplique as mudanças sobre o compose retornado pela API de cada stack; o `docker-compose.swarm.yaml` da raiz é um modelo de instalação. Use manifestos GHCR `linux/amd64` fixados por digest. Antes do deploy, salve o compose, as variáveis da stack e o digest em execução em backup restrito e confirme que nenhuma stack mudou desde a leitura usada para preparar a atualização.

## Backup, migrations e imagens

1. Escolha um horário de pouco movimento: as chaves estrangeiras para `messages`, `inboxes` e `lead_acquisition_scope_events` pedem um bloqueio breve.
2. Faça o backup do banco do CRM no primário do Postgres, em formato `pg_dump -Fc`, para uma pasta restrita fora do Git. Confira que o comando terminou com sucesso, que o arquivo não está vazio e que `pg_restore --list` o lê. Sem essa conferência, pare.
3. Confirme que estas nove versões ainda não estão em `schema_migrations`: `20261127120000`, `20261127121000`, `20261127122000`, `20261127123000`, `20261127124000`, `20261127125000`, `20261127130000`, `20261128120000` e `20261128130000`.
4. Atualize **somente o web**. Ele está com `RUN_MIGRATIONS=true` e roda `db:prepare` sozinho no boot; não há passo manual de migration. Espere o serviço ficar saudável e confira as nove versões.
5. Só então atualize o Sidekiq (`RUN_MIGRATIONS=false`) para o mesmo digest. Um Sidekiq novo antes das migrations aceita as mensagens, mas perde a observação delas.
6. Com Rails e Sidekiq saudáveis, atualize o frontend. A tela nova depende da API nova, por isso vem por último. Preserve comandos, redes, rotas, políticas de atualização, configurações e as demais imagens.

## Variáveis

Carregue as credenciais com as referências do runbook do Rails, usando o cofre. Valores e ID da caixa ficam fora do Git.

| Variável | Web | Sidekiq |
| --- | --- | --- |
| `WHATSAPP_TRACKING_CRA_DEDUP_SECRET` e credenciais Meta dos dois datasets | sim | sim |
| `WHATSAPP_TRACKING_CRA_SITE_TOKEN` | sim | não |
| `WHATSAPP_TRACKING_CRA_AD_READ_TOKEN` | não | sim |
| `CRA_ACQUISITION_ENABLED=true` (conferir o valor atual; sem ele as mensagens chegam sem origem) | sim | sim |
| `WHATSAPP_TRACKING_OBSERVE_INBOX_IDS` com somente a caixa CRA | sim | sim |
| `WHATSAPP_TRACKING_DELIVERY_ENABLED=false` | sim | sim |
| `WHATSAPP_TRACKING_DELIVERY_INBOX_IDS` e `WHATSAPP_TRACKING_CRA_PRODUCTION_OWNER_INBOX_ID` vazias | sim | sim |
| `WHATSAPP_TRACKING_CRA_SITE_ENABLED=true` e `WHATSAPP_TRACKING_CRA_SITE_MODE=observe` | sim | não |

Defina `WHATSAPP_TRACKING_OBSERVE_INBOX_IDS` somente depois de configurar as regras (seção seguinte).

## Como executar as tarefas

Os serviços Rails não permitem entrar no container. Cada tarefa roda num serviço Swarm descartável, com a mesma imagem por digest, as mesmas variáveis, secrets e rede do web, `RUN_MIGRATIONS=false`, entrypoint vazio e `--restart-condition none`. Leia a saída com `docker service logs` e remova o serviço ao terminar.

Os importadores leem a entrada padrão, que um serviço Swarm não recebe. Entregue o JSON como Docker secret temporário, compactado:

```sh
gzip -c snapshot.json | docker secret create cra-site-snapshot -
```

No serviço descartável, monte com `--secret source=cra-site-snapshot,target=snapshot.gz` e use como comando:

```sh
sh -c 'gunzip -c /run/secrets/snapshot.gz | bundle exec rake whatsapp_tracking:import_cra_website'
```

Remova o serviço, depois o secret (`docker secret rm cra-site-snapshot`) e o arquivo de origem. Um secret aceita até 500 KB; se o arquivo compactado passar disso, pare e redefina o mecanismo. Não coloque o snapshot em variável de ambiente nem em log.

## Configuração e observação

1. **Chave de visitante.** Com um identificador sintético (`a1` repetido 24 vezes), compare o resultado de `cra.key(...)` no banco legado com `WhatsappTracking::CraSiteIntake.new(secret: ENV.fetch('WHATSAPP_TRACKING_CRA_DEDUP_SECRET')).visitor_key('a1' * 24)` no serviço descartável. Compare os dois sem registrar a chave de deduplicação. Se divergirem, não importe o estado do site e reporte.
2. **Regras.** Rode `bundle exec rake whatsapp_tracking:configure_cra` com `WHATSAPP_TRACKING_CRA_INBOX_ID`. Sem `WHATSAPP_TRACKING_COMMIT_CONFIGURATION=true` a execução é um ensaio. Confirme a caixa anexada, a regra ativa da CRA e a etapa Pré-Qualificado; repita com o commit e confira os dois destinos e as seis regras publicadas.
3. **Estado do site.** Exporte pelo [SQL somente leitura](https://github.com/ricardoisus/evo-ai-crm-community/blob/cf9291563fbd65d340e856d224f9bdc13d400a82/docs/whatsapp-tracking/cra-website.sql) e importe pelo mecanismo acima. Confira as contagens no ensaio, aplique com `WHATSAPP_TRACKING_COMMIT_WEBSITE=true` e descarte o snapshot.
4. **Ligue a observação** com as variáveis da tabela.
5. **Endpoint do site.** Valide com entrada sintética, incluindo revogação. Em `observe`, eventos de site e revogações são gravados, mas `crm_intake` responde 202 **sem gravar nada**: este endpoint nunca pode virar o destino principal nesse modo.
6. **Meta Test Events.** A observação não envia conversões, e uma regra em modo de observação também não. Para validar a CAPI, rode uma única vez, num serviço descartável que receba também `WHATSAPP_TRACKING_META_TEST_CODE`, este script sintético com `bin/rails runner`:

   ```ruby
   code = ENV.fetch('WHATSAPP_TRACKING_META_TEST_CODE')
   abort 'código de teste vazio' if code.strip.empty?
   event = WhatsappTracking::MetaEvent.new(
     event_name: 'Lead', event_id: SecureRandom.hex(32), occurred_at: Time.current,
     attribution: { action_source: 'chat', ads_consent: true, phone: '+5511999999999' }
   ).to_h
   client = WhatsappTracking::MetaClient.new(
     dataset_id: WhatsappTracking::CraConversion::WEBSITE_DATASET,
     token: ENV.fetch('WHATSAPP_TRACKING_META_CRA_SITE_TOKEN')
   )
   puts client.deliver(event, test_code: code).to_json
   ```

   Espere `accepted` e confira o evento na aba Test Events. O dataset de mensagens exige um identificador de clique real e não é testado com dado sintético.
7. **Saúde e isolamento.** Confira os três serviços, que a Vetorial não gera registros, que não há envios de produção do Evo e que o log não traz `event_capture_failed` nem `ad_capture_failed`.

## Origem "site" durante a observação

O destino da borda não muda neste rollout e continua só no legado. Por isso o Evo recebe apenas a foto importada no passo 3: eventos de site e revogações posteriores não chegam. Enquanto não houver um espelho autorizado, a origem **site fica fora da comparação**. Mensagens de visitantes novos não são reconhecidas, e um lead de site pode aparecer como `chat` (chat sem clique registrado). Criar o espelho exige mudança na borda ou no fluxo legado e depende de decisão separada. Antes da virada, o estado precisa ser exportado e importado de novo.

## Comparação com o legado

A aba Histórico mostra ID do evento, origem, regra, etapa e horário. Para comparar em lote, use esta consulta somente leitura no banco do CRM, informando `inbox` e `since` por `psql -v`:

```sql
BEGIN READ ONLY;
SELECT d.event_id, d.event->>'event_name' AS evento,
       CASE d.event->>'action_source' WHEN 'business_messaging' THEN 'ctwa' ELSE d.event->>'action_source' END AS origem,
       d.dataset_id AS destino, to_timestamp((d.event->>'event_time')::bigint) AS horario_evento,
       s.name AS estagio, d.rule_name AS regra, d.created_at AS registrado_em
FROM whatsapp_tracking_deliveries d
LEFT JOIN pipeline_stages s ON s.id = d.stage_id
WHERE d.mode = 'observation' AND d.inbox_id = :'inbox' AND d.created_at >= :'since'
ORDER BY d.created_at;
ROLLBACK;
```

Compare com o legado por ID de evento, origem, nome, destino, horário e estágio. Registre as origens ainda sem amostra. Preserve o destino atual da borda e os consumidores e agendas do n8n. A virada e o uso de leads reais para teste dependem de autorização separada.

A virada também depende de um PR próprio de manutenção e da conferência de paridade com o legado.

## Recuo

Limpe `WHATSAPP_TRACKING_OBSERVE_INBOX_IDS` no web e no Sidekiq e desligue `WHATSAPP_TRACKING_CRA_SITE_ENABLED`. Se necessário, restaure imagens e configurações pelo backup do Portainer; as migrations são aditivas e as imagens anteriores convivem com elas. Preserve o banco e os registros para análise.
