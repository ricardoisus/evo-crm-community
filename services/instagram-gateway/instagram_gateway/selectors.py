"""Seletores, rótulos e formatos do Instagram web — TUDO o que depende da página real fica aqui.

Conferido na fase 0 (10/12/2026) contra o instagram.com real, logado no @incon.vendas pela tela remota do homelab.
O gateway NÃO fabrica chamadas à API interna (um fetch montado à mão levou 429 e 404 "not-logged-in"): ele navega
como uma pessoa e LÊ as respostas de rede que a própria página dispara (seguidores: /api/v1/friendships/…; perfil:
GraphQL PolarisProfilePageContentQuery + PolarisProfilePostsQuery). Se o Instagram mudar a página, corrigir aqui.

Listas = alternativas tentadas em ordem (conta em pt-BR primeiro, inglês como reserva).
"""
from __future__ import annotations

# ---- Respostas de rede que a própria página dispara (observadas na fase 0) ------------------------------------
# Modal "seguidores": GET /api/v1/friendships/<id>/followers/?count=12[&max_id=…]&search_surface=follow_list_page
#   → {users:[{username, full_name, is_private, profile_pic_url, …}], next_max_id?, has_more, big_list, status}
FOLLOWERS_RESPONSE_RE = r"/api/v1/friendships/(\d+)/followers/"
# Perfil: POST /api/graphql com cabeçalho x-fb-friendly-name (ou fb_api_req_friendly_name no corpo).
GRAPHQL_PATH_PARTS = ("/api/graphql", "/graphql/query")
GQL_PROFILE = "PolarisProfilePageContentQuery"  # data.user: username, full_name, biography, follower_count…
GQL_POSTS = "PolarisProfilePostsQuery"  # data.xdt_api__v1__feed__user_timeline_graphql_connection.edges[].node
GQL_POSTS_ROOT = "xdt_api__v1__feed__user_timeline_graphql_connection"
# media_type do feed v1: 1 imagem, 2 vídeo, 8 carrossel.
MEDIA_TYPE_V1 = {1: "IMAGE", 2: "VIDEO", 8: "CAROUSEL_ALBUM"}
PROFILE_RESPONSE_TIMEOUT_S = 20.0
POSTS_RESPONSE_TIMEOUT_S = 8.0  # perfil privado/sem posts não dispara a consulta de posts
# Perfil inexistente: a página mostra este aviso.
PROFILE_NOT_FOUND_TEXTS = ("esta página não está disponível", "sorry, this page isn't available",
                           "this page isn't available")

# ---- Perfil próprio: link "N seguidores" no cabeçalho (é <a role="link" href="#">, sem /followers/) -----------
PROFILE_HEADER = "header"
FOLLOWERS_LINK_TEXT_RE = r"seguidores|followers"
# Contagem de posts só aparece no cabeçalho ("15 posts", "1.234 publicações", "1,2 mil posts").
POSTS_COUNT_RE = r"([\d.,]+)\s*(mil|mi|k|m)?\s+(?:posts?|publicaç)"
FOLLOWERS_STALL_SCROLLS = 3  # rolagens seguidas sem resposta nova = fim da lista
FOLLOWERS_RESPONSE_WAIT_S = 8.0

# ---- Nome da conta logada (sem API): link do próprio perfil na barra lateral --------------------------------------
# <a href="/incon.vendas/"><img alt="Foto do perfil de incon.vendas"></a>; é o primeiro desse tipo na página inicial.
OWN_PROFILE_IMG_ALT_RE = r"^(?:Foto do perfil de |)([A-Za-z0-9._]+)(?:'s profile picture|)$"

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
# Status HTTP da própria navegação que significam limite.
NAV_LIMIT_STATUS = (429,)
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
# Respostas JSON que a própria página recebe (campo "message" / "error_type").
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
    '[role="dialog"] [role="button"]:text-is("Conversa")',  # pt-BR observado na fase 0
    '[role="dialog"] [role="button"]:text-is("Bate-papo")',
    '[role="dialog"] [role="button"]:text-is("Conversar")',
    '[role="dialog"] [role="button"]:text-is("Chat")',
    '[role="dialog"] [role="button"]:text-is("Avançar")',
    '[role="dialog"] [role="button"]:text-is("Next")',
)

