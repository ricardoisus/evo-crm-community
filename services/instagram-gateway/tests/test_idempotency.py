"""POST /messages: nunca enviar duas vezes a mesma idempotency_key."""
from __future__ import annotations

import asyncio

import httpx

from instagram_gateway.pace import typing_plan

MSG = {"username": "ana.semijoias", "text": "Oi, Ana!\nVi seu perfil.\nPosso te mandar uma ideia?",
       "idempotency_key": "prospect-42"}


async def test_envio_e_repeticao_devolvem_a_mesma_resposta(ready, browser):
    r1 = await ready.post("/messages", json=MSG)
    assert r1.status_code == 200 and r1.json() == {"status": "enviado", "thread_id": "t1"}
    assert r1.headers["Idempotent-Replayed"] == "false"
    r2 = await ready.post("/messages", json=MSG)
    assert r2.json() == r1.json() and r2.headers["Idempotent-Replayed"] == "true"
    assert len(browser.sent) == 1


async def test_repeticao_apos_timeout_da_evo(ready, browser):
    """A Evo desiste (timeout) enquanto o gateway ainda envia; repete o pedido; nunca sai duas vezes."""
    browser.gate = asyncio.Event()
    with_timeout = asyncio.create_task(ready.post("/messages", json=MSG))
    await asyncio.sleep(0.05)
    with_timeout.cancel()  # cliente desistiu
    await asyncio.sleep(0.01)
    busy = await ready.post("/messages", json=MSG)  # repetição enquanto o original ainda roda
    assert busy.status_code == 409
    browser.gate.set()
    for _ in range(50):  # o envio original termina sozinho, protegido do cancelamento
        await asyncio.sleep(0.01)
        if browser.sent:
            break
    await asyncio.sleep(0.05)
    r = await ready.post("/messages", json=MSG)
    assert r.status_code == 200 and r.json() == {"status": "enviado", "thread_id": "t1"}
    assert r.headers["Idempotent-Replayed"] == "true"
    assert len(browser.sent) == 1


async def test_repeticao_vale_mesmo_com_sessao_bloqueada_depois(ready, browser, store):
    await ready.post("/messages", json=MSG)
    store.mark_blocked("checkpoint")
    r = await ready.post("/messages", json=MSG)
    assert r.status_code == 200 and r.json()["status"] == "enviado"


async def test_chave_reutilizada_com_outro_destino_ou_texto_e_recusada(ready, browser):
    await ready.post("/messages", json=MSG)
    r = await ready.post("/messages", json={**MSG, "username": "outra"})
    assert r.status_code == 422 and r.json() == {"erro": "idempotency_key_reutilizada"}
    r = await ready.post("/messages", json={**MSG, "text": "outro texto"})
    assert r.status_code == 422
    assert len(browser.sent) == 1


async def test_incerto_quando_clicou_e_nao_confirmou(ready, browser):
    browser.send_outcome = "incerto"
    r = await ready.post("/messages", json=MSG)
    assert r.json() == {"status": "incerto", "thread_id": "t1", "motivo": "envio_nao_confirmado"}
    browser.send_outcome = "enviado"
    r = await ready.post("/messages", json=MSG)
    assert r.json()["status"] == "incerto" and len(browser.sent) == 1


async def test_falha_depois_do_clique_vira_incerto_e_nao_reenvia(ready, browser):
    browser.send_outcome = "crash_after"
    r = await ready.post("/messages", json=MSG)
    assert r.json() == {"status": "incerto", "motivo": "envio_nao_confirmado"}
    browser.send_outcome = "enviado"
    assert (await ready.post("/messages", json=MSG)).json()["status"] == "incerto"
    assert len(browser.sent) == 1


async def test_bloqueio_logo_apos_o_envio_vira_incerto_e_bloqueia(ready, browser):
    browser.send_outcome = "block_after"
    r = await ready.post("/messages", json=MSG)
    assert r.status_code == 200 and r.json() == {"status": "incerto", "motivo": "bloqueio_apos_envio"}
    st = (await ready.post("/messages", json={**MSG, "idempotency_key": "outro"}))
    assert st.status_code == 423 and st.json()["motivo"] == "limite_de_acao"


async def test_falha_antes_do_clique_e_nao_enviado_e_permite_nova_tentativa(ready, browser):
    browser.send_outcome = "crash_before"
    r = await ready.post("/messages", json=MSG)
    assert r.json() == {"status": "nao_enviado", "motivo": "erro_navegador"}
    browser.send_outcome = "nao_enviado"
    r = await ready.post("/messages", json=MSG)
    assert r.json() == {"status": "nao_enviado", "motivo": "usuario_nao_encontrado"}
    browser.send_outcome = "enviado"
    r = await ready.post("/messages", json=MSG)
    assert r.json()["status"] == "enviado" and len(browser.sent) == 1


async def test_bloqueio_antes_do_envio_423_e_libera_chave(ready, browser, clock):
    browser.block = "checkpoint"
    r = await ready.post("/messages", json=MSG)
    assert r.status_code == 423 and browser.sent == []
    browser.block = None
    clock.now += 301
    await ready.get("/status")
    r = await ready.post("/messages", json=MSG)
    assert r.json()["status"] == "enviado" and len(browser.sent) == 1


async def test_queda_do_processo_depois_do_clique_vira_incerto(settings, browser, store, clock):
    """Simula o gateway morto entre 'enviando' e a resposta: no reinício a chave nunca é reenviada."""
    from instagram_gateway.app import create_app
    from instagram_gateway.store import text_hash

    from .conftest import AUTH

    store.mark_ok("111")
    store.begin_message("prospect-42", "ana.semijoias", text_hash(MSG["text"]))
    store.mark_sending("prospect-42")
    app = create_app(settings, browser, store, clock=clock)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://gw", headers=AUTH) as c:
        r = await c.post("/messages", json=MSG)
    assert r.json() == {"status": "incerto", "motivo": "interrompido"}
    assert browser.sent == []


async def test_sobra_de_preparando_permite_enviar(settings, browser, store, clock):
    from instagram_gateway.app import create_app
    from instagram_gateway.store import text_hash

    from .conftest import AUTH

    store.mark_ok("111")
    store.begin_message("prospect-42", "ana.semijoias", text_hash(MSG["text"]))
    app = create_app(settings, browser, store, clock=clock)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://gw", headers=AUTH) as c:
        r = await c.post("/messages", json=MSG)
    assert r.json()["status"] == "enviado" and len(browser.sent) == 1


async def test_texto_nunca_gravado_no_sqlite(ready, settings):
    await ready.post("/messages", json=MSG)
    wal = settings.db_path.with_name(settings.db_path.name + "-wal")
    raw = settings.db_path.read_bytes() + (wal.read_bytes() if wal.exists() else b"")
    assert b"prospect-42" in raw  # a chave está lá; o texto não
    assert b"Vi seu perfil" not in raw


def test_quebra_de_linha_vira_shift_enter():
    plan = typing_plan("Oi\nTudo bem?\r\nAbraço")
    assert ("press", "Shift+Enter") in plan
    assert plan.count(("press", "Shift+Enter")) == 2
    assert ("press", "Enter") not in plan
    assert "".join(v if k == "type" else "\n" for k, v in plan) == "Oi\nTudo bem?\nAbraço"
