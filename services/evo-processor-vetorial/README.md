# evo-processor-vetorial

Camada sobre `evoapicloud/evo-ai-processor-community` (agentes nativos do Evo).

## 1. Ferramentas HTTP (`custom_tools.py`)
Substitui `src/services/adk/custom_tools.py`:

- a ferramenta HTTP passa a declarar ao modelo cada parâmetro (`body_params`/`path_params`); antes o ADK
  ignorava `**kwargs` e o modelo nunca via os campos;
- parâmetros opcionais vazios não são enviados (o corpo leva só o que foi obtido);
- `body_params` com `"source": "conversation_id" | "agent_id" | "constant"` são preenchidos pelo sistema
  (o modelo não os vê): é assim que o webhook do lead leva o id da conversa.

## 2. Transcrição de áudio por agente (`vetorial_transcription_routes.py`)
Rota `POST /api/v1/a2a/{agent_id}/vetorial/transcribe` (multipart `file`, `language` opcional), registrada
no fim do `main.py` pelo Dockerfile. Autentica pelo `X-API-Key` do próprio agente (o mesmo do A2A) e
transcreve com a **chave cadastrada no agente** (`api_key_id`, provedor OpenAI). Agente sem chave própria
ou de outro provedor → 422; nenhuma chave global é usada.

- Modelo: `VETORIAL_TRANSCRIPTION_MODEL` (padrão `gpt-4o-mini-transcribe`); URL: `VETORIAL_TRANSCRIPTION_BASE_URL`.
- Quem chama: o CRM (`AgentBots::TranscribeAudioAndDispatchJob`), só nos canais cujo vínculo com o agente
  tem `audio_transcription_enabled` (evo-ai-crm-community). Sem a opção ligada, a rota nunca é chamada.

## 3. Chamada de modelo por agente (`vetorial_chat_routes.py`)
Rota `POST /api/v1/a2a/{agent_id}/vetorial/chat` (JSON: `model`, `messages`, `response_format`?,
`max_completion_tokens`?, `reasoning_effort`?). Mesma autenticação e mesma regra de chave da transcrição: só a
chave OpenAI cadastrada no agente; sem ela → 422. Repassa só esses campos (sem ferramentas nem streaming) para
`<VETORIAL_CHAT_BASE_URL>/chat/completions` e devolve o JSON da OpenAI.

- Quem chama: o Social Selling do CRM (`SocialSelling::Llm`: triagem do perfil, mensagem de abertura e
  desfecho da conversa), com a chave do agente vinculado à caixa do Instagram.

## Testes (dentro da imagem)
```bash
docker buildx build --platform linux/amd64 --load -t evo-processor-vetorial:teste services/evo-processor-vetorial
K=$(python3 -c 'import base64,os;print(base64.urlsafe_b64encode(os.urandom(32)).decode())')
for t in test_custom_tools_patch.py test_transcription_route.py test_chat_route.py; do
  docker run --rm --platform linux/amd64 -v $PWD/services/evo-processor-vetorial/tests:/app/tests_vetorial -w /app \
    -e ENCRYPTION_KEY=$K -e POSTGRES_CONNECTION_STRING=postgresql://u:p@127.0.0.1:5999/x \
    --entrypoint python evo-processor-vetorial:teste tests_vetorial/$t; done
```
Build/deploy: `tools/evo-admin/README.md`, seção "Imagem do processor".
