from __future__ import annotations

import runpy
from pathlib import Path

import streamlit as st

from finanzas.application.app.components import (
    insignia_estado,
    invalidar_datos,
    moneda,
    moneda_md,
    obtener_servicios,
    reportar_error,
)
from finanzas.application.app.theme import encabezado, rotulo
from finanzas.application.services.pagos_service import DEUDA_EXIGIBLE

# ═══════════════════════════════════════════════════════════
# Fijos y deudas: lo que el plan da por hecho
#
# Lo que se repite cada mes —lo que se paga y lo que llega— y
# lo que se debe. Se configura aquí y se usa en El plan, que es
# donde se decide y se va tachando.
# ═══════════════════════════════════════════════════════════

servicios = obtener_servicios()
PAGINAS = Path(__file__).resolve().parent

encabezado(
    "Fijos y deudas",
    antetitulo="Pagos",
    bajada=(
        "Lo que pagas y lo que te llega cada mes, y lo que debes. El plan "
        "parte de esto."
    ),
)

pestana_gastos, pestana_ingresos, pestana_deudas = st.tabs(
    ["Gastos fijos", "Ingresos fijos", "Deudas"]
)

with pestana_gastos:
    # Es su propio script: se puede abrir y probar solo.
    runpy.run_path(str(PAGINAS / "suscripciones.py"), init_globals={"INCRUSTADA": True})

with pestana_deudas:
    exigibles = servicios.patrimonio.exigibles()
    rotulo("Lo que debes")
    with st.container(border=True):
        con_exigible = (
            exigibles[exigibles["estado"] != ""] if not exigibles.empty else exigibles
        )
        if exigibles.empty:
            st.caption("No tienes cuentas de deuda.")
        else:
            for deuda in exigibles.itertuples():
                limite = (
                    f" · límite {deuda.fecha_limite:%d/%m}"
                    if deuda.fecha_limite
                    else ""
                )
                if deuda.estado:
                    detalle = (
                        f"{insignia_estado(deuda.estado)} · falta "
                        f"{moneda_md(deuda.pendiente, decimales=2)} de "
                        f"{moneda_md(deuda.exigible, decimales=2)}{limite}  \n"
                        f"{deuda.fuente}"
                    )
                elif deuda.fuente:
                    detalle = f"{deuda.fuente}{limite}"
                else:
                    detalle = "Sin días fijos ni exigible capturado"
                st.markdown(
                    f"**{deuda.cuenta}** — debe {moneda_md(deuda.deuda)}  \n{detalle}"
                )
            if con_exigible.empty:
                st.caption(
                    f"Para que una deuda aparezca como {DEUDA_EXIGIBLE.lower()}, "
                    "pon sus días fijos o captura cuánto ya toca pagar en "
                    "**Saldos y deudas → Por pagar**."
                )
            else:
                st.caption("Se captura y corrige en **Saldos y deudas → Por pagar**.")