# ---- Direct: conversa aberta --------------------------------------------------------------------------------------
COMPOSER = (
    'div[role="textbox"][contenteditable="true"][aria-placeholder="Mensagem..."]',  # observado na fase 0
    'div[role="textbox"][contenteditable="true"][aria-placeholder="Message..."]',
    'div[role="textbox"][contenteditable="true"][aria-label="Mensagem"]',
    'div[role="textbox"][contenteditable="true"][aria-label="Message"]',
    'div[role="textbox"][contenteditable="true"]',
)
# Confirmação do envio: conta os nós de texto com o trecho final da mensagem fora do campo de digitação, antes e
# depois do Enter (a conversa real não usa role=row/gridcell; os balões são divs sem papel), e exige que o texto
# tenha saído do campo (COMPOSER): só assim é uma nova mensagem de SAÍDA, não uma antiga nem uma recebida.
SEND_FAILURE_TEXTS = ("não foi possível enviar", "failed to send", "couldn't send", "não enviada")
SEND_CONFIRM_TIMEOUT_S = 15.0

# ---- Direct: leitura das conversas (observado em 10/12/2026) -------------------------------------------------------
# A caixa de entrada dispara PolarisDirectInboxQuery ao abrir e IGDThreadListProfessionalOffMsysPaginationQuery a cada
# rolagem da lista; também pré-carrega IGDThreadDetailQuery (últimas 20 mensagens) das conversas visíveis, sem abri-las.
# Solicitações (/direct/requests/): PolarisDirectMessageRequestQuery. Conversa aberta (/direct/t/<thread_key>/):
# IGDThreadDetailQuery; rolar a conversa para cima dispara IGDMessageListOffMsysQuery (mensagens mais antigas).
REQUESTS_PATH = "/direct/requests/"
THREAD_PATH = "/direct/t/{thread_key}/"
GQL_INBOX = ("PolarisDirectInboxQuery", "IGDThreadListProfessionalOffMsysPaginationQuery")
GQL_REQUESTS = ("PolarisDirectMessageRequestQuery",)
GQL_THREAD = ("IGDThreadDetailQuery", "IGDMessageListOffMsysQuery")
INBOX_RESPONSE_WAIT_S = 10.0
THREADS_STALL_SCROLLS = 3  # rolagens seguidas sem página nova = fim da lista
THREAD_OLDER_WAIT_S = 6.0
THREAD_STALL_SCROLLS = 2
# Lista de conversas: o maior contêiner rolável com itens clicáveis (não há role=list nem href por conversa).
THREAD_LIST_SCROLL_JS = """
() => {
  const els = [...document.querySelectorAll('div')].filter(e => e.scrollHeight > e.clientHeight + 50 &&
    /auto|scroll/.test(getComputedStyle(e).overflowY) && e.querySelector('[role=button],a'));
  if (!els.length) return false;
  const t = els.sort((a, b) => b.scrollHeight - a.scrollHeight)[0];
  t.scrollTop = t.scrollHeight;
  return true;
}
"""
# Mensagens da conversa aberta: cada balão tem um botão "Responda à mensagem de <username>" (pt-BR) / "Reply to
# message from" (inglês); o contêiner rolável acima dele é a lista. Devolve o centro para rolar com a roda do mouse.
MESSAGE_PANE_JS = """
() => {
  const m = document.querySelector('[aria-label^="Responda à mensagem de"], [aria-label^="Reply to message from"]');
  let e = m;
  while (e && !(e.scrollHeight > e.clientHeight + 20 && /auto|scroll/.test(getComputedStyle(e).overflowY))) e = e.parentElement;
  if (!e) return null;
  const b = e.getBoundingClientRect();
  return {x: b.left + b.width / 2, y: b.top + b.height / 2};
}
"""
FIND_THREAD_MAX_PAGES = 12  # sem thread_key, procura a conversa nas primeiras páginas da caixa de entrada
