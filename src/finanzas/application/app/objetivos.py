from __future__ import annotations

from datetime import date

import pandas as pd
import streamlit as st

from finanzas.application.app.components import moneda, moneda_md, obtener_servicios
from finanzas.domain.plan import MesDelPlan

# ═══════════════════════════════════════════════════════════
# Objetivos a la vista: cómo van las metas y qué se puede comprar
#
# Lo dibujan Inicio y las páginas de Objetivos, y tiene que decir
# lo mismo en todas: por eso vive aquí. Lo que hay para gastar no
# es todo lo que hay en las cuentas sino lo que queda después de
# pagar el plan del mes; contra eso se mide cada deseo.
# ═══════════════════════════════════════════════════════════


def mes_del_plan(hoy: date | None = None) -> MesDelPlan | None:
    """El mes de hoy en el plan, con lo que decidiste; None si no hay plan."""
    hoy = hoy or date.today()
    vista = obtener_servicios().pagos.vista_del_plan(hoy, anio=hoy.year)
    inicio = date(hoy.year, hoy.month, 1)
    return next((m for m in vista.meses if m.mes == inicio), None)


def disponible_tras_plan(plan_mes: MesDelPlan | None) -> float:
    """
    Lo que queda para gastar este mes después de pagar el plan.

    Sin plan, lo que queda con las cifras reales: lo disponible menos
    todo lo que ya toca pagar.
    """
    if plan_mes is not None:
        return float(plan_mes.balance)
    return float(obtener_servicios().pagos.resumen(date.today()).queda)


def metas(limite: int | None = None) -> None:
    """El avance de cada meta, de la más adelantada a la que menos."""
    tablero = obtener_servicios().metas.tablero()
    if tablero.empty:
        st.caption(
            "No tienes metas todavía. Dalas de alta en **Objetivos → Metas** "
            "para ver aquí cómo van."
        )
        return

    tablero = tablero.sort_values("pct_avance", ascending=False)
    if limite:
        tablero = tablero.head(limite)
    for meta in tablero.itertuples():
        avance = float(min(max(meta.pct_avance, 0.0), 1.0))
        detalle = (
            f"{moneda(meta.acumulado)} de {moneda(meta.monto_meta)} · "
            f"{avance:.0%} · {meta.estado}"
        )
        if pd.notna(meta.fecha_limite) and meta.aporte_necesario:
            detalle += f" · {moneda(meta.aporte_necesario)} al mes para llegar"
        st.progress(avance, text=f"**{meta.objetivo}** — {detalle}")


def compras_seguras(disponible: float, limite: int | None = None) -> None:
    """
    Qué deseos es seguro comprar hoy según la regla de Configuración.

    Primero los que sí, con lo que quedaría; luego los que no, con el
    motivo, para que se vea qué falta.
    """
    servicios = obtener_servicios()
    reglas = servicios.catalogos.reglas()
    tope, colchon = reglas.compra_segura_tope, reglas.compra_segura_colchon
    deseos = servicios.deseos.compras_seguras(disponible, tope, colchon)

    regla = (
        f"que cueste menos de {moneda_md(tope)} y " if tope else ""
    ) + f"que después del plan y de la compra te queden {moneda_md(colchon)}"
    st.caption(
        f"Después de pagar el plan del mes te quedan "
        f"**{moneda_md(disponible, decimales=2)}**. Seguro es {regla}. "
        "La regla se cambia en **Ajustes → Configuración**."
    )
    if deseos.empty:
        st.caption("Tu lista de deseos está vacía.")
        return

    seguros = deseos[deseos["seguro"]]
    if seguros.empty:
        st.markdown("Hoy no hay nada de tu lista que sea seguro comprar.")
    for deseo in (seguros.head(limite) if limite else seguros).itertuples():
        st.markdown(
            f":material/check_circle: **{deseo.nombre}** · "
            f"{moneda_md(deseo.costo, decimales=2)} — te quedarían "
            f"{moneda_md(deseo.queda, decimales=2)}"
        )
    otros = deseos[~deseos["seguro"]]
    for deseo in (otros.head(limite) if limite else otros).itertuples():
        st.markdown(
            f":material/do_not_disturb_on: {deseo.nombre} · "
            f"{moneda_md(deseo.costo, decimales=2)} — {deseo.motivo}"
        )
    if len(seguros) > 1:
        st.caption("Cada uno se mide solo: juntos pueden no caber.")
