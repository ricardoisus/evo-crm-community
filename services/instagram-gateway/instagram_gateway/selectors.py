"""Seletores, rótulos e endpoints do Instagram web — TUDO o que depende da página real fica aqui.

AJUSTAR NA FASE 0: nada neste arquivo foi conferido contra o Instagram de verdade. Foi escrito a partir do que se
conhece do instagram.com (dez/2026) e coberto nos testes só contra páginas falsas locais
(tests/fixtures/site). Na fase 0, com a sessão de Ricardo aberta pela tela remota, conferir cada item com o
DevTools e corrigir aqui; o resto do código não precisa mudar.

Listas = alternativas tentadas em ordem (conta em pt-BR primeiro, inglês como reserva).
"""
from __future__ import annotations

# ---- Endpoints internos usados pela própria página logada (mesmos cookies e cabeçalhos do web) ----------------
# AJUSTAR NA FASE 0: conferir no DevTools > Network ao abrir "seguidores" e um perfil.
WEB_APP_ID = "936619743392459"  # cabeçalho X-IG-App-ID do instagram.com
API_FOLLOWERS = "/api/v1/friendships/{user_id}/followers/?count={count}&search_surface=follow_list_page"
FOLLOWERS_PAGE_SIZE = 25
API_PROFILE = "/api/v1/users/web_profile_info/?username={username}"
API_USER_INFO = "/api/v1/users/{user_id}/info/"

# ---- Cookies da sessão --------------------------------------------------------------------------------------------
COOKIE_USER_ID = "ds_user_id"
COOKIE_SESSION = "sessionid"
COOKIE_CSRF = "csrftoken"

# ---- Páginas ---------------------------------------------------------------------------------------------------------
HOME_PATH = "/"
INBOX_PATH = "/direct/inbox/"
PROFILE_PATH = "/{username}/"
THREAD_URL_RE = r"/direct/t/([^/?#]+)"

# ---- Bloqueio / checkpoint --------------------------------------------------------------------------------------
# Trechos de URL que significam checkpoint ("confirme que é você", verificação, suspensão).
CHECKPOINT_URL_PARTS = ("/challenge", "/checkpoint", "/accounts/suspended", "/auth_platform", "/accounts/disabled")
LOGIN_URL_PARTS = ("/accounts/login",)
# Formulário de login visível = sessão caiu.
LOGIN_FORM = 'input[name="username"]'
# Só procuramos textos de bloqueio dentro de diálogos/alertas, nunca no corpo (uma DM pode conter a frase).
BLOCK_SCOPE = '[role="dialog"], [role="alertdialog"]'
BLOCK_TEXTS = {
    "limite_de_acao": (
        "tente novamente mais tarde", "try again later", "restringimos determinadas atividades",
        "we restrict certain activity", "ação bloqueada", "action blocked", "aguarde alguns minutos",
        "please wait a few minutes",
    ),
    "checkpoint": (
        "confirme que é você", "confirm it's you", "confirm that it's you", "atividade suspeita",
        "suspicious activity", "verifique sua identidade", "verify your identity",
    ),
}
# Respostas JSON da API interna (campo "message" / "error_type").
API_BLOCK_MESSAGES = {
    "checkpoint_required": "checkpoint",
    "challenge_required": "checkpoint",
    "login_required": "login_necessario",
    "feedback_required": "limite_de_acao",
    "rate_limit_error": "limite_de_acao",
    "please wait a few minutes before you try again.": "limite_de_acao",
}

# ---- Direct: nova conversa ----------------------------------------------------------------------------------------
NEW_MESSAGE_BUTTON = (
    'svg[aria-label="Nova mensagem"]',
    'svg[aria-label="New message"]',
    '[role="button"]:has-text("Enviar mensagem")',
    '[role="button"]:has-text("Send message")',
)
SEARCH_INPUT = (
    'input[name="queryBox"]',
    'input[placeholder="Pesquisar..."]',
    'input[placeholder="Search..."]',
)
DIALOG = '[role="dialog"]'
# O resultado é localizado pelo username com texto exato dentro do diálogo (ver PlaywrightBrowser._pick_result).
CHAT_BUTTON = (
    '[role="dialog"] [role="button"]:text-is("Bate-papo")',
    '[role="dialog"] [role="button"]:text-is("Conversar")',
    '[role="dialog"] [role="button"]:text-is("Chat")',
    '[role="dialog"] [role="button"]:text-is("Avançar")',
    '[role="dialog"] [role="button"]:text-is("Next")',
)

# ---- Direct: conversa aberta --------------------------------------------------------------------------------------
COMPOSER = (
    'div[role="textbox"][contenteditable="true"][aria-label="Mensagem"]',
    'div[role="textbox"][contenteditable="true"][aria-label="Message"]',
    'div[role="textbox"][contenteditable="true"]',
)
# Elementos onde as mensagens enviadas aparecem. A confirmação procura o trecho final da mensagem fora do campo.
SENT_BUBBLE = 'div[role="row"], div[role="gridcell"]'
SEND_FAILURE_TEXTS = ("não foi possível enviar", "failed to send", "couldn't send", "não enviada")
SEND_CONFIRM_TIMEOUT_S = 15.0
