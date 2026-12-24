from __future__ import annotations

import logging
import sqlite3
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import APIRouter, Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from finanzas.api import objetivos, rutas_consulta, rutas_movimientos, rutas_plan
from finanzas.api.seguridad import exigir_token, token_configurado
from finanzas.config.logging import setup_logging
from finanzas.config.settings import settings
from finanzas.data.seed import preparar_base

# ═══════════════════════════════════════════════════════════
# La API de la app móvil
#
#   uvicorn finanzas.api.main:app --host 127.0.0.1 --port 8000
#
# Escucha sólo en esta máquina: hacia afuera la publica
# Tailscale con HTTPS (`scripts/servir.sh`). Todo lo que está
# bajo /api pide el token; /salud sólo dice que está viva.
# ═══════════════════════════════════════════════════════════

logger = logging.getLogger(__name__)


@asynccontextmanager
async def _arranque(_: FastAPI) -> AsyncIterator[None]:
    """Sin token no arranca; con él, deja lista la base como la web."""
    setup_logging(level=settings.log_level, log_file=str(settings.log_file_path))
    token_configurado()
    preparar_base()
    yield


app = FastAPI(
    title="Finanzas",
    lifespan=_arranque,
    # La documentación describe toda la API: no se enseña sin token.
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)


@app.exception_handler(ValueError)
def _regla_incumplida(_: Request, error: ValueError) -> JSONResponse:
    """Los servicios explican la regla en su mensaje: se pasa tal cual."""
    return JSONResponse({"detail": str(error)}, status_code=422)


@app.exception_handler(RequestValidationError)
def _peticion_mal_formada(_: Request, error: RequestValidationError) -> JSONResponse:
    """Un solo texto, para que la app siempre lea `detail` igual."""
    campos = sorted({str(e["loc"][-1]) for e in error.errors() if e.get("loc")})
    return JSONResponse(
        {"detail": f"Revisa estos datos: {', '.join(campos)}."}, status_code=422
    )


@app.exception_handler(sqlite3.IntegrityError)
def _dato_inexistente(_: Request, error: sqlite3.IntegrityError) -> JSONResponse:
    logger.warning("La base rechazó la escritura: %s", error)
    return JSONResponse(
        {"detail": "Alguno de los datos elegidos ya no existe o está repetido."},
        status_code=422,
    )


@app.get("/salud")
def salud() -> dict[str, bool]:
    return {"ok": True}


_api = APIRouter(prefix="/api", dependencies=[Depends(exigir_token)])
for _rutas in (
    rutas_consulta.rutas,
    rutas_movimientos.rutas,
    rutas_movimientos.rutas_captura,
    rutas_plan.rutas,
    objetivos.rutas,
):
    _api.include_router(_rutas)
app.include_router(_api)
