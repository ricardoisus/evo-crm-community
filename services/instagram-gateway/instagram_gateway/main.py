"""Ponto de entrada: `python -m instagram_gateway.main` (systemd). Um processo, um worker: a fila de uma ação
depende disso."""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

import uvicorn

from .app import create_app
from .config import Settings
from .playwright_browser import PlaywrightBrowser
from .store import Store


def build():
    settings = Settings.from_env()
    logging.basicConfig(level=settings.log_level, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    browser = PlaywrightBrowser(settings)
    store = Store(settings.db_path)
    app = create_app(settings, browser, store)

    @asynccontextmanager
    async def lifespan(_app):
        yield
        await browser.close()
        store.close()

    app.router.lifespan_context = lifespan
    return settings, app


def main() -> None:
    settings, app = build()
    # access_log desligado: o log de acesso próprio registra o modelo da rota, sem username nem corpo.
    uvicorn.run(app, host=settings.host, port=settings.port, workers=1, access_log=False, proxy_headers=False,
                log_level=settings.log_level.lower())


if __name__ == "__main__":
    main()
