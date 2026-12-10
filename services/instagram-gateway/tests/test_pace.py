"""Ritmo humano: atrasos aleatórios dentro dos limites e digitação caractere a caractere."""
from __future__ import annotations

import random

from instagram_gateway.pace import Pacer, typing_plan


async def test_pacer_humano_respeita_limites():
    sleeps: list[float] = []

    async def fake_sleep(s):
        sleeps.append(s)

    p = Pacer(rng=random.Random(1), sleep=fake_sleep)
    await p.between_actions()
    assert p.action_pause[0] <= sleeps[-1] <= p.action_pause[1]
    await p.between_pages()
    assert p.page_pause[0] <= sleeps[-1] <= p.page_pause[1]
    sleeps.clear()
    for ch in "Oi, tudo bem? Vi seu perfil.":
        await p.after_key(ch)
    key_sleeps = [s for s in sleeps if s <= p.key_delay[1]]
    assert len(key_sleeps) >= len("Oi, tudo bem? Vi seu perfil.")
    assert len(set(round(s, 4) for s in key_sleeps)) > 5  # varia


async def test_pacer_desligado_nao_dorme():
    called = []

    async def fake_sleep(s):
        called.append(s)

    p = Pacer(enabled=False, sleep=fake_sleep)
    await p.between_actions()
    await p.after_key("a")
    assert called == []


def test_um_gesto_por_caractere_inclusive_acentos_e_emoji():
    plan = typing_plan("Olá 😊")
    assert plan == [("type", "O"), ("type", "l"), ("type", "á"), ("type", " "), ("type", "😊")]
