"""Leitura do Direct: interpreta as respostas GraphQL que a PRÓPRIA página do Direct dispara (observadas em
10/12/2026 no @incon.vendas, formato em tests/fixtures/real/direct_*.json). Funções puras, sem navegador.

- Caixa de entrada: PolarisDirectInboxQuery (primeira página) e IGDThreadListProfessionalOffMsysPaginationQuery
  (rolagem da lista); solicitações: PolarisDirectMessageRequestQuery. Cada conversa traz os participantes
  (username), thread_key (o número da URL /direct/t/<thread_key>/) e as últimas mensagens.
- Conversa: IGDThreadDetailQuery (até 20 mensagens, da mais nova para a mais antiga; a caixa de entrada já dispara
  esta consulta para as conversas visíveis, sem abri-las) e IGDMessageListOffMsysQuery (mensagens mais antigas,
  ao rolar a conversa para cima).
- Direção: sender_fbid igual ao interop_messaging_user_fbid do viewer (a conta logada) = saída.

O texto das mensagens nunca vai para log.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

MAX_TEXT = 2000

# Tipos de conteúdo observados (content_type) e o marcador usado no histórico.
AUDIO_TYPES = {"AUDIOS", "AUDIO"}
STORY_TYPES = {"MONTAGE_SHARE_XMA", "STORY_SHARE_XMA", "REEL_SHARE_XMA"}
SHARE_TYPES = {"MESSAGE_INLINE_SHARE", "MEDIA_SHARE", "CLIP_SHARE_XMA", "POST_SHARE_XMA"}
SKIP_TYPES = {"REACTION_LOG_XMAT"}  # "fulano reagiu" — não é conversa
REMOVED_TOMBSTONES = {"unsent", "deleted", "removed"}


@dataclass
class DirectThread:
    username: str
    full_name: str
    thread_key: str | None
    thread_id: str | None
    folder: str  # INBOX | PENDING (solicitação) | outro system_folder
    is_group: bool
    last_activity_at: str | None
    usernames: list[str] = field(default_factory=list)


@dataclass
class DirectMessage:
    id: str
    direction: str  # entrada | saida
    kind: str  # texto | audio | story | compartilhamento | whatsapp | aviso | midia
    text: str
    sent_at: str | None
    timestamp_ms: int = 0


@dataclass
class ThreadPage:
    thread_internal_id: str | None
    thread_key: str | None
    usernames: list[str]
    messages: list[DirectMessage]  # na ordem da resposta (mais nova primeiro)
    has_older: bool
    viewer: str | None = None


def iso_ms(ms: Any) -> str | None:
    try:
        return datetime.fromtimestamp(int(ms) / 1000, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def _threads_conn_list(data: dict[str, Any]) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    """(conexão de conversas, page_info) de qualquer resposta de caixa de entrada/solicitações."""
    out = []
    root = data.get("data") or {}
    for mailbox in root.values():
        if not isinstance(mailbox, dict):
            continue
        for key in ("threads_by_system_folder_and_ig_inbox_folder", "threads_by_folder"):
            conn = mailbox.get(key)
            if isinstance(conn, dict) and isinstance(conn.get("edges"), list):
                out.append((conn, conn.get("page_info") or {}))
    return out


def parse_threads(data: Any) -> tuple[list[DirectThread], bool | None]:
    """Conversas de uma resposta de caixa de entrada. Retorna (conversas, has_next_page da lista paginada ou None)."""
    if not isinstance(data, dict):
        return [], None
    threads: list[DirectThread] = []
    has_next: bool | None = None
    for conn, page in _threads_conn_list(data):
        if "has_next_page" in page:
            # a lista "system folder" é a que a rolagem continua; a outra é a aba Principal
            has_next = bool(page.get("has_next_page")) if has_next is None else (has_next or bool(page.get("has_next_page")))
        for edge in conn.get("edges") or []:
            t = ((edge or {}).get("node") or {}).get("as_ig_direct_thread") or {}
            thread = thread_from(t)
            if thread:
                threads.append(thread)
    return threads, has_next


def thread_from(t: dict[str, Any]) -> DirectThread | None:
    users = [u for u in (t.get("users") or []) if isinstance(u, dict) and u.get("username")]
    if not users:
        return None
    names = [str(u["username"]).lower() for u in users]
    folder = str(t.get("system_folder") or t.get("messaging_folder_tag") or t.get("folder") or "").upper() or "INBOX"
    return DirectThread(
        username=names[0], full_name=str(users[0].get("full_name") or ""),
        thread_key=str(t["thread_key"]) if t.get("thread_key") else None,
        thread_id=str(t["id"]) if t.get("id") else None,
        folder=folder, is_group=bool(t.get("is_group")) or len(names) > 1,
        last_activity_at=iso_ms(t.get("last_activity_timestamp_ms")), usernames=names,
    )


def viewer_fbid(t: dict[str, Any]) -> str | None:
    viewer = t.get("viewer") or {}
    return str(viewer.get("interop_messaging_user_fbid") or "") or None


def parse_thread_page(data: Any, viewer: str | None = None) -> ThreadPage | None:
    """IGDThreadDetailQuery (get_slide_thread_nullable) ou IGDMessageListOffMsysQuery (fetch__SlideThread)."""
    if not isinstance(data, dict):
        return None
    root = data.get("data") or {}
    holder = root.get("get_slide_thread_nullable") or root.get("fetch__SlideThread")
    t = (holder or {}).get("as_ig_direct_thread") if isinstance(holder, dict) else None
    if not isinstance(t, dict) or not isinstance(t.get("slide_messages"), dict):
        return None
    viewer = viewer_fbid(t) or viewer
    conn = t["slide_messages"]
    msgs = []
    for edge in conn.get("edges") or []:
        m = message_from((edge or {}).get("node") or {}, viewer)
        if m:
            msgs.append(m)
    users = [str(u.get("username")).lower() for u in (t.get("users") or []) if isinstance(u, dict) and u.get("username")]
    return ThreadPage(
        thread_internal_id=str(t.get("id") or (holder or {}).get("id") or "") or None,
        thread_key=str(t["thread_key"]) if t.get("thread_key") else None,
        usernames=users, messages=msgs, has_older=bool((conn.get("page_info") or {}).get("has_next_page")),
        viewer=viewer,
    )


def _clip(text: str) -> str:
    text = (text or "").strip()
    return text if len(text) <= MAX_TEXT else text[: MAX_TEXT - 1] + "…"


def message_from(node: dict[str, Any], viewer: str | None) -> DirectMessage | None:
    """Uma mensagem do Direct como texto legível pelo agente; mídia vira marcador ("[áudio]" etc.)."""
    mid = str(node.get("id") or node.get("message_id") or "")
    if not mid:
        return None
    ctype = str(node.get("content_type") or "").upper()
    content = node.get("content") or {}
    typename = str(content.get("__typename") or "")
    # tombstone_reason "blocked" aparece em mensagens normais (com texto): só some a mensagem desfeita/apagada
    if ctype in SKIP_TYPES or str(node.get("tombstone_reason") or "").lower() in REMOVED_TOMBSTONES:
        return None
    text_body = str(node.get("text_body") or content.get("text_body") or "").strip()
    xma_text = str(content.get("xma_text_body") or "").strip()

    if ctype == "TEXT" or typename == "SlideMessageText":
        kind, text = "texto", text_body
    elif ctype in AUDIO_TYPES or typename == "SlideMessageAudiosContent":
        secs = 0
        for a in content.get("audio_attachments") or []:
            secs += int((a or {}).get("playable_duration_ms") or 0) // 1000
        kind, text = "audio", f"[áudio{f' de {secs}s' if secs else ''}]"
    elif typename == "SlideMessageAdminText":
        if content.get("is_reaction_action_log"):
            return None
        plain = " ".join(str((f or {}).get("plaintext") or "") for f in content.get("text_fragments") or []).strip()
        if not plain:
            return None
        kind, text = "aviso", f"[aviso do Instagram] {plain}"
    elif ctype == "WHATS_APP_NUMBER_SHARE_XMA":
        kind, text = "whatsapp", " ".join(x for x in ("[compartilhou um número de WhatsApp]", xma_text, text_body) if x)
    elif ctype in STORY_TYPES:
        kind, text = "story", " ".join(x for x in ("[respondeu a um story]", text_body or xma_text) if x)
    elif ctype in SHARE_TYPES or typename == "SlideMessageXMAContent":
        label = "[compartilhou uma publicação]" if ctype in SHARE_TYPES else f"[{ctype.lower() or 'conteúdo'}]"
        kind, text = "compartilhamento", " ".join(x for x in (label, text_body or xma_text) if x)
    else:
        low = ctype.lower()
        label = ("[imagem]" if any(k in low for k in ("photo", "image")) else
                 "[vídeo]" if "video" in low else
                 "[figurinha]" if "sticker" in low else
                 "[gif]" if "gif" in low else f"[{low or 'mídia'}]")
        kind, text = "midia", " ".join(x for x in (label, text_body) if x)
    if not text:
        return None
    sender = str(node.get("sender_fbid") or (node.get("sender") or {}).get("id") or "")
    ts = node.get("timestamp_ms")
    try:
        ts_int = int(ts)
    except (TypeError, ValueError):
        ts_int = 0
    return DirectMessage(id=mid, direction="saida" if viewer and sender == viewer else "entrada", kind=kind,
                         text=_clip(text), sent_at=iso_ms(ts), timestamp_ms=ts_int)
