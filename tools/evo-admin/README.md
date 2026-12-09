# evo-admin — configurar o Evo por código (sem digitar chaves na tela)

CLI de uma só arquivo (`evo_admin.py`, Python 3 padrão) sobre a API que a própria tela do Evo usa
(`https://evo-api.agenciavetorial.com/api/v1`). Serve para agentes de IA e scripts.
**Nunca imprime segredos**: o valor de uma chave sai do `.env` direto para o HTTPS da API.

## Autenticação
Token de acesso pessoal do Evo (`api_access_token`), lido de `EVO_API_ACCESS_TOKEN` no ambiente ou de
`/Users/ricardohenrique/Private/credenciais/Evo/evo.env`. (`EVO_API_BEARER` aceita um JWT de sessão, que expira.)
Token atual: `agentes-ia-evo-admin` (criado em 09/12/2026 em Configurações → Tokens de Acesso), com escopos de
leitura/criação/edição de agentes, chaves de IA, ferramentas, canais, bots e etiquetas, **sem exclusão**.
Para refazer: criar outro token com esses escopos (`POST /api/v1/access_tokens` no auth, ou a tela) e guardar
no `.env` acima (modo 600). Confira o nome, sem valor: `python3 /Users/ricardohenrique/Private/private_env.py check credenciais/Evo/evo.env`.

```bash
python3 tools/evo-admin/evo_admin.py whoami
```

## Receitas
```bash
E=tools/evo-admin/evo_admin.py

# 1) Chave de modelo (valor lido do .env; não aparece em tela, log ou resposta)
python3 $E keys-upsert --name "OpenAI Incon" --provider openai \
  --env-file /Users/ricardohenrique/Private/credenciais/Incon/openai.env --var TOKEN_OPENAI_INCON
python3 $E keys-list

# 2) Modelos que a chave enxerga (a lista vem do provedor; use --search para achar gpt-6-luna)
python3 $E models --key "OpenAI Incon" --search gpt-6

# 3) Criar/atualizar agente nativo (JSON: name, description, instruction, config...) e trocar modelo/chave
python3 $E agents-apply --file agente.json --prompt-file prompt.md --model openai/gpt-6-luna --key "OpenAI Incon"
python3 $E agents-get "incon___instagram_social_selling"      # chaves ocultas na saída

# 4) Ligar o agente a um canal
python3 $E bots-ensure --agent "incon___instagram_social_selling"       # bot do CRM (provedor evo_ai)
python3 $E inboxes
python3 $E channels-attach --inbox inconvendas --bot "incon___instagram_social_selling" \
  --statuses pending            # quem ele atende: status; --only-labels A B (só com etiqueta); --ignore-labels C
python3 $E channels-show --inbox inconvendas

# 5) Ferramenta de webhook para o agente (o modelo só preenche o que a pessoa informou)
python3 $E tools-webhook --name enviar_lead --target-url "$URL_N8N" \
  --description "Envia o lead ao time comercial quando a pessoa informar WhatsApp ou e-mail." \
  --field "nome:Nome informado" --field "instagram:@ do Instagram" --field "whatsapp:WhatsApp informado" \
  --field "email:E-mail informado" --field "resumo:Resumo curto da conversa" \
  --with-conversation-id --attach-to "incon___instagram_social_selling"
```
Restringir/liberar contatos em canal: use etiquetas (`--only-labels`/`--ignore-labels`) e status; a conversa
só é atendida pelo agente se passar nesses filtros.

## Webhook: como funciona
`tools-webhook` cria uma ferramenta HTTP (POST, JSON) do Evo e a liga ao agente (`config.custom_tool_ids`).
O corpo leva só campos que o modelo preencheu (vazios não são enviados) mais `conversation_id`, preenchido
pelo sistema a partir da sessão. Parâmetros com `"source": "conversation_id" | "agent_id" | "constant"` não
aparecem para o modelo. Isso depende da imagem do processor com a correção em `services/evo-processor-vetorial`
(a imagem oficial ignora os parâmetros da ferramenta — o modelo nunca os via).

## Imagem do processor (correção das ferramentas HTTP)
```bash
docker buildx build --platform linux/amd64 --build-arg VCS_REF=$(git rev-parse --short HEAD) \
  -t ghcr.io/ricardoisus/evo-crm-community/evo-processor-vetorial:vetorial-<sha7> --push services/evo-processor-vetorial
```
Deploy: `python3 services/evo-processor-vetorial/deploy-processor-imagem.py <imagem@digest> [--dry-run]` (Portainer pelo
netns, backup do compose em `manager01:/root/evo_crm/backups/processor-<data>/`).
**Em produção desde 09/12/2026:** `ghcr.io/ricardoisus/evo-crm-community/evo-processor-vetorial@sha256:47a4b5b4…2aba`
(commit 140eb9e; backup `processor-20261209-195104`). **Rollback:** rodar o script com
`evoapicloud/evo-ai-processor-community@sha256:75b090e811b23afac0846dbd739824272f1543a9d3cc756af9e411adcf846e48`.
Sem migrações: a camada troca `custom_tools.py` e acrescenta a rota de transcrição por agente.

## Transcrição de áudio por canal
Liga por vínculo canal↔agente nativo, nunca global. Requer CRM com a coluna
`agent_bot_inboxes.audio_transcription_enabled` e o processor com a rota `/vetorial/transcribe`.
Ativar/desativar (padrão: desligado):
```bash
python3 tools/evo-admin/transcricao_canal.py <inbox_id> <agent_bot_id> true    # false para desligar
```
O script reenvia status/etiquetas atuais do vínculo: o `set_agent_bot` redefine `allowed_conversation_statuses`
para `['pending']` se a chave faltar no `agent_bot_config` (aconteceu em 09/12/2026, corrigido na hora).
Deploy do processor: `services/evo-processor-vetorial/deploy-processor-imagem.py <imagem@digest> <pasta-backup>`.
ATENÇÃO: o PUT da stack recria o serviço só com o compose; variável posta direto no serviço (`docker service update
--env-add`) se perde. `EVO_AUTH_BASE_URL` está no compose desde 09/12/2026 (sem ela o processor responde 503 a todo A2A).
Usa a chave cadastrada no próprio agente (OpenAI); agente sem chave própria → sem transcrição, mensagem segue como antes.

## Testes
```bash
python3 -m unittest tools/evo-admin/test_evo_admin.py
# processor (dentro da imagem base): ver services/evo-processor-vetorial/README.md
```
