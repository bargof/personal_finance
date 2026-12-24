from __future__ import annotations

from datetime import date

import streamlit as st

from finanzas.analytics.aggregations import MESES_ES
from finanzas.application.app.cifras_del_mes import cifras_del_mes, nombre_mes
from finanzas.application.app.components import (
    grafico_barras,
    grafico_tendencia,
    moneda,
    obtener_servicios,
    periodo_elegido,
    porcentaje,
    selector_periodo,
    sin_datos,
    tabla_equivalente,
    tablero_del_periodo,
)
from finanzas.application.app.objetivos import (
    compras_seguras,
    disponible_tras_plan,
    mes_del_plan,
    metas,
)
from finanzas.application.app.theme import Renglon, encabezado, libro, rotulo
from finanzas.domain.enums import TipoPatrimonio

# ═══════════════════════════════════════════════════════════
# Inicio: cómo voy, en una pantalla
#
# Tres preguntas, en el orden en que se hacen: ¿alcanza este
# mes?, ¿cuánto hay en cada cuenta? y ¿cómo va el periodo? Lo
# demás —score, salud financiera, tendencia larga— queda
# plegado al final: está, pero no compite con lo de todos los
# días.
# ═══════════════════════════════════════════════════════════

DIAS_ES = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")

servicios = obtener_servicios()
periodo = periodo_elegido()
tablero = tablero_del_periodo(periodo)
reglas = tablero.reglas
simbolo = "$" if reglas.moneda in ("MXN", "USD") else ""
hoy = date.today()

encabezado(
    "¿Cómo voy?",
    antetitulo=f"{DIAS_ES[hoy.weekday()]} {hoy.day} de {MESES_ES[hoy.month - 1]}",
)

# ── Este mes: las mismas cifras que El plan ──────────────
#
# Son el mismo componente que dibuja esa página, con lo que decidiste
# en el plan: así el «Por pagar» y el «Queda» de aquí y de allá no
# pueden decir cosas distintas.

rotulo(f"Este mes · {nombre_mes(hoy)}")
plan_mes = mes_del_plan(hoy)
cifras_del_mes(hoy, clave="dashboard", plan_mes=plan_mes)

# ── Objetivos: cómo van las metas y qué se puede comprar ──
#
# Lo que hay para gastar es lo que queda después del plan del mes.

rotulo("Tus objetivos")
metas_col, deseos_col = st.columns(2, gap="medium")
with metas_col, st.container(border=True):
    st.markdown("##### Metas")
    metas(limite=4)
with deseos_col, st.container(border=True):
    st.markdown("##### ¿Es seguro comprarlo?")
    compras_seguras(disponible_tras_plan(plan_mes), limite=4)

# ── Tus cuentas, como un libro ───────────────────────────
#
# Es de hoy y no del periodo elegido: «cuánto tengo» no deja de ser
# cierto en un mes sin movimientos. Los saldos no se capturan, se
# deducen; el detalle de cada uno vive en Saldos y deudas.

rotulo("Tus cuentas hoy")

saldos = servicios.patrimonio.saldos()
flujo = servicios.movimientos.flujo_por_cuenta(
    None if tablero.es_historico else periodo
)
movido = (
    dict(zip(flujo["cuenta"], flujo["flujo_neto"], strict=False))
    if not flujo.empty
    else {}
)


def _pista(fila) -> str:
    """El tipo de la cuenta y lo que hay que saber de su saldo."""
    partes = [str(fila.tipo)]
    if fila.restringida:
        partes.append("restringida")
    if not fila.verificado:
        partes.append("sin verificar")
    return " · ".join(partes)


if saldos.empty:
    st.info(
        "Aún no hay cuentas. Da de alta las tuyas en **Catálogos**.",
        icon=":material/info:",
    )
