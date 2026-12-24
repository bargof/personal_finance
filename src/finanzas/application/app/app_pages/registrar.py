from __future__ import annotations

import runpy
from pathlib import Path

import streamlit as st

from finanzas.application.app.components import VISTA_REGISTRAR
from finanzas.application.app.theme import encabezado

# ═══════════════════════════════════════════════════════════
# Registrar: a mano o desde el estado de cuenta
#
# Las dos son la misma tarea —meter lo que pasó— y van en la
# misma pestaña; explorar y corregir lo registrado es otra, y
# vive en la suya. Cada forma es su propio script: se ejecuta
# el elegido, como si fuera la página, y así cada uno sigue
# pudiendo abrirse y probarse solo.
# ═══════════════════════════════════════════════════════════

PAGINAS = Path(__file__).resolve().parent
A_MANO = "A mano"
DESDE_ESTADO = "Desde un estado de cuenta"

encabezado(
    "Registrar",
    bajada=(
        "El monto va siempre en positivo: el tipo dice si suma o resta. Pagar "
        "la tarjeta es un traspaso, no otro gasto."
    ),
)

forma = (
    st.segmented_control(
        "Cómo registras",
        [A_MANO, DESDE_ESTADO],
        default=A_MANO,
        key="registrar_forma",
        label_visibility="collapsed",
    )
    or A_MANO
)

if forma == A_MANO:
    runpy.run_path(
        str(PAGINAS / "movimientos.py"),
        init_globals={"VISTA_MOVIMIENTOS": VISTA_REGISTRAR},
    )
else:
    runpy.run_path(str(PAGINAS / "importar.py"), init_globals={"INCRUSTADA": True})
