from __future__ import annotations

import hmac
from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from finanzas.config.settings import settings

# ═══════════════════════════════════════════════════════════
# Quién puede entrar
#
# La red ya es privada —sólo se llega por Tailscale—, pero un
# token propio evita que cualquier otro aparato o programa de
# esa red lea o escriba las finanzas. Sin token configurado la
# API no arranca: abierta por descuido es peor que apagada.
# ═══════════════════════════════════════════════════════════

LARGO_MINIMO = 32

_esquema = HTTPBearer(auto_error=False)


def token_configurado() -> str:
    """
    Devuelve el token del servidor.

    Raises
    ------
    RuntimeError
        Si falta o es demasiado corto para no poder adivinarse.
    """
    token = settings.api_token.get_secret_value().strip()
    if len(token) < LARGO_MINIMO:
        raise RuntimeError(
            f"Falta API_TOKEN en .env (mínimo {LARGO_MINIMO} caracteres). "
            "Créalo con: python scripts/token_api.py"
        )
    return token


def exigir_token(
    credenciales: Annotated[HTTPAuthorizationCredentials | None, Depends(_esquema)],
) -> None:
    """Rechaza la petición si no trae el token del servidor."""
    recibido = credenciales.credentials if credenciales else ""
    # En tiempo constante: comparar con == delata cuántos caracteres van bien.
    if not hmac.compare_digest(recibido.encode(), token_configurado().encode()):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="El token no es válido.",
            headers={"WWW-Authenticate": "Bearer"},
        )
