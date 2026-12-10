#!/usr/bin/env bash
# Instala/atualiza o instagram-gateway no homelab (Debian/Ubuntu com systemd). Idempotente: rodar de novo atualiza
# o código e mantém sessão do navegador, banco e token.
#
#   sudo ./deploy/install.sh            # instala/atualiza e (re)inicia os serviços
#   sudo ./deploy/install.sh --no-start # instala sem iniciar
#
# Nunca imprime o token. Não mexe no cloudflared nem no Cloudflare Access (ver README).
set -euo pipefail

START=1
[[ "${1:-}" == "--no-start" ]] && START=0

if [[ $EUID -ne 0 ]]; then
  echo "rode com sudo" >&2
  exit 1
fi

SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PREFIX=/opt/instagram-gateway
DATA=/var/lib/instagram-gateway
ETC=/etc/instagram-gateway
SVC_USER=igateway
PY="${PYTHON:-python3}"
UNITS=(instagram-gateway-xvfb instagram-gateway-x11vnc instagram-gateway-novnc instagram-gateway)

echo "==> pacotes do sistema"
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq xvfb x11vnc novnc websockify python3-venv rsync openssl fonts-noto-color-emoji >/dev/null

if ! "$PY" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 12) else 1)'; then
  echo "Python 3.12+ necessário (encontrado: $("$PY" --version 2>&1)). Defina PYTHON=/caminho/python3.12." >&2
  exit 1
fi

echo "==> usuário e pastas"
id "$SVC_USER" >/dev/null 2>&1 || useradd --system --home-dir "$DATA" --shell /usr/sbin/nologin "$SVC_USER"
install -d -o "$SVC_USER" -g "$SVC_USER" -m 700 "$DATA"
install -d -o root -g root -m 755 "$PREFIX"
install -d -o root -g root -m 700 "$ETC"

echo "==> código"
rsync -a --delete --exclude .venv --exclude tests --exclude '__pycache__' --exclude '*.egg-info' "$SRC/" "$PREFIX/app/"
[[ -x "$PREFIX/.venv/bin/python" ]] || "$PY" -m venv "$PREFIX/.venv"
"$PREFIX/.venv/bin/pip" install -q --upgrade pip
"$PREFIX/.venv/bin/pip" install -q "$PREFIX/app"

echo "==> Chromium do Playwright (e dependências do sistema)"
PLAYWRIGHT_BROWSERS_PATH="$PREFIX/ms-playwright" "$PREFIX/.venv/bin/python" -m playwright install --with-deps chromium

echo "==> $ETC/env"
if [[ ! -f "$ETC/env" ]]; then
  ( umask 077
    sed "s/^IG_GATEWAY_TOKEN=.*/IG_GATEWAY_TOKEN=$(openssl rand -hex 32)/" "$SRC/deploy/env.example" > "$ETC/env" )
  echo "    criado com token novo (não exibido). Copie-o para SOCIAL_SELLING_GATEWAY_TOKEN na Evo (ver README)."
else
  echo "    já existe; mantido"
fi
chown root:root "$ETC/env"
chmod 600 "$ETC/env"

echo "==> unidades systemd"
for u in "${UNITS[@]}"; do
  install -m 644 "$SRC/deploy/systemd/$u.service" "/etc/systemd/system/$u.service"
done
systemctl daemon-reload
systemctl enable "${UNITS[@]/%/.service}" >/dev/null

if [[ $START -eq 1 ]]; then
  echo "==> (re)iniciando"
  systemctl restart instagram-gateway-xvfb instagram-gateway-x11vnc instagram-gateway-novnc
  systemctl restart instagram-gateway
  sleep 2
  systemctl --no-pager --lines=0 status "${UNITS[@]}" || true
  echo "    teste local: curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8790/status   # espera 401 sem token"
fi
echo "ok"
