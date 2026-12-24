#!/bin/bash
# Deja la aplicación corriendo para acceder desde otros dispositivos.
#
#   ./scripts/servir.sh          arranca (o reinicia) en segundo plano
#   ./scripts/servir.sh privado  igual, pero la web sólo entra por Tailscale
#   ./scripts/servir.sh parar    la detiene
#
# Levanta dos procesos sobre la misma base: la web (8501) y la API de la
# app móvil (8000). La API escucha sólo en esta Mac y sale con HTTPS por
# `tailscale serve`; además pide un token. La web no pide contraseña: sin
# «privado», cualquiera en la misma wifi que esta Mac puede abrirla.
#
# Es deliberadamente manual: no arranca al encender ni al iniciar sesión,
# y si el proceso muere no se relanza. Si algún día se quiere lo
# contrario, `scripts/com.bargof.finanzas.plist` es el servicio de launchd
# que lo hace; se instala copiándolo a ~/Library/LaunchAgents y con
# `launchctl bootstrap gui/$(id -u) <ruta>`.
#
# `caffeinate -is` evita que la Mac duerma mientras el proceso viva. No
# evita el sueño por cerrar la tapa: una laptop con la tapa cerrada se
# duerme salvo que tenga monitor externo. Déjala abierta y enchufada.
#
# No lo corras a la vez que el contenedor (`docker compose up`): los dos
# escribirían la misma base desde sistemas distintos y podrían dañarla.
#
# Vigila el código y recarga los módulos al cambiar: sin eso, la página
# se recarga pero los servicios siguen siendo los de cuando arrancó, y
# la interfaz nueva habla con clases viejas.

set -euo pipefail
cd "$(dirname "$0")/.."

REGISTRO="logs/servidor.log"
PID_FILE="logs/servidor.pid"
REGISTRO_API="logs/api.log"
PID_API="logs/api.pid"
PUERTO_WEB=8501
PUERTO_API=8000
HTTPS_WEB=443
HTTPS_API=8443
mkdir -p logs

TAILSCALE="$(command -v tailscale || true)"
if [[ -z "$TAILSCALE" && -x /Applications/Tailscale.app/Contents/MacOS/Tailscale ]]; then
    TAILSCALE=/Applications/Tailscale.app/Contents/MacOS/Tailscale
fi

tailscale_activo() { [[ -n "$TAILSCALE" ]] && "$TAILSCALE" status >/dev/null 2>&1; }

parar() {
    if [[ -f "$PID_FILE" ]] && kill -0 "$(cat "$PID_FILE")" 2>/dev/null; then
        kill "$(cat "$PID_FILE")" && echo "detenido (pid $(cat "$PID_FILE"))"
    else
        pkill -f "streamlit run app.py" && echo "detenido" || echo "no estaba corriendo"
    fi
    rm -f "$PID_FILE"

    # El pid pudo quedar de otro arranque y ser hoy de otro programa.
    if [[ -f "$PID_API" ]] && ps -p "$(cat "$PID_API")" -o command= 2>/dev/null \
        | grep -q "finanzas.api.main"; then
        kill "$(cat "$PID_API")" && echo "API detenida (pid $(cat "$PID_API"))"
    fi
    rm -f "$PID_API"
}

if [[ "${1:-}" == "parar" ]]; then
    parar
    if tailscale_activo; then
        "$TAILSCALE" serve --https=$HTTPS_API off >/dev/null 2>&1 || true
        "$TAILSCALE" serve --https=$HTTPS_WEB off >/dev/null 2>&1 || true
    fi
    exit 0
fi

DIRECCION=0.0.0.0
if [[ "${1:-}" == "privado" ]]; then
    if ! tailscale_activo; then
        echo "Tailscale está apagado: ábrelo y conéctalo antes de usar «privado»."
        exit 1
    fi
    DIRECCION=127.0.0.1
elif [[ -n "${1:-}" ]]; then
    echo "uso: $0 [privado|parar]"
    exit 1
fi

parar >/dev/null 2>&1 || true

