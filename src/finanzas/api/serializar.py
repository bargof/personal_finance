from __future__ import annotations

from datetime import date, datetime
from enum import Enum
from typing import Any

import numpy as np
import pandas as pd

# ═══════════════════════════════════════════════════════════
# De pandas a JSON
#
# Un NaN no es JSON y un entero con huecos llega de pandas como
# 3.0. Todo lo que sale de un DataFrame pasa por aquí, para que
# el teléfono reciba siempre los mismos tipos.
# ═══════════════════════════════════════════════════════════


def valor(dato: Any) -> Any:
    """Convierte un valor suelto a algo que JSON entienda; lo vacío, a None."""
    if dato is None or dato is pd.NaT or dato is pd.NA:
        return None
    if isinstance(dato, Enum):
        return dato.value
    if isinstance(dato, np.generic):
        dato = dato.item()
    if isinstance(dato, float):
        return None if pd.isna(dato) or dato in (np.inf, -np.inf) else dato
    if isinstance(dato, datetime):  # incluye pd.Timestamp
        return dato.date().isoformat()
    if isinstance(dato, date):
        return dato.isoformat()
    return dato


def filas(df: pd.DataFrame, columnas: list[str] | None = None) -> list[dict[str, Any]]:
    """
    Convierte un DataFrame en una lista de registros.

    Las columnas `id` y `*_id` salen siempre enteras o nulas.
    """
    if df.empty:
        return []
    nombres = columnas or list(df.columns)
    registros = []
    for fila in df[nombres].itertuples(index=False, name=None):
        registro = {}
        for nombre, dato in zip(nombres, fila, strict=True):
            limpio = valor(dato)
            if limpio is not None and (nombre == "id" or nombre.endswith("_id")):
                limpio = int(limpio)
            registro[nombre] = limpio
        registros.append(registro)
    return registros
