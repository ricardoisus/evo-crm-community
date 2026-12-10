# Imagem do processor dos agentes nativos com as correções da Vetorial.
# Camada fina sobre a imagem oficial:
#  - substitui custom_tools.py (ferramentas HTTP com parâmetros reais);
#  - acrescenta a rota de transcrição de áudio com a chave do próprio agente
#    (POST /api/v1/a2a/{agent_id}/vetorial/transcribe), registrada no fim do main.py;
#  - acrescenta a chamada de modelo com a chave do próprio agente
#    (POST /api/v1/a2a/{agent_id}/vetorial/chat), usada pelo Social Selling do CRM.
# Base: digest em produção em 09/12/2026 (o arquivo original é idêntico ao do submódulo 5769ec6).
ARG BASE=evoapicloud/evo-ai-processor-community@sha256:75b090e811b23afac0846dbd739824272f1543a9d3cc756af9e411adcf846e48
FROM ${BASE}
ARG VCS_REF=dev
LABEL org.opencontainers.image.revision=${VCS_REF} \
      org.opencontainers.image.description="evo-ai-processor + ferramentas HTTP com parametros reais + transcricao e chat por agente (Vetorial)"
COPY custom_tools.py /app/src/services/adk/custom_tools.py
COPY vetorial_transcription_routes.py /app/src/api/vetorial_transcription_routes.py
COPY vetorial_chat_routes.py /app/src/api/vetorial_chat_routes.py
RUN grep -q "^app = FastAPI" /app/src/main.py && grep -q "^API_PREFIX = " /app/src/main.py \
 && printf '\n\n# Vetorial: transcrição de áudio com a chave do próprio agente\nimport src.api.vetorial_transcription_routes as _vetorial_transcription_routes  # noqa: E402\napp.include_router(_vetorial_transcription_routes.router, prefix=API_PREFIX)\n' >> /app/src/main.py
RUN printf '\n# Vetorial: chamada de modelo com a chave do próprio agente (Social Selling do CRM)\nimport src.api.vetorial_chat_routes as _vetorial_chat_routes  # noqa: E402\napp.include_router(_vetorial_chat_routes.router, prefix=API_PREFIX)\n' >> /app/src/main.py