else:
    # El lado lo decide el tipo de cuenta, no el signo: un préstamo ya
    # liquidado sigue siendo una deuda, con cero.
    tienes = saldos[saldos["lado"] == str(TipoPatrimonio.ACTIVO)]
    debes = saldos[saldos["lado"] == str(TipoPatrimonio.PASIVO)]

    def _vivas(df):
        """Sin las cuentas en cero que no se movieron: sólo ocupan renglón."""
        return df[
            (df["saldo"].abs() > 0.005)
            | df["cuenta"].map(lambda c: abs(movido.get(c, 0.0)) > 0.005)
        ]

    renglones_tienes = [
        Renglon(
            nombre=fila.cuenta,
            monto=moneda(fila.saldo_visto, simbolo),
            pista=_pista(fila),
            movimiento=(
                f"{movido[fila.cuenta]:+,.0f}"
                if abs(movido.get(fila.cuenta, 0.0)) > 0.5
                else ""
            ),
            alerta=fila.saldo_visto < 0,
        )
        for fila in _vivas(tienes).sort_values("saldo", ascending=False).itertuples()
    ]
    # En una deuda el renglón enseña lo que debes; entrar dinero a la
    # cuenta la baja, así que el movimiento se lee con el signo al revés.
    renglones_debes = [
        Renglon(
            nombre=fila.cuenta,
            monto=moneda(fila.saldo_visto, simbolo),
            pista=_pista(fila),
            movimiento=(
                f"{-movido[fila.cuenta]:+,.0f}"
                if abs(movido.get(fila.cuenta, 0.0)) > 0.5
                else ""
            ),
            alerta=fila.saldo_visto < 0,
        )
        for fila in _vivas(debes).sort_values("saldo").itertuples()
    ]
    deuda_total = (
        float(debes["saldo_visto"].clip(lower=0).sum()) if not debes.empty else 0.0
    )
    tienes_total = float(tienes["saldo_visto"].sum()) if not tienes.empty else 0.0

    izquierda, derecha = st.columns(2, gap="medium")
    with izquierda:
        st.markdown(
            libro(
                "Tienes",
                renglones_tienes,
                moneda(tienes_total, simbolo),
                nota="Ninguna cuenta con saldo.",
            ),
            unsafe_allow_html=True,
        )
    with derecha:
        st.markdown(
            libro(
                "Debes",
                renglones_debes,
                moneda(deuda_total, simbolo),
                nota="Sin deudas. Así se queda.",
            ),
            unsafe_allow_html=True,
        )

    cuando = "en total" if tablero.es_historico else f"en {tablero.etiqueta}"
    avisos = [f"La cifra chica es lo que se movió {cuando}."]
    en_rojo = saldos[
        (saldos["lado"] == str(TipoPatrimonio.ACTIVO)) & (saldos["saldo_visto"] < 0)
    ]
    if not en_rojo.empty:
        avisos.append(
            f"En rojo, {len(en_rojo)} cuenta"
            f"{'s' if len(en_rojo) != 1 else ''} en negativo: falta registrar de "
            "dónde llegó el dinero."
        )
    sin_verificar = saldos[~saldos["verificado"]]
    if not sin_verificar.empty:
        avisos.append(
            f"{len(sin_verificar)} se suman desde cero, sin saldo verificado."
        )
    st.caption(" ".join(avisos))

# ── El periodo ───────────────────────────────────────────
#
# El selector va aquí, junto a lo que filtra, y antes del aviso de un
# periodo vacío: si no, en un mes sin datos no habría cómo salir de él.

rotulo(
    "Todo lo registrado" if tablero.es_historico else f"El periodo · {tablero.etiqueta}"
)
selector_periodo()

if not tablero.hay_datos:
    sin_datos()
    st.stop()

resumen = tablero.resumen
tendencia = tablero.tendencia

