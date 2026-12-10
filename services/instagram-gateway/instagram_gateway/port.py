"""Porta do navegador: o que a camada HTTP precisa do Instagram, sem saber como é feito.

A implementação real fica em `playwright_browser.py`; os testes usam um navegador falso.
Nenhum método recebe ou devolve segredos; o texto da mensagem nunca deve ir para log.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Literal, Protocol

SessionState = Literal["ok", "login_necessario", "bloqueada"]

# Motivos de bloqueio. login_necessario mapeia para a sessão "login_necessario"; os demais para "bloqueada".
MOTIVO_LOGIN = "login_necessario"
MOTIVO_CHECKPOINT = "checkpoint"
MOTIVO_LIMITE = "limite_de_acao"
MOTIVO_CONTA_DIVERGENTE = "conta_divergente"
MOTIVO_NAO_CONFIRMADA = "sessao_nao_confirmada"
# Logado, mas a página não mostrou o nome da conta e não há ds_user_id validado antes para comparar.
MOTIVO_CONTA_NAO_CONFIRMADA = "conta_nao_confirmada"

# Leitura de seguidores incompleta.
INCOMPLETO_TETO = "teto_atingido"  # IG_GATEWAY_FOLLOWERS_MAX alcançado com mais páginas disponíveis
INCOMPLETO_PAGINACAO = "paginacao_interrompida"  # a lista parou de carregar antes da última página

# Motivos que a checagem leve do /status pode liberar sozinha quando a página mostra a sessão ok
# (Ricardo resolveu pela tela remota). Limite de ação só volta por POST /session/confirm.
AUTO_LIBERAVEIS = {MOTIVO_LOGIN, MOTIVO_CHECKPOINT, MOTIVO_CONTA_DIVERGENTE, MOTIVO_NAO_CONFIRMADA,
                   MOTIVO_CONTA_NAO_CONFIRMADA}


def session_for(motivo: str) -> SessionState:
    return "login_necessario" if motivo in (MOTIVO_LOGIN, MOTIVO_NAO_CONFIRMADA) else "bloqueada"


class SessionBlocked(Exception):
    """O Instagram pediu login, checkpoint, confirmação ou mostrou limite de ação."""

    def __init__(self, motivo: str):
        super().__init__(motivo)
        self.motivo = motivo


class ProfileNotFound(Exception):
    pass


class ThreadNotFound(Exception):
    """Não há conversa no Direct com essa pessoa (nem na caixa de entrada lida, nem nas solicitações)."""


class BrowserUnavailable(Exception):
    """Falha técnica do navegador (não iniciou, travou, seletor sumiu). Nunca carrega conteúdo de mensagem."""

    def __init__(self, code: str = "navegador_indisponivel"):
        super().__init__(code)
        self.code = code


@dataclass
class SessionCheck:
    logged_in: bool
    ds_user_id: str | None = None
    username: str | None = None


@dataclass
class Follower:
    username: str
    full_name: str
    is_private: bool
    profile_pic_url: str | None


@dataclass
class FollowersResult:
    """Seguidores lidos. `complete` só é True quando a última página foi lida (sem next_max_id/has_more)."""
    items: list[Follower]
    complete: bool = True
    motivo: str | None = None  # INCOMPLETO_TETO | INCOMPLETO_PAGINACAO quando complete é False


@dataclass
class SendResult:
    status: Literal["enviado", "nao_enviado", "incerto"]
    thread_id: str | None = None
    motivo: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class ThreadsResult:
    """Conversas do Direct (caixa de entrada + solicitações). `complete` = a lista foi lida até o fim."""
    items: list[Any]  # direct.DirectThread
    complete: bool = True
    motivo: str | None = None


@dataclass
class ThreadHistory:
    """Histórico de uma conversa, do mais antigo para o mais novo, limitado. `complete` = chegou ao início."""
    username: str
    thread_key: str | None
    messages: list[Any]  # direct.DirectMessage
    complete: bool
    opened: bool  # a conversa foi aberta (o Instagram marca como vista) ou bastou a pré-carga da caixa de entrada


class BrowserPort(Protocol):
    async def check_session(self) -> SessionCheck:
        """Checagem leve: abre a página inicial e confere login. Levanta SessionBlocked se houver checkpoint."""

    async def list_followers(self, ds_user_id: str) -> FollowersResult:
        """Seguidores da conta logada, com indicação de leitura completa. Levanta SessionBlocked em checkpoint/limite."""

    async def read_profile(self, username: str) -> dict[str, Any]:
        """Perfil no formato do business_discovery + is_private; imagens já como data URL."""

    async def list_threads(self, max_threads: int) -> ThreadsResult:
        """Conversas existentes no Direct (caixa de entrada rolada pela própria página + solicitações)."""

    async def read_thread(self, username: str, thread_key: str | None, limit: int) -> ThreadHistory:
        """Últimas `limit` mensagens da conversa com a pessoa. Levanta ThreadNotFound se não houver conversa.
        Nunca digita nada."""

    async def send_message(self, username: str, text: str, before_send: Callable[[], Awaitable[None]]) -> SendResult:
        """Abre o Direct, procura a pessoa, digita e envia.

        `before_send` deve ser aguardado imediatamente antes do gesto que envia (Enter/botão). Qualquer exceção
        levantada antes dele significa "nada foi enviado"; depois dele, o resultado nunca pode ser nao_enviado
        sem certeza (use incerto).
        """

    async def close(self) -> None: ...
