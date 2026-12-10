"""Configuração por variáveis de ambiente (em produção: /etc/instagram-gateway/env, permissão 600)."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


class ConfigError(RuntimeError):
    pass


def _bool(value: str | None, default: bool) -> bool:
    if value is None or value == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "sim", "on"}


@dataclass(frozen=True)
class Settings:
    token: str
    account: str = "incon.vendas"
    data_dir: Path = Path("/var/lib/instagram-gateway")
    profile_dir: Path | None = None
    base_url: str = "https://www.instagram.com"
    host: str = "127.0.0.1"
    port: int = 8790
    headless: bool = False
    status_cache_seconds: int = 300
    pace: str = "human"  # human | off (off só para testes)
    followers_max: int = 5000
    log_level: str = "INFO"

    def __repr__(self) -> str:  # nunca expor o token em log/traceback
        return f"Settings(account={self.account!r}, data_dir={str(self.data_dir)!r}, base_url={self.base_url!r})"

    @property
    def db_path(self) -> Path:
        return self.data_dir / "gateway.db"

    @property
    def browser_profile_dir(self) -> Path:
        return self.profile_dir or (self.data_dir / "browser-profile")

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> "Settings":
        env = dict(os.environ if env is None else env)
        token = env.get("IG_GATEWAY_TOKEN", "")
        if len(token) < 32:
            raise ConfigError("IG_GATEWAY_TOKEN ausente ou curto (mínimo 32 caracteres)")
        pace = env.get("IG_GATEWAY_PACE", "human")
        if pace not in {"human", "off"}:
            raise ConfigError("IG_GATEWAY_PACE deve ser human ou off")
        return cls(
            token=token,
            account=env.get("IG_GATEWAY_ACCOUNT", "incon.vendas").lstrip("@"),
            data_dir=Path(env.get("IG_GATEWAY_DATA_DIR", "/var/lib/instagram-gateway")),
            profile_dir=Path(env["IG_GATEWAY_PROFILE_DIR"]) if env.get("IG_GATEWAY_PROFILE_DIR") else None,
            base_url=env.get("IG_GATEWAY_BASE_URL", "https://www.instagram.com").rstrip("/"),
            host=env.get("IG_GATEWAY_HOST", "127.0.0.1"),
            port=int(env.get("IG_GATEWAY_PORT", "8790")),
            headless=_bool(env.get("IG_GATEWAY_HEADLESS"), False),
            status_cache_seconds=int(env.get("IG_GATEWAY_STATUS_CACHE_SECONDS", "300")),
            pace=pace,
            followers_max=int(env.get("IG_GATEWAY_FOLLOWERS_MAX", "5000")),
            log_level=env.get("IG_GATEWAY_LOG_LEVEL", "INFO"),
        )