# XSRF y CORS van apagados sólo aquí: con ellos, un navegador que llega
# por una IP distinta de localhost carga el HTML pero el WebSocket se
# rechaza y la app se queda «cargando» para siempre. Detrás de Tailscale
# la red ya es privada, que es lo que esas dos protecciones suplen.
nohup caffeinate -is .venv/bin/python -m streamlit run app.py \
    --server.address "$DIRECCION" \
    --server.port "$PUERTO_WEB" \
    --server.headless true \
    --server.fileWatcherType auto \
    --server.enableXsrfProtection false \
    --server.enableCORS false \
    >>"$REGISTRO" 2>&1 &
echo $! >"$PID_FILE"


# La API de la app móvil, sólo en esta Mac.
.venv/bin/python scripts/token_api.py --asegurar
PYTHONPATH=src nohup .venv/bin/python -m uvicorn finanzas.api.main:app \
    --host 127.0.0.1 --port "$PUERTO_API" --no-access-log \
    >>"$REGISTRO_API" 2>&1 &
echo $! >"$PID_API"

responde() {
    for _ in $(seq 1 30); do
        curl -fs -o /dev/null --max-time 2 "$1" && return 0
        sleep 0.5
    done
    return 1
}

if ! responde "http://127.0.0.1:$PUERTO_WEB/_stcore/health"; then
    echo "la web no arrancó; revisa $REGISTRO"
    tail -20 "$REGISTRO"
    exit 1
fi
if ! responde "http://127.0.0.1:$PUERTO_API/salud"; then
    echo "la API no arrancó; revisa $REGISTRO_API"
    tail -20 "$REGISTRO_API"
    exit 1
fi

echo "corriendo (web: pid $(cat "$PID_FILE"), API: pid $(cat "$PID_API"))"
if [[ "$DIRECCION" == "0.0.0.0" ]]; then
    IP=$(ipconfig getifaddr en0 2>/dev/null || ipconfig getifaddr en1 2>/dev/null || echo "?")
    echo "  web en casa:    http://$IP:$PUERTO_WEB  (sin contraseña para quien esté en esta wifi)"
fi

# Si Serve o HTTPS no están habilitados en la cuenta, `tailscale serve`
# enseña un enlace y se queda esperando para siempre: se le da un límite.
publicar() { # puerto https, puerto local
    local salida pid
    salida=$(mktemp)
    "$TAILSCALE" serve --bg --https="$1" "http://127.0.0.1:$2" \
        </dev/null >"$salida" 2>&1 &
    pid=$!
    for _ in $(seq 1 20); do
        if ! kill -0 "$pid" 2>/dev/null; then
            if wait "$pid"; then rm -f "$salida"; return 0; fi
            cat "$salida"; rm -f "$salida"; return 1
        fi
        sleep 0.5
    done
    kill "$pid" 2>/dev/null || true
    wait "$pid" 2>/dev/null || true
    cat "$salida"; rm -f "$salida"
    return 1
}

if tailscale_activo; then
    NOMBRE=$("$TAILSCALE" status --json | .venv/bin/python -c \
        'import json,sys; print(json.load(sys.stdin)["Self"]["DNSName"].rstrip("."))')
    if SALIDA=$(publicar $HTTPS_API $PUERTO_API); then
        echo "  app móvil:      https://$NOMBRE:$HTTPS_API"
    else
        echo "  app móvil:      no se pudo publicar en Tailscale:"
        echo "$SALIDA" | sed 's/^/                  /'
    fi
    if SALIDA=$(publicar $HTTPS_WEB $PUERTO_WEB); then
        echo "  web, Tailscale: https://$NOMBRE"
    else
        echo "  web, Tailscale: no se pudo publicar:"
        echo "$SALIDA" | sed 's/^/                  /'
    fi
else
    echo "  Tailscale está apagado: la app móvil no llega hasta que lo conectes"
    echo "  y vuelvas a correr este script."
fi
echo "  token:          .venv/bin/python scripts/token_api.py  (lo copia)"
echo "  registros:      $REGISTRO · $REGISTRO_API"
