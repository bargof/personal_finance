from __future__ import annotations

from datetime import date, timedelta

import streamlit as st

from finanzas.application.app.cifras_del_mes import (
    cifras_del_mes,
    cifras_planeadas,
    nombre_mes,
)
from finanzas.application.app.components import (
    invalidar_datos,
    obtener_servicios,
)
from finanzas.application.app.plan_de_pagos import (
    anio_elegido,
    dibujar_plan,
    mes_elegido,
)
from finanzas.application.app.theme import encabezado
from finanzas.application.services.pagos_service import (
    PASADOS_PLAN,
    PASADOS_REGISTROS,
)

# ═══════════════════════════════════════════════════════════
# El plan: lo que toca pagar, como una lista que se va tachando
#
# Arriba, las cifras del mes; abajo, cada cosa que hay que pagar
# —cargos fijos, lo exigible de cada deuda, lo gastado sin
# pagar— y los pasos del plan, con su casilla. Lo que se
# configura —gastos e ingresos fijos, deudas— vive en «Fijos y
# deudas»; aquí se decide y se marca.
# ═══════════════════════════════════════════════════════════

servicios = obtener_servicios()
hoy = date.today()

mes = date(hoy.year, hoy.month, 1)
elegido = nombre_mes(mes)

encabezado(
    "El plan",
    antetitulo=elegido,
    bajada=(
        "Lo que toca pagar en el año, mes por mes, como lista: márcalo cuando "
        "lo pagues. Lo disponible y lo que debes son de hoy; los cargos fijos "
        "y el ingreso, del mes."
    ),
)

# Cómo contar un mes que ya pasó, y hasta qué día del mes siguiente se
# paga con el dinero de este. Son formas de trabajar, no decisiones de
# cada visita: viven en un menú, no encima de las cifras.
CON_REGISTROS = "Con lo registrado"
CON_PLAN = "Con lo planeado"
MODO_DE = {CON_REGISTROS: PASADOS_REGISTROS, CON_PLAN: PASADOS_PLAN}
modo_guardado = servicios.pagos.meses_pasados()
anticipacion = servicios.pagos.anticipacion_dias()

with st.popover("Ajustes del plan", icon=":material/tune:"):
    modo_elegido = st.segmented_control(
        "El plan arranca",
        list(MODO_DE),
        default=next(k for k, v in MODO_DE.items() if v == modo_guardado),
        key="plan_meses_pasados",
        help=(
            "Con lo registrado —lo normal— arranca hoy con lo que de verdad hay "
            "en tus cuentas, y cada movimiento que registras lo mueve. Con lo "
            "planeado arranca el día 1 del mes anterior como lo planeaste: lo "
            "que registres después de ese día no cambia nada, porque es una "
            "simulación."
        ),
    )
    if modo_guardado == PASADOS_PLAN:
        st.caption(
            "Estás viendo la simulación desde el mes anterior: lo que registres "
            "no mueve las cifras."
        )
    nueva_anticipacion = st.number_input(
        "Con el dinero de este mes se paga lo que vence hasta el día…",
        min_value=0,
        max_value=31,
        value=anticipacion,
        step=1,
        key="anticipacion_dias",
        help=(
            "…del mes siguiente. Con 1, la renta del día 1 se paga con el "
            "dinero de este mes. Con 0, cada cargo en su propio mes."
        ),
    )
    if nueva_anticipacion != anticipacion and st.button(
        "Aplicar", icon=":material/event_upcoming:", key="aplicar_anticipacion"
    ):
        servicios.pagos.fijar_anticipacion(int(nueva_anticipacion))
        invalidar_datos()
        st.rerun()

if modo_elegido is not None and MODO_DE[modo_elegido] != modo_guardado:
    servicios.pagos.fijar_meses_pasados(MODO_DE[modo_elegido])
    invalidar_datos()
    st.rerun()

if modo_guardado == PASADOS_PLAN:
    st.warning(
        "El plan está en **Con lo planeado**: es una simulación desde el 1 del "
        "mes anterior y no ve lo que registres después. Cámbialo en **Ajustes "
        "del plan**.",
        icon=":material/science:",
    )

# El plan se arma una vez, por año: hasta el diciembre del que se eligió.
# Las cifras de arriba siguen al mes abierto en la lista: el de hoy con
# lo real y sus decisiones; otro, como se planeó. Al salir de la página
# se vuelve al de hoy.
anterior = (mes - timedelta(days=1)).replace(day=1)
desde = anterior if modo_guardado == PASADOS_PLAN else mes
anio = anio_elegido(hoy, desde)
vista = servicios.pagos.vista_del_plan(hoy, anio=anio)
del_mes_actual = next((m for m in vista.meses if m.mes == mes), None)
abierto = mes_elegido(vista, hoy, anio)
if abierto is not None and abierto.mes != mes:
    cifras_planeadas(abierto)
else:
    cifras_del_mes(mes, plan_mes=del_mes_actual)

dibujar_plan(vista, hoy, anio)
