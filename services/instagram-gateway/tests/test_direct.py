"""Interpretação das respostas do Direct no formato real (tests/fixtures/real/direct_*.json, valores anonimizados)."""
from __future__ import annotations

import json
from pathlib import Path

from instagram_gateway.direct import iso_ms, message_from, parse_thread_page, parse_threads

REAL = Path(__file__).parent / "fixtures" / "real"


def real(name: str) -> dict:
    return json.loads((REAL / name).read_text(encoding="utf-8"))


def test_caixa_de_entrada_lista_conversas_com_username_e_thread_key():
    threads, has_next = parse_threads(real("direct_inbox.json"))
    assert has_next is True
    assert threads and all(t.username and t.thread_key and t.thread_id for t in threads)
    assert all(t.username == t.username.lower() and not t.is_group for t in threads)
    assert {t.folder for t in threads} <= {"INBOX", "PRIMARY", "GENERAL", "PENDING"}
    assert threads[0].last_activity_at is None or threads[0].last_activity_at.endswith("Z")


def test_pagina_seguinte_e_solicitacoes():
    page, has_next = parse_threads(real("direct_inbox_page.json"))
    assert page and has_next is True
    req, _ = parse_threads(real("direct_requests.json"))
    assert req and {t.folder for t in req} == {"PENDING"}


def test_formato_desconhecido_nao_quebra():
    assert parse_threads({"data": {}}) == ([], None)
    assert parse_threads(None) == ([], None)
    assert parse_thread_page({"data": {"x": 1}}) is None


def test_conversa_mensagens_com_direcao_pelo_viewer():
    p = parse_thread_page(real("direct_thread_detail.json"))
    assert p.thread_key and p.usernames and p.has_older is True and p.viewer
    dirs = {m.direction for m in p.messages}
    assert dirs == {"entrada", "saida"}
    ts = [m.timestamp_ms for m in p.messages]
    assert ts == sorted(ts, reverse=True)  # a página manda da mais nova para a mais antiga
    assert all(m.sent_at and m.text for m in p.messages)


def test_mensagens_antigas_usam_o_viewer_da_conversa():
    detail = parse_thread_page(real("direct_thread_detail.json"))
    older = parse_thread_page(real("direct_message_list.json"), detail.viewer)
    assert older.thread_internal_id == detail.thread_internal_id
    assert older.has_older is False and older.messages
    assert any(m.direction == "saida" for m in older.messages)
    assert max(m.timestamp_ms for m in older.messages) <= min(m.timestamp_ms for m in detail.messages)


def test_audio_vira_marcador_com_duracao():
    p = parse_thread_page(real("direct_thread_detail_audio.json"))
    audio = [m for m in p.messages if m.kind == "audio"]
    assert audio and audio[0].text.startswith("[áudio de ") and audio[0].text.endswith("s]")


def test_whatsapp_e_avisos_viram_texto_e_reacoes_somem():
    p = parse_thread_page(real("direct_thread_detail_xma.json"))
    kinds = [m.kind for m in p.messages]
    assert "whatsapp" in kinds and "aviso" in kinds
    w = next(m for m in p.messages if m.kind == "whatsapp")
    assert w.text.startswith("[compartilhou um número de WhatsApp]")
    node = {"id": "mid.1", "content_type": "REACTION_LOG_XMAT", "sender_fbid": "1",
            "content": {"__typename": "SlideMessageAdminText", "is_reaction_action_log": True,
                        "text_fragments": [{"plaintext": "reagiu"}]}}
    assert message_from(node, "1") is None


def test_resposta_a_story_e_midia_desconhecida():
    p = parse_thread_page(real("direct_thread_detail_story.json"))
    story = [m for m in p.messages if m.kind == "story"]
    assert story and story[0].text.startswith("[respondeu a um story]")
    img = message_from({"id": "mid.2", "content_type": "PHOTOS", "sender_fbid": "9", "timestamp_ms": "1700000000000",
                        "content": {"__typename": "SlideMessageImagesContent"}}, "1")
    assert img.text == "[imagem]" and img.direction == "entrada" and img.sent_at == "2023-11-14T22:13:20.000Z"


def test_texto_longo_cortado_e_apagada_some():
    long = message_from({"id": "m", "content_type": "TEXT", "text_body": "a" * 5000, "sender_fbid": "1"}, "1")
    assert len(long.text) == 2000 and long.direction == "saida"
    assert message_from({"id": "m", "content_type": "TEXT", "text_body": "x", "tombstone_reason": "UNSENT"}, "1") is None
    kept = message_from({"id": "m", "content_type": "TEXT", "text_body": "oi", "tombstone_reason": "blocked"}, "1")
    assert kept.text == "oi"
    assert iso_ms("abc") is None