with pestana_ingresos:
    # ── Ingresos fijos ───────────────────────────────────────
    #
    # La nómina y lo que llegue cada mes igual. Cuentan en el ingreso del mes
    # aunque todavía no se registren; al llegar, manda lo que llegó.

    rotulo("Ingresos fijos")

    with st.container(border=True):
        catalogo_fijos = servicios.pagos.ingresos_fijos()
        st.caption(
            "Lo que entra cada mes aunque aún no lo registres, como la nómina en sus "
            "quincenas. «Reconocer por» es un texto de la descripción o del concepto "
            "del banco —«NOMINA»— con el que se identifica el movimiento que lo trae."
        )

        if not catalogo_fijos.empty:
            st.dataframe(
                catalogo_fijos,
                hide_index=True,
                column_config={
                    "id": None,
                    "categoria_id": None,
                    "cuenta_id": None,
                    "concepto": st.column_config.TextColumn("Concepto", pinned=True),
                    "monto": st.column_config.NumberColumn("Esperado", format="$%.2f"),
                    "dia": st.column_config.NumberColumn("Día", format="%d"),
                    "categoria": st.column_config.TextColumn("Categoría"),
                    "cuenta": st.column_config.TextColumn("Cuenta"),
                    "texto": st.column_config.TextColumn("Reconocer por"),
                    "activo": st.column_config.CheckboxColumn("Activo"),
                },
            )

            opciones_fijo = {
                fila.concepto: int(fila.id) for fila in catalogo_fijos.itertuples()
            }
            elegido_fijo = st.selectbox(
                "Ingreso fijo", list(opciones_fijo), key="ingreso_fijo_elegido"
            )
            fijo_id = opciones_fijo[elegido_fijo]
            actual_fijo = catalogo_fijos[catalogo_fijos["id"] == fijo_id].iloc[0]

            historial = servicios.pagos.historial_ingreso_fijo(fijo_id)
            if historial.empty:
                st.caption("Todavía no hay meses anteriores en que haya llegado.")
            else:
                promedio = round(float(historial["recibido"].mean()), 2)
                detalle_historial = " · ".join(
                    f"{fila.fecha:%d/%m}: {moneda_md(fila.recibido, decimales=2)}"
                    for fila in historial.itertuples()
                )
                st.caption(
                    f"En los últimos {len(historial)} meses llegó en promedio "
                    f"**{moneda_md(promedio, decimales=2)}** ({detalle_historial})."
                )

            edicion = st.columns([1, 1, 2, 1])
            with edicion[0]:
                nuevo_monto = st.number_input(
                    "Esperado",
                    min_value=0.0,
                    value=float(actual_fijo["monto"]),
                    step=100.0,
                    format="%.2f",
                    key=f"ingreso_fijo_monto_{fijo_id}",
                )
            with edicion[1]:
                nuevo_dia = st.number_input(
                    "Día",
                    min_value=1,
                    max_value=31,
                    value=int(actual_fijo["dia"]),
                    step=1,
                    key=f"ingreso_fijo_dia_{fijo_id}",
                )
            with edicion[2]:
                nuevo_texto = st.text_input(
                    "Reconocer por",
                    value=str(actual_fijo["texto"]),
                    key=f"ingreso_fijo_texto_{fijo_id}",
                )
            with edicion[3]:
                sigue_activo = st.checkbox(
                    "Activo",
                    value=bool(actual_fijo["activo"]),
                    key=f"ingreso_fijo_activo_{fijo_id}",
                )

            with st.container(horizontal=True):
                if st.button(
                    "Guardar", type="primary", icon=":material/save:", key="if_g"
                ):
                    try:
                        servicios.pagos.actualizar_ingreso_fijo(
                            fijo_id,
                            monto=nuevo_monto,
                            dia=nuevo_dia,
                            texto=nuevo_texto,
                            activo=sigue_activo,
                        )
                    except ValueError as error:
                        reportar_error(error)
                    else:
                        invalidar_datos()
                        st.rerun()
                if not historial.empty and st.button(
                    f"Usar el promedio ({moneda(promedio, decimales=2)})",
                    icon=":material/functions:",
                    key="if_promedio",
                ):
                    servicios.pagos.actualizar_ingreso_fijo(fijo_id, monto=promedio)
                    invalidar_datos()
                    st.rerun()
                if st.button("Eliminar", icon=":material/delete:", key="if_e"):
                    servicios.pagos.eliminar_ingreso_fijo(fijo_id)
                    invalidar_datos()
                    st.rerun()

        with st.expander("Agregar un ingreso fijo", icon=":material/add:"):
            opciones_captura = servicios.catalogos.opciones_captura()
            categorias_ingreso = {"— sin categoría —": None} | {
                fila.nombre: int(fila.id)
                for fila in opciones_captura["categorias"].itertuples()
            }
            cuentas_ingreso = {"— cualquiera —": None} | {
                fila.nombre: int(fila.id)
                for fila in opciones_captura["cuentas"].itertuples()
            }
            with st.form("nuevo_ingreso_fijo", clear_on_submit=True, border=False):
                fila_1 = st.columns([2, 1, 1])
                with fila_1[0]:
                    concepto = st.text_input(
                        "Concepto", placeholder="Nómina · 1ª quincena"
                    )
                with fila_1[1]:
                    monto = st.number_input(
                        "Esperado", min_value=0.0, step=100.0, format="%.2f"
                    )
                with fila_1[2]:
                    dia = st.number_input("Día", min_value=1, max_value=31, value=15)
                fila_2 = st.columns(3)
                with fila_2[0]:
                    categoria = st.selectbox("Categoría", list(categorias_ingreso))
                with fila_2[1]:
                    cuenta = st.selectbox("Llega a", list(cuentas_ingreso))
                with fila_2[2]:
                    texto = st.text_input("Reconocer por", placeholder="NOMINA")

                if st.form_submit_button(
                    "Agregar", type="primary", icon=":material/add:"
                ):
                    try:
                        servicios.pagos.crear_ingreso_fijo(
                            concepto=concepto,
                            monto=monto,
                            dia=int(dia),
                            categoria_id=categorias_ingreso[categoria],
                            cuenta_id=cuentas_ingreso[cuenta],
                            texto=texto,
                        )
                    except ValueError as error:
                        reportar_error(error)
                    else:
                        invalidar_datos()
                        st.rerun()