with st.container(horizontal=True):
    st.metric(
        "Ingresos",
        moneda(resumen.ingresos, simbolo),
        border=True,
        help=(
            "Todo lo registrado como ingreso en el periodo, también lo que entró "
            "a cuentas restringidas. No es el «Ingreso del mes» de arriba, que "
            "cuenta la nómina aunque no esté registrada."
        ),
        chart_data=tendencia["ingresos"].tolist(),
        chart_type="line",
    )
    st.metric(
        "Gastos",
        moneda(resumen.gastos, simbolo),
        border=True,
        chart_data=tendencia["gastos"].tolist(),
        chart_type="line",
    )
    st.metric(
        "Ahorro e inversión",
        moneda(resumen.ahorro_inversion, simbolo),
        delta=f"{porcentaje(resumen.tasa_ahorro, 1)} de lo que entró",
        delta_color="off",
        border=True,
        chart_data=tendencia["ahorro_inversion"].tolist(),
        chart_type="line",
    )

izquierda, derecha = st.columns([2, 3], gap="medium")

with izquierda:
    with st.container(border=True):
        st.markdown("##### En qué se fue")
        if tablero.por_categoria.empty:
            st.caption("Sin gasto registrado en el periodo.")
        else:
            st.altair_chart(
                grafico_barras(
                    tablero.por_categoria.head(7),
                    dimension="categoria",
                    medida="gasto",
                    titulo_dimension="Categoría",
                    titulo_medida="Gasto",
                )
            )

with derecha:
    with st.container(border=True):
        st.markdown("##### Lo último")
        ultimos = tablero.movimientos.sort_values(
            ["fecha", "id"], ascending=False
        ).head(8)
        st.dataframe(
            ultimos[["fecha", "descripcion", "cuenta", "monto"]],
            hide_index=True,
            column_config={
                "fecha": st.column_config.DateColumn("Fecha", format="DD MMM"),
                "descripcion": st.column_config.TextColumn(
                    "Descripción", width="large"
                ),
                "cuenta": st.column_config.TextColumn("Cuenta"),
                "tipo": st.column_config.TextColumn("Tipo"),
                "monto": st.column_config.NumberColumn("Monto", format="$%.2f"),
            },
        )

# ── Lo de vez en cuando, plegado ─────────────────────────

with st.expander("Más indicadores", icon=":material/monitoring:"):
    with st.container(horizontal=True):
        st.metric(
            "Score financiero",
            f"{tablero.score.total} / 100",
            border=True,
            help="35 ahorro · 25 presupuesto · 25 fondo de emergencia · 15 deseos",
        )
        st.metric(
            "Gasto esencial",
            porcentaje(resumen.pct_esencial, 1),
            delta=(
                f"deseos {porcentaje(resumen.pct_deseos, 1)} · techo "
                f"{porcentaje(reglas.max_deseos, 0)}"
            ),
            delta_color="off",
            border=True,
        )
        st.metric(
            "Gastos fijos al mes",
            moneda(resumen.suscripciones_mensuales, simbolo),
            border=True,
        )
        st.metric(
            "Fondo de emergencia",
            f"{resumen.meses_fondo_emergencia:.1f} meses",
            delta=f"objetivo {reglas.meses_fondo_emergencia}",
            delta_color="off",
            border=True,
        )

    st.markdown("##### Doce meses")
    st.altair_chart(grafico_tendencia(tendencia))
    tabla_equivalente(
        tendencia[
            ["etiqueta", "ingresos", "gastos", "ahorro_inversion", "disponible"]
        ].rename(
            columns={
                "etiqueta": "Mes",
                "ingresos": "Ingresos",
                "gastos": "Gastos",
                "ahorro_inversion": "Ahorro e inversión",
                "disponible": "Disponible",
            }
        )
    )
    st.caption(f"**Siguiente mejor acción.** {tablero.accion_sugerida}")
    st.dataframe(
        tablero.score.desglose,
        hide_index=True,
        column_config={
            "componente": st.column_config.TextColumn("Componente del score"),
            "puntos": st.column_config.NumberColumn("Puntos", format="%.1f"),
            "maximo": st.column_config.NumberColumn("Máximo"),
        },
    )
