from __future__ import annotations

import html
from collections.abc import Callable
from datetime import date

import pandas as pd
import streamlit as st

from finanzas.analytics.aggregations import MESES_ES
from finanzas.application.app.cifras_del_mes import nombre_mes
from finanzas.application.app.components import (
    grafico_saldo_proyectado,
    invalidar_datos,
    moneda,
    moneda_md,
    obtener_servicios,
    reportar_error,
    tabla_equivalente,
)
from finanzas.application.app.theme import rotulo
from finanzas.application.services.pagos_service import (
    DIA_ABONO_RETIRO,
    DIA_LIMITE_RETIRO,
    DIA_LIQUIDACION_FONDO,
    VistaDelPlan,
    es_compra_planeada,
    es_de_deuda,
    se_registra,
)
from finanzas.domain.enums import (
    EstadoPago,
    Necesidad,
    TipoCuenta,
    TipoMovimiento,
)
from finanzas.domain.plan import (
    Decision,
    MesDelPlan,
    Resolucion,
    fin_de_mes,
    mes_siguiente,
)

# ═══════════════════════════════════════════════════════════
# Plan de pagos: la lista del mes y cómo se ve el resto del año
#
# Lo primero es la lista: cada cosa que toca pagar, con su casilla.
# Marcar un cargo es decir «ya lo pagué»; marcar una deuda, un
# retiro del fondo, un gasto fijo o una compra planeada abre su
# registro, que es lo que de verdad los mueve. Pagar una parte o
# posponer está en el menú de cada renglón, y cada cambio rehace el
# plan. Lo que se guarda son esas decisiones y marcas, para no
# repetirlas.
# ═══════════════════════════════════════════════════════════

PAGAR = "Pagar"
PARTE = "Pagar una parte"
POSPONER = "Posponer"
PAGADO = "Pagado"
DECISION_DE = {
    PAGAR: Decision.PAGAR,
    PARTE: Decision.PARCIAL,
    POSPONER: Decision.POSPONER,
    PAGADO: Decision.PAGADO,
}
ETIQUETA_DE = {decision: etiqueta for etiqueta, decision in DECISION_DE.items()}


def _estado_actual(resolucion: Resolucion) -> str:
    """Lo que el plan está haciendo hoy con un concepto, como opción del selector."""
    if resolucion.ya_pagado:
        return PAGADO
    if resolucion.pagado <= 0 and resolucion.pospuesto > 0:
        return POSPONER
    if resolucion.pagado + 0.005 < resolucion.obligacion.monto:
        return PARTE
    return PAGAR


def _destino(resolucion: Resolucion, siguiente: str) -> str:
    """Qué pasa con un concepto este mes y, si queda algo, a dónde va."""
    if resolucion.ya_pagado:
        return "Ya está pagado: no sale de lo que tienes."
    partes = []
    if resolucion.pagado > 0:
        partes.append(f"Pagas {moneda_md(resolucion.pagado, decimales=2)}")
    if resolucion.pospuesto > 0:
        partes.append(
            f"pasan {moneda_md(resolucion.pospuesto, decimales=2)} a {siguiente}"
        )
    if resolucion.falta > 0:
        partes.append(
            f"no alcanza: faltan {moneda_md(resolucion.falta, decimales=2)}, que "
            f"quedan como deuda nueva a pagar en {siguiente}"
        )
    if not partes:
        return "Nada que pagar"
    texto = ", ".join(partes)
    return texto[0].upper() + texto[1:] + "."


def _mes_anterior(mes: date) -> date:
    indice = mes.year * 12 + mes.month - 2
    return date(indice // 12, indice % 12 + 1, 1)


def _clave_widget(prefijo: str, mes: date, clave: str) -> str:
    return f"{prefijo}_{mes:%Y-%m}_{clave}"


def _simulados() -> None:
    """
    Los ingresos y aportaciones que sólo existen en la simulación.

    El aguinaldo de diciembre, la aportación de cada mes al fondo: cosas
    que todavía no pasan y que el plan da por hechas. Se dan de alta y se
    quitan aquí; nunca se registran como movimientos.
    """
    servicios = obtener_servicios()
    simulados = servicios.pagos.simulados()
    st.caption(
        "Un **ingreso** suma a lo que tienes para pagar ese mes, el día que "
        "digas. Una **aportación** entra al fondo de ahorro y hace que tenga "
        "más para retirar después; no es dinero para pagar. Sin mes, se repite "
        "cada mes. Nada de esto se registra."
    )
    if simulados.empty:
        st.caption("Todavía no hay nada simulado.")
    else:
        for fila in simulados.itertuples():
            columnas = st.columns([4, 1])
            with columnas[0]:
                cuando = (
                    f"el {fila.dia} de {nombre_mes(fila.mes)}"
                    if fila.mes is not None
                    else f"cada mes, el día {fila.dia}"
                )
                destino = f" · al {fila.cuenta}" if fila.cuenta else ""
                tipo = "Aportación" if fila.tipo == "aportacion" else "Ingreso"
                st.markdown(
                    f"**{fila.concepto}** · {moneda_md(fila.monto, decimales=2)} · "
                    f"{tipo} {cuando}{destino}"
                )
            with columnas[1]:
                if st.button(
                    "Quitar", icon=":material/delete:", key=f"quitar_sim_{fila.id}"
                ):
                    servicios.pagos.eliminar_simulado(int(fila.id))
                    st.rerun()

    fondos = servicios.pagos.fondos()
    with st.form("nuevo_simulado", clear_on_submit=True, border=False):
        fila_1 = st.columns([1, 2, 1, 1])
        with fila_1[0]:
            tipo = st.selectbox("Tipo", ["Ingreso", "Aportación al fondo"])
        with fila_1[1]:
            concepto = st.text_input("Concepto", placeholder="Aguinaldo")
        with fila_1[2]:
            monto = st.number_input("Monto", min_value=0.0, step=100.0, format="%.2f")
        with fila_1[3]:
            dia = st.number_input("Día", min_value=1, max_value=31, value=30)
        fila_2 = st.columns(2)
        with fila_2[0]:
            mes = st.date_input(
                "Mes (vacío: cada mes)",
                value=None,
                format="DD/MM/YYYY",
                help="Cualquier día de ese mes. Vacío: se repite cada mes.",
            )
        with fila_2[1]:
            opciones_fondo = {f.cuenta: int(f.cuenta_id) for f in fondos.itertuples()}
            fondo = (
                st.selectbox("Fondo", list(opciones_fondo)) if opciones_fondo else None
            )
        if st.form_submit_button("Agregar", icon=":material/add:"):
            try:
                servicios.pagos.crear_simulado(
                    "aportacion" if tipo.startswith("Aportación") else "ingreso",
                    concepto,
                    monto,
                    int(dia),
                    mes,
                    opciones_fondo.get(fondo) if fondo else None,
                )
            except ValueError as error:
                reportar_error(error)
            else:
                st.rerun()


#: De dónde puede salir lo que se planea comprar.
OTRA_COSA = "Otra cosa"
DEL_SUPER = "Lista del súper"
DE_DESEOS = "Deseo"
DE_PROYECTO = "De un proyecto"


def _campos_de_compra(
    clave: str,
    concepto: str,
    monto: float,
    fecha: date,
    cuenta_id: int | None,
) -> dict[str, object]:
    """
    Los campos de una compra planeada: qué, cuánto, qué día y con qué.

    Van dentro de un formulario. La fecha decide el mes; la cuenta, qué
    dinero usa: los vales no tocan lo disponible y una tarjeta se paga en
    su fecha.
    """
    cuentas = {
        f"{c.cuenta} · {'debes' if c.saldo < 0 else 'hay'} "
        f"{moneda(abs(c.saldo), decimales=2)}": int(c.cuenta_id)
        for c in obtener_servicios().compras.cuentas().itertuples()
    }
    opciones = {"Sin decidir": None} | cuentas
    ids = list(opciones.values())
    arriba = st.columns([3, 1])
    with arriba[0]:
        concepto = st.text_input(
            "Descripción",
            value=concepto,
            placeholder="Regalo, viaje…",
            key=f"gasto_planeado_concepto_{clave}",
        )
    with arriba[1]:
        monto = st.number_input(
            "Monto",
            min_value=0.0,
            value=float(monto),
            step=100.0,
            format="%.2f",
            key=f"gasto_planeado_monto_{clave}",
        )
    abajo = st.columns(2)
    with abajo[0]:
        cuando = st.date_input(
            "Cuándo lo compras",
            value=fecha,
            format="DD/MM/YYYY",
            key=f"gasto_planeado_fecha_{clave}",
            help="Va al mes de esta fecha.",
        )
    with abajo[1]:
        con_que = st.selectbox(
            "Con qué lo pagas",
            list(opciones),
            index=ids.index(cuenta_id) if cuenta_id in ids else 0,
            key=f"gasto_planeado_cuenta_{clave}",
            help=(
                "Los vales no usan tu efectivo. Una tarjeta con día de corte y "
                "de pago se cobra en el mes en que toca pagarla."
            ),
        )
    return {
        "concepto": concepto,
        "monto": monto,
        "fecha": cuando,
        "cuenta_id": opciones[con_que],
    }


def _elegir_compra(mes: date) -> tuple[str, dict[str, object]]:
    """
    Qué se va a planear: algo escrito, una lista del súper, un deseo o algo
    de un proyecto. Devuelve una clave que cambia con lo elegido —para que
    el formulario se llene con ello— y los datos con que se llena.
    """
    compras = obtener_servicios().compras
    de_donde = st.segmented_control(
        "Qué quieres planear",
        [OTRA_COSA, DEL_SUPER, DE_DESEOS, DE_PROYECTO],
        default=OTRA_COSA,
        key=f"gasto_planeado_origen_{mes:%Y-%m}",
    )
    base = f"{mes:%Y-%m}"
    vacio = {"concepto": "", "monto": 0.0, "cuenta_id": None}

    if de_donde == DEL_SUPER:
        listas = {lista["nombre"]: lista for lista in compras.listas()}
        if not listas:
            st.caption("Arma tu lista en **Objetivos → Lista del súper**.")
            return base, vacio
        nombre = st.selectbox(
            "Lista", list(listas), key=f"gasto_planeado_lista_{mes:%Y-%m}"
        )
        lista = listas[nombre]
        return f"{base}_lista{lista['id']}", {
            "concepto": nombre,
            "monto": lista["total"],
            "cuenta_id": compras.cuenta_sugerida(del_super=True),
            "lista_id": lista["id"],
        }

    if de_donde in (DE_DESEOS, DE_PROYECTO):
        cosas = compras.por_comprar()
        if not cosas.empty:
            suelto = cosas["proyecto"] == ""
            cosas = cosas[suelto if de_donde == DE_DESEOS else ~suelto]
        if cosas.empty:
            st.caption(
                "No hay deseos por planear. Se agregan en **Objetivos → Lista de "
                "deseos**."
                if de_donde == DE_DESEOS
                else "No hay cosas por planear. Se agregan en **Objetivos → "
                "Proyectos**."
            )
            return base, vacio
        por_id = {int(c.id): c for c in cosas.itertuples()}
        elegida = st.selectbox(
            "Cuál",
            list(por_id),
            format_func=lambda i: (
                (f"{por_id[i].proyecto}: " if por_id[i].proyecto else "")
                + f"{por_id[i].nombre} · {moneda(por_id[i].costo, decimales=2)}"
            ),
            key=f"gasto_planeado_deseo_{mes:%Y-%m}_{de_donde}",
        )
        cosa = por_id[elegida]
        return f"{base}_deseo{elegida}", {
            "concepto": cosa.nombre,
            "monto": float(cosa.costo),
            "cuenta_id": compras.cuenta_sugerida(del_super=False),
            "deseo_id": elegida,
        }

    return base, vacio


def _gastos_planeados(mes: date) -> None:
    """
    Lo que se planea comprar en el mes: qué, cuánto, qué día y con qué.

    Entra al mes como algo que toca pagar, para ver cómo quedaría todo si
    se hace. Se registra al marcarla en la lista; de ahí en adelante es un
    movimiento y ya no se cambia aquí.
    """
    servicios = obtener_servicios()
    gastos = servicios.pagos.gastos_planeados(mes)
    gastos = gastos[gastos["movimiento_id"].isna()]
    hoy = date.today()
    with st.expander(
        f"Planear una compra en {nombre_mes(mes)}"
        + (f" ({len(gastos)})" if not gastos.empty else ""),
        icon=":material/shopping_cart:",
        expanded=not gastos.empty,
    ):
        st.caption(
            "Del súper, de tus deseos, de un proyecto o lo que escribas. La ves "
            "arriba, en la lista del mes; se registra hasta que la marcas."
        )
        for fila in gastos.itertuples():
            columnas = st.columns([5, 2, 2], vertical_alignment="center")
            with columnas[0]:
                st.markdown(
                    f"**{_escapar(fila.concepto)}** · "
                    f"{moneda_md(fila.monto, decimales=2)}"
                )
                st.caption(
                    " · ".join(
                        p
                        for p in (
                            _escapar(fila.origen),
                            f"el {fila.fecha:%d/%m}" if fila.fecha else "",
                            f"con {_escapar(fila.cuenta)}" if fila.cuenta else "",
                        )
                        if p
                    )
                )
            with columnas[1], st.popover("Cambiar", icon=":material/edit_calendar:"):
                with st.form(f"cambiar_gasto_planeado_{fila.id}", border=False):
                    datos = _campos_de_compra(
                        f"id{fila.id}",
                        fila.concepto,
                        fila.monto,
                        fila.fecha or max(mes, hoy),
                        None if pd.isna(fila.cuenta_id) else int(fila.cuenta_id),
                    )
                    if st.form_submit_button("Guardar", icon=":material/save:"):
                        try:
                            servicios.pagos.cambiar_gasto_planeado(
                                int(fila.id), mes, **datos
                            )
                        except ValueError as error:
                            reportar_error(error)
                        else:
                            _avisar_si_es_otro_mes(mes, datos["fecha"])
                            st.rerun()
            with columnas[2]:
                if st.button(
                    "Quitar",
                    icon=":material/delete:",
                    key=f"quitar_gasto_planeado_{fila.id}",
                ):
                    servicios.pagos.quitar_gasto_planeado(int(fila.id))
                    st.rerun()

        clave, propuesta = _elegir_compra(mes)
        with st.form(f"nuevo_gasto_planeado_{clave}", clear_on_submit=True):
            datos = _campos_de_compra(
                clave,
                propuesta["concepto"],
                propuesta["monto"],
                max(mes, hoy),
                propuesta["cuenta_id"],
            )
            if st.form_submit_button("Agregar al plan", icon=":material/add:"):
                try:
                    servicios.pagos.planear_gasto(
                        mes,
                        **datos,
                        deseo_id=propuesta.get("deseo_id"),
                        lista_id=propuesta.get("lista_id"),
                    )
                except ValueError as error:
                    reportar_error(error)
                else:
                    _avisar_si_es_otro_mes(mes, datos["fecha"])
                    st.rerun()


def _avisar_si_es_otro_mes(mes: date, fecha: object) -> None:
    """Una compra con fecha de otro mes no se ve en el que está abierto."""
    if isinstance(fecha, date) and (fecha.year, fecha.month) != (mes.year, mes.month):
        st.toast(f"Quedó en {nombre_mes(fecha)}.", icon=":material/event:")


def _retiro_simulado(mes: date, hoy: date, desde: date, final: date) -> None:
    """
    El fondo de ahorro en el mes: su aportación y el retiro que se simula.

    Sólo existe en el plan. La aportación del mes entra al fondo el día
    que toca y no es dinero para pagar, pero sí cuenta para el retiro de
    ese mes, que entra el mismo día 30 y suma a lo que entra ese mes. Se
    pide antes del 22; pasado, el campo se bloquea. Las cifras salen del
    día desde el que se armó el plan (`desde`); si se puede pedir, de hoy.
    """
    servicios = obtener_servicios()
    fondos = servicios.pagos.fondos(desde)
    if fondos.empty:
        return

    se_puede = servicios.pagos.puede_pedirse_retiro(mes, hoy)
    with st.container(border=True):
        st.markdown("**Fondo de ahorro este mes (simulado)**")
        st.caption(
            f"El retiro se pide antes del día {DIA_LIMITE_RETIRO} y entra el "
            f"{DIA_ABONO_RETIRO} de ese mes, junto con la aportación del mes: "
            "puedes retirar lo que tenga el fondo más esa aportación. No registra "
            "nada: es para ver cómo se pagaría todo mes a mes."
        )
        aportaciones = servicios.pagos.simulados_del_mes(mes, "aportacion", desde)
        for aportacion in aportaciones:
            st.caption(
                f"Entra al fondo: {aportacion['concepto']}, "
                f"{moneda_md(aportacion['monto'], decimales=2)} el "
                f"{aportacion['fecha']:%d/%m} (simulado)."
            )
        for cuenta, monto in servicios.pagos.liquidaciones_del_mes(mes, desde):
            st.success(
                f"En diciembre se liquida {cuenta}: lo que no retiraste, "
                f"{moneda_md(monto, decimales=2)}, entra como ingreso el "
                f"{min(DIA_LIQUIDACION_FONDO, fin_de_mes(mes).day)}/{mes:%m} y el "
                "fondo queda en cero (simulado).",
                icon=":material/savings:",
            )
        for fondo in fondos.itertuples():
            actual = servicios.pagos.retiro_simulado(mes, int(fondo.cuenta_id))
            columnas = st.columns([2, 1, 2])
            with columnas[0]:
                monto = st.number_input(
                    f"Retirar de {fondo.cuenta}",
                    min_value=0.0,
                    value=float(actual),
                    step=500.0,
                    format="%.2f",
                    disabled=not se_puede,
                    key=f"retiro_{mes:%Y-%m}_{fondo.cuenta_id}",
                    help=(
                        f"Hoy tiene {moneda_md(fondo.saldo, decimales=2)}; con las "
                        "aportaciones simuladas va creciendo mes a mes, y la "
                        "de este mes ya cuenta para retirar."
                    ),
                )
            with columnas[1]:
                st.markdown("&nbsp;")
                if st.button(
                    "Aplicar",
                    icon=":material/savings:",
                    disabled=not se_puede or round(monto, 2) == round(actual, 2),
                    key=f"aplicar_retiro_{mes:%Y-%m}_{fondo.cuenta_id}",
                ):
                    try:
                        servicios.pagos.fijar_retiro(
                            mes, int(fondo.cuenta_id), monto, hoy
                        )
                    except ValueError as error:
                        reportar_error(error)
                    else:
                        st.rerun()
            with columnas[2]:
                if not se_puede:
                    st.caption(
                        f"Ya pasó el {DIA_LIMITE_RETIRO}: este mes no se puede "
                        "pedir. Elige un mes siguiente."
                        if not actual
                        else f"Pedido a tiempo: entran {moneda_md(actual)} el "
                        f"{DIA_ABONO_RETIRO}."
                    )
                elif actual:
                    st.caption(
                        f"Entran {moneda_md(actual, decimales=2)} el "
                        f"{min(DIA_ABONO_RETIRO, fin_de_mes(mes).day)}/"
                        f"{mes:%m}."
                    )
        restante = servicios.pagos.fondo_restante(hasta=mes, hoy=desde)
        total = servicios.pagos.fondo_restante(hasta=final, hoy=desde)
        st.metric(
            "Queda en el fondo al cerrar este mes",
            moneda(restante, decimales=2),
            delta=f"{moneda(total, decimales=2)} al cierre de {nombre_mes(final)}",
            delta_color="off",
            delta_arrow="off",
            help="Lo de hoy, más las aportaciones simuladas, menos los retiros.",
        )


#: Lo que una casilla de deuda o de retiro deja pedido: registrar el
#: traspaso. Va por la sesión porque la casilla lo pide en su callback y
#: el diálogo sólo se puede abrir mientras corre la página.
POR_REGISTRAR = "plan_por_registrar"
AVISO_PLAN = "plan_aviso"


def _escapar(texto: str) -> str:
    """Un concepto como etiqueta de casilla: el markdown no lo debe leer."""
    for caracter in "\\`*_~[]#$":
        texto = texto.replace(caracter, f"\\{caracter}")
    return texto


def _id_de_deuda(clave: str) -> int:
    """La cuenta de una deuda del plan: «tarjeta:4», «exigible:4», «parcialidad:4:…»."""
    return int(clave.split(":")[1])


def _al_marcar(mes: date, clave: str, clave_widget: str) -> None:
    """
    La casilla de algo que no es deuda: marcarla es «ya lo pagué».

    Desmarcarla lo regresa a por pagar. Corre como callback, antes de la
    página, así que la lista ya sale con el cambio.
    """
    servicios = obtener_servicios()
    marcado = bool(st.session_state.get(clave_widget))
    try:
        if marcado:
            servicios.pagos.decidir(mes, clave, str(Decision.PAGADO))
        else:
            servicios.pagos.desmarcar_pagado(mes, clave)
    except ValueError as error:
        st.session_state[clave_widget] = not marcado
        st.session_state[AVISO_PLAN] = str(error)
        return
    for prefijo in ("decision", "parte"):
        st.session_state.pop(_clave_widget(prefijo, mes, clave), None)


def _pedir_registro(clave_widget: str, pedido: dict[str, object]) -> None:
    """
    La casilla de una deuda, un retiro, una compra o un gasto fijo.

    Abre su registro.

    No se tacha sola: lo pagado a una tarjeta lo dice el traspaso que se
    registra —baja lo que se debe—, y lo demás, su gasto. Eso lo hace el
    diálogo; si se cierra sin registrar, la casilla queda como estaba.
    """
    st.session_state[clave_widget] = False
    st.session_state[POR_REGISTRAR] = pedido


@st.dialog("Registrar el traspaso")
def _registrar_traspaso(pedido: dict[str, object]) -> None:
    """
    Registra de verdad el pago a una deuda o el retiro de un fondo.

    Es un traspaso entre cuentas propias, no un gasto: el gasto ya se
    contó cuando se cargó a la tarjeta. Al registrarlo baja lo que se
    debe —o lo que tiene el fondo— y la lista lo tacha.
    """
    servicios = obtener_servicios()
    catalogos = servicios.catalogos.opciones_captura()
    origen_fijo = pedido.get("origen_id")
    destino_fijo = pedido.get("destino_id")
    cuentas = {
        str(fila.nombre): int(fila.id)
        for fila in catalogos["cuentas"].itertuples()
        if TipoCuenta(fila.tipo).es_liquida
        and int(fila.id) not in (origen_fijo, destino_fijo)
    }
    traspasos = catalogos["categorias"][
        catalogos["categorias"]["tipo"] == str(TipoMovimiento.TRANSFERENCIA)
    ]

    st.markdown(f"**{_escapar(str(pedido['concepto']))}**")
    if not cuentas or traspasos.empty:
        st.warning(
            "Falta una cuenta de la que salga el dinero o una categoría de "
            "traspaso en **Ajustes → Catálogos**.",
            icon=":material/warning:",
        )
        return

    if origen_fijo is None:
        elegida = st.selectbox("Sale de", list(cuentas), key="traspaso_origen")
        origen, destino = cuentas[elegida], int(destino_fijo)
    else:
        elegida = st.selectbox("Entra a", list(cuentas), key="traspaso_destino")
        origen, destino = int(origen_fijo), cuentas[elegida]
    monto = st.number_input(
        "Monto",
        min_value=0.01,
        value=max(float(pedido["monto"]), 0.01),
        step=100.0,
        format="%.2f",
        key="traspaso_monto",
    )
    fecha = st.date_input(
        "Fecha",
        value=date.today(),
        max_value=date.today(),
        format="DD/MM/YYYY",
        key="traspaso_fecha",
    )
    st.caption("Se registra como un traspaso entre tus cuentas: no es un gasto más.")
    if st.button("Registrar", type="primary", icon=":material/check:"):
        try:
            servicios.movimientos.registrar(
                fecha=fecha,
                tipo=str(TipoMovimiento.TRANSFERENCIA),
                monto=float(monto),
                categoria_id=int(traspasos.iloc[0]["id"]),
                cuenta_id=origen,
                cuenta_destino_id=destino,
                descripcion=str(pedido["descripcion"]),
            )
        except ValueError as error:
            reportar_error(error)
        else:
            invalidar_datos()
            st.rerun()


@st.dialog("Registrar el pago")
def _registrar_gasto(pedido: dict[str, object]) -> None:
    """
    Registra una compra planeada o un gasto fijo, con lo que ya se sabe.

    Se puede corregir lo que cambió al pagar: cuánto fue, con qué se pagó
    y qué día. Si el gasto ya estaba registrado —a mano o importado del
    banco—, se marca sin registrarlo otra vez.
    """
    servicios = obtener_servicios()
    clave = str(pedido["clave"])
    cuentas = {
        str(c.cuenta): int(c.cuenta_id)
        for c in servicios.compras.cuentas().itertuples()
    }
    catalogo = servicios.catalogos.opciones_captura()["categorias"]
    categorias = {
        str(c.nombre): int(c.id)
        for c in catalogo[catalogo["tipo"] == str(TipoMovimiento.GASTO)].itertuples()
    }

    def lugar(opciones: dict[str, int], elegido: object) -> int | None:
        valores = list(opciones.values())
        return valores.index(elegido) if elegido in valores else None

    st.markdown(f"**{_escapar(str(pedido['concepto']))}**")
    monto = st.number_input(
        "Cuánto fue",
        min_value=0.01,
        value=max(float(pedido["monto"]), 0.01),
        step=100.0,
        format="%.2f",
        key=f"compra_monto_{clave}",
    )
    cuenta = st.selectbox(
        "Con qué pagaste",
        list(cuentas),
        index=lugar(cuentas, pedido["cuenta_id"]),
        placeholder="Elige una cuenta",
        key=f"compra_cuenta_{clave}",
    )
    categoria = st.selectbox(
        "Categoría",
        list(categorias),
        index=lugar(categorias, pedido["categoria_id"]),
        placeholder="Elige una categoría",
        key=f"compra_categoria_{clave}",
    )
    necesidades = [str(Necesidad.ESENCIAL), str(Necesidad.DESEO)]
    necesidad = st.segmented_control(
        "Necesidad",
        necesidades,
        default=pedido["necesidad"],
        key=f"compra_necesidad_{clave}",
    )
    fecha = st.date_input(
        "Fecha",
        value=date.today(),
        max_value=date.today(),
        format="DD/MM/YYYY",
        key=f"compra_fecha_{clave}",
    )
    st.caption(
        "Se registra como un gasto, con las etiquetas "
        f"**{_escapar(str(pedido['etiquetas']))}**, y la lista lo tacha sola."
    )
    columnas = st.columns(2)
    with columnas[0]:
        registrar = st.button(
            "Registrar",
            type="primary",
            icon=":material/check:",
            disabled=cuenta is None or categoria is None,
            width="stretch",
        )
    with columnas[1]:
        solo_marcar = st.button(
            "Ya estaba registrado",
            help="Lo tacha sin registrar otro gasto.",
            width="stretch",
        )
    if not (registrar or solo_marcar):
        return
    try:
        if registrar:
            servicios.compras.registrar(
                clave,
                fecha=fecha,
                monto=float(monto),
                cuenta_id=cuentas[cuenta],
                categoria_id=categorias[categoria],
                necesidad=necesidad or str(pedido["necesidad"]),
            )
        else:
            servicios.pagos.decidir(pedido["mes"], clave, str(Decision.PAGADO))
    except ValueError as error:
        reportar_error(error)
    else:
        invalidar_datos()
        st.rerun()


def _renglon(
    clave_widget: str,
    concepto: str,
    monto: str,
    detalle: str,
    hecho: bool,
    *,
    al_marcar: Callable[..., None] | None = None,
    args: tuple = (),
    bloqueado: bool = False,
    ayuda: str | None = None,
    opciones: Callable[[], None] | None = None,
) -> None:
    """
    Un renglón de la lista: casilla, concepto, monto y lo que hay que saber.

    Lo hecho sale tachado y en gris; lo pendiente, con un menú para pagar
    una parte o posponerlo.
    """
    with st.container(key=f"plan_{'hecho' if hecho else 'pendiente'}_{clave_widget}"):
        columnas = st.columns([12, 3, 1], vertical_alignment="center", gap="small")
        with columnas[0]:
            etiqueta = _escapar(concepto)
            # Sin `value` si la casilla ya existe: lo manda la sesión, y
            # pasarlo otra vez hace que Streamlit avise.
            inicial = {} if clave_widget in st.session_state else {"value": hecho}
            st.checkbox(
                f"~~{etiqueta}~~" if hecho else etiqueta,
                key=clave_widget,
                on_change=al_marcar,
                args=args,
                disabled=bloqueado,
                help=ayuda,
                **inicial,
            )
            if detalle:
                st.caption(detalle)
        with columnas[1]:
            st.markdown(
                f'<div class="plan-monto">{html.escape(monto)}</div>',
                unsafe_allow_html=True,
            )
        with columnas[2]:
            if opciones is not None:
                with st.popover(
                    "", icon=":material/more_horiz:", help="Pagar una parte o posponer"
                ):
                    opciones()


def _opciones(
    mes: date,
    resolucion: Resolucion,
    destino: str,
    decidido: tuple[str, float | None] | None,
    en_curso: bool,
) -> None:
    """
    Qué hacer con un concepto: pagarlo, pagar una parte o posponerlo.

    `en_curso` dice si es el mes de hoy visto con lo registrado: entonces
    al pagar una parte se guarda cuánto se debe, para que lo que se abone
    después cuente para esa parte.

    El selector enseña lo que el usuario decidió, si decidió algo, y no
    lo que resulta de ello: pagar «una parte» de 4,000 por 4,000 sigue
    siendo lo que eligió, y deducirlo del pago lo devolvería a «Pagar» y
    le escondería el campo del monto. «Ya lo pagué» no está aquí: es la
    casilla.
    """
    servicios = obtener_servicios()
    obligacion = resolucion.obligacion
    se_puede = obligacion.puede_posponerse(fin_de_mes(mes))
    if decidido is not None and Decision(decidido[0]) != Decision.PAGADO:
        actual = ETIQUETA_DE[Decision(decidido[0])]
    else:
        actual = _estado_actual(resolucion)
    opciones = [PAGAR, PARTE] + ([POSPONER] if se_puede else [])
    if actual not in opciones:
        actual = PAGAR
    monto_decidido = (
        float(decidido[1])
        if decidido is not None and decidido[1] is not None
        else float(resolucion.pagado)
    )

    elegido = st.segmented_control(
        "Qué hacer",
        opciones,
        default=actual,
        key=_clave_widget("decision", mes, obligacion.clave),
    )
    monto_parte = None
    if elegido == PARTE:
        monto_parte = st.number_input(
            "Cuánto pagas ahora",
            min_value=0.0,
            max_value=float(obligacion.monto),
            value=min(monto_decidido, float(obligacion.monto)),
            step=100.0,
            format="%.2f",
            key=_clave_widget("parte", mes, obligacion.clave),
        )
        if resolucion.pagado + 0.005 < monto_decidido:
            st.caption(
                f"Sólo alcanza para {moneda_md(resolucion.pagado, decimales=2)}."
            )
    st.caption(f"{resolucion.razon} · {destino}")
    if not se_puede:
        st.caption("Este no se puede posponer.")

    if elegido is None:
        return
    cambio_decision = elegido != actual
    cambio_monto = (
        elegido == PARTE
        and monto_parte is not None
        and abs(monto_parte - monto_decidido) > 0.005
    )
    if not (cambio_decision or cambio_monto):
        return

    try:
        servicios.pagos.decidir(
            mes,
            obligacion.clave,
            str(DECISION_DE[elegido]),
            monto_parte if elegido == PARTE else None,
            base=float(obligacion.monto) if en_curso else None,
        )
    except ValueError as error:
        reportar_error(error)
        return
    for prefijo in ("decision", "parte"):
        st.session_state.pop(_clave_widget(prefijo, mes, obligacion.clave), None)
    st.rerun()


def _detalle(resolucion: Resolucion, actual: str, destino: str) -> str:
    """La línea gris bajo el concepto: de dónde viene, cuándo vence, qué pasa."""
    obligacion = resolucion.obligacion
    partes = [obligacion.origen]
    if obligacion.vence is not None:
        cuando = "el" if es_compra_planeada(obligacion.clave) else "vence"
        partes.append(f"{cuando} {obligacion.vence:%d/%m}")
    if resolucion.aparte:
        return " · ".join([*partes, obligacion.aparte]).replace("$", "\\$")
    if obligacion.arrastrada:
        partes.append("viene del mes anterior")
    if resolucion.manual:
        partes.append(f"decidiste: {actual.lower()}")
    if (
        resolucion.pospuesto > 0
        or resolucion.falta > 0
        or (0 < resolucion.pagado + 0.005 < obligacion.monto)
    ):
        partes.append(destino)
    return " · ".join(partes)


def _monto_de(resolucion: Resolucion) -> str:
    """Lo que se paga del concepto; si es una parte, de cuánto."""
    total = resolucion.obligacion.monto
    if resolucion.aparte:
        return moneda(total, decimales=2)
    if 0 < resolucion.pagado + 0.005 < total:
        return (
            f"{moneda(resolucion.pagado, decimales=2)} de {moneda(total, decimales=2)}"
        )
    return moneda(total, decimales=2)


def _lista_del_mes(
    mes_plan: MesDelPlan,
    siguiente: str,
    hoy: date,
    en_curso: bool,
) -> None:
    """
    La lista del mes: lo pendiente arriba, lo hecho abajo y tachado.

    Lo pendiente es cada concepto del plan sin pagar, y los retiros del
    fondo que se simulan. Lo hecho es lo marcado como pagado y, en el mes
    en curso, lo que ya dicen los registros: los cargos fijos pagados, los
    traspasos a una deuda y lo que se retiró del fondo. Una deuda o un
    retiro no se marcan: se registra el traspaso, que es lo que los mueve.
    Una compra planeada y un gasto fijo tampoco: se registra el gasto.
    """
    servicios = obtener_servicios()
    mes = mes_plan.mes
    decisiones = servicios.pagos.decisiones(mes)
    por_registrar = servicios.compras.por_registrar(
        r.obligacion.clave for r in mes_plan.resoluciones
    )
    registrados = servicios.pagos.registrados()

    pendientes: list[Callable[[], None]] = []
    hechos: list[Callable[[], None]] = []
    anteriores: list[Callable[[], None]] = []

    def de_resolucion(resolucion: Resolucion) -> Callable[[], None]:
        obligacion = resolucion.obligacion
        clave_widget = _clave_widget("hecho", mes, obligacion.clave)
        destino = _destino(resolucion, siguiente)
        decidido = decisiones.get(obligacion.clave)
        actual = (
            ETIQUETA_DE[Decision(decidido[0])]
            if decidido is not None
            else _estado_actual(resolucion)
        )
        if registrado := registrados.get(obligacion.clave):
            return lambda: _renglon(
                f"{clave_widget}_registrado",
                obligacion.concepto,
                moneda(obligacion.monto, decimales=2),
                f"{obligacion.origen} · registrado el {registrado:%d/%m}",
                True,
                bloqueado=True,
                ayuda="Lo dice el movimiento que registraste.",
            )
        if resolucion.ya_pagado:
            if se_registra(obligacion.clave):
                # La casilla pendiente quedó en falso al abrir el registro.
                clave_widget += "_marcado"
            return lambda: _renglon(
                clave_widget,
                obligacion.concepto,
                moneda(obligacion.monto, decimales=2),
                f"{obligacion.origen} · marcado como pagado",
                True,
                al_marcar=_al_marcar,
                args=(mes, obligacion.clave, clave_widget),
                ayuda="Desmárcalo si todavía no lo pagas.",
            )
        registro = por_registrar.get(obligacion.clave)
        if registro is not None:
            registro |= {"mes": mes}
        if resolucion.aparte:
            return lambda: _renglon(
                clave_widget,
                obligacion.concepto,
                _monto_de(resolucion),
                _detalle(resolucion, actual, destino),
                False,
                al_marcar=_pedir_registro,
                args=(clave_widget, registro),
                ayuda="Márcalo al comprarlo: se abre para registrarlo. No usa "
                "el efectivo del mes.",
            )
        if es_de_deuda(obligacion.clave):
            pedido = {
                "concepto": obligacion.concepto,
                "descripcion": f"Pago de {obligacion.concepto}",
                "monto": float(resolucion.pagado or obligacion.monto),
                "destino_id": _id_de_deuda(obligacion.clave),
            }
            return lambda: _renglon(
                clave_widget,
                obligacion.concepto,
                _monto_de(resolucion),
                _detalle(resolucion, actual, destino),
                False,
                al_marcar=_pedir_registro,
                args=(clave_widget, pedido),
                bloqueado=not en_curso,
                ayuda=(
                    "Márcalo al pagar: registras el traspaso a esta cuenta y lo "
                    "que debes baja. También baja si verificas el saldo de la "
                    "cuenta en Saldos y deudas."
                    if en_curso
                    else "Se marca cuando llegue el mes y lo pagues."
                ),
                opciones=lambda: _opciones(
                    mes, resolucion, destino, decidido, en_curso
                ),
            )
        return lambda: _renglon(
            clave_widget,
            obligacion.concepto,
            _monto_de(resolucion),
            _detalle(resolucion, actual, destino),
            False,
            al_marcar=_al_marcar if registro is None else _pedir_registro,
            args=(mes, obligacion.clave, clave_widget)
            if registro is None
            else (clave_widget, registro),
            ayuda="Márcalo cuando lo pagues."
            if registro is None
            else "Márcalo al pagarlo: se abre para registrarlo.",
            opciones=lambda: _opciones(mes, resolucion, destino, decidido, en_curso),
        )

    for resolucion in mes_plan.resoluciones:
        renglon = de_resolucion(resolucion)
        if resolucion.ya_pagado:
            hechos.append(renglon)
        elif resolucion.obligacion.del_mes_anterior:
            anteriores.append(renglon)
        else:
            pendientes.append(renglon)

    # Los retiros del fondo que se simulan este mes: un paso del plan.
    for fondo in servicios.pagos.fondos(hoy).itertuples():
        simulado = servicios.pagos.retiro_simulado(mes, int(fondo.cuenta_id))
        if not simulado:
            continue
        retirado = (
            servicios.pagos.retirado_del_fondo(mes, int(fondo.cuenta_id), hoy)
            if en_curso
            else 0.0
        )
        clave_widget = _clave_widget("hecho_retiro", mes, str(fondo.cuenta_id))
        concepto = f"Retirar de {fondo.cuenta}"
        if retirado + 0.005 >= simulado:
            hechos.append(
                lambda c=concepto, w=clave_widget, r=retirado: _renglon(
                    w,
                    c,
                    moneda(r, decimales=2),
                    "Ya lo retiraste",
                    True,
                    bloqueado=True,
                )
            )
            continue
        falta = round(simulado - retirado, 2)
        pedido = {
            "concepto": concepto,
            "descripcion": f"Retiro de {fondo.cuenta}",
            "monto": falta,
            "origen_id": int(fondo.cuenta_id),
        }
        pendientes.append(
            lambda c=concepto, w=clave_widget, f=falta, p=pedido, r=retirado: _renglon(
                w,
                c,
                moneda(f, decimales=2),
                "Paso del plan · se pide antes del "
                f"{DIA_LIMITE_RETIRO} y entra el {DIA_ABONO_RETIRO}"
                + (f" · ya retiraste {moneda_md(r, decimales=2)}" if r else ""),
                False,
                al_marcar=_pedir_registro,
                args=(w, p),
                bloqueado=not en_curso,
                ayuda="Márcalo al retirar: registras el traspaso desde el fondo.",
            )
        )

    # Lo que los registros ya dicen que se pagó este mes.
    if en_curso:
        calendario = servicios.pagos.calendario(mes, hoy)
        if not calendario.empty:
            for cargo in calendario[
                calendario["estado"] == str(EstadoPago.PAGADO)
            ].itertuples():
                pagado_el = (
                    f"pagado el {pd.Timestamp(cargo.pagado_el):%d/%m}"
                    if pd.notna(cargo.pagado_el)
                    else "pagado"
                )
                hechos.append(
                    lambda c=cargo, t=pagado_el: _renglon(
                        f"fijo_pagado_{c.id}_{c.fecha}",
                        str(c.servicio),
                        moneda(float(c.monto), decimales=2),
                        f"{c.clase} · {t}",
                        True,
                        bloqueado=True,
                        ayuda="Lo dice el movimiento que registraste.",
                    )
                )
        for pago in servicios.pagos.pagos_a_deudas(mes, hoy).itertuples():
            hechos.append(
                lambda p=pago: _renglon(
                    f"pago_deuda_{p.id}",
                    f"Pago de {p.cuenta_destino}",
                    moneda(float(p.monto), decimales=2),
                    f"Desde {p.cuenta} el {p.fecha:%d/%m}",
                    True,
                    bloqueado=True,
                    ayuda="Lo dice el traspaso que registraste.",
                )
            )

    total = len(pendientes) + len(anteriores) + len(hechos)
    if not total:
        st.success(
            f"No hay nada por pagar en {nombre_mes(mes)}.",
            icon=":material/check_circle:",
        )
        return

    st.progress(
        len(hechos) / total,
        text=f"{len(hechos)} de {total} hechos",
    )

    aviso = st.session_state.pop(AVISO_PLAN, None)
    if aviso:
        st.warning(aviso, icon=":material/warning:")

    with st.container(border=True, key="plan_lista"):
        if anteriores:
            st.markdown(f"**¿Ya pagaste esto de {nombre_mes(_mes_anterior(mes))}?**")
            st.caption(
                "No hay registro de que lo hayas pagado. Si ya lo pagaste, márcalo; "
                "si no, decide en ⋯ si lo pagas ahora, una parte o lo pospones."
            )
            for renglon in anteriores:
                renglon()
            if pendientes:
                st.markdown(f"**Lo de {nombre_mes(mes)}**")
        for renglon in pendientes:
            renglon()
        for renglon in hechos:
            renglon()

    pedido = st.session_state.pop(POR_REGISTRAR, None)
    if pedido and "clave" in pedido:
        _registrar_gasto(pedido)
    elif pedido:
        _registrar_traspaso(pedido)


#: La clave del selector de año: la página la lee antes de armar el plan,
#: para proyectarlo justo hasta el diciembre de ese año.
CLAVE_ANIO = "plan_anio"


def anios_del_plan(hoy: date, desde: date) -> list[int]:
    """Los años que se pueden planear: el del arranque, el de hoy y el siguiente."""
    return sorted({desde.year, hoy.year, hoy.year + 1})


def anio_elegido(hoy: date, desde: date) -> int:
    """El año que se está planeando; si no se ha elegido, el de hoy."""
    elegido = st.session_state.get(CLAVE_ANIO)
    anios = anios_del_plan(hoy, desde)
    if elegido is not None and int(elegido) in anios:
        return int(elegido)
    return hoy.year


def _clave_mes(vista: VistaDelPlan, anio: int) -> str:
    """La clave del selector de mes de un año del plan."""
    return f"plan_mes_{vista.desde:%Y-%m-%d}_{anio}"


def _meses_del_anio(
    vista: VistaDelPlan, hoy: date, anio: int
) -> tuple[list[MesDelPlan], list[str], str]:
    """
    Los meses del año elegido, sus nombres y cuál se abre.

    Con lo planeado arranca en el mes anterior; se abre en el de hoy, o
    en enero si el año es otro. Un año sin meses por planear muestra el
    último del plan.
    """
    del_anio = [m for m in vista.meses if m.mes.year == anio] or vista.meses[-1:]
    nombres = [MESES_ES[m.mes.month - 1] for m in del_anio]
    actual = date(hoy.year, hoy.month, 1)
    defecto = next(
        (n for n, m in zip(nombres, del_anio, strict=True) if m.mes == actual),
        nombres[0],
    )
    return del_anio, nombres, defecto


def mes_elegido(vista: VistaDelPlan, hoy: date, anio: int) -> MesDelPlan | None:
    """
    El mes que está abierto en la lista del plan.

    La página lo lee antes de dibujar las cifras de arriba, para que
    sigan al mes que se está planeando. Al salir de la página el selector
    se olvida, y al volver se abre otra vez el mes de hoy.
    """
    if not vista.meses:
        return None
    del_anio, nombres, defecto = _meses_del_anio(vista, hoy, anio)
    elegido = st.session_state.get(_clave_mes(vista, anio)) or defecto
    if elegido not in nombres:
        elegido = defecto
    return del_anio[nombres.index(elegido)]


def dibujar_plan(vista: VistaDelPlan, hoy: date, anio: int) -> None:
    """
    El plan del año: la lista de cada mes para ir tachando y cómo termina.

    Se planea por año: arriba se elige cuál, y el plan llega hasta su
    diciembre. La lista es lo principal; lo demás —ajustar el plan, la
    proyección— está a un clic, sin competir con ella.
    """
    servicios = obtener_servicios()
    plan = vista.meses
    if not plan:
        st.info("No hay nada que planear todavía.", icon=":material/info:")
        return

    anios = [str(a) for a in anios_del_plan(hoy, vista.desde)]
    st.segmented_control(
        "Año",
        anios,
        default=str(anio),
        key=CLAVE_ANIO,
        label_visibility="collapsed",
        help="El plan llega hasta diciembre del año que elijas.",
    )

    flujo = servicios.pagos.flujo_del_plan(plan, vista.desde)
    final = nombre_mes(plan[-1].mes)
    actual = date(hoy.year, hoy.month, 1)

    pestana_lista, pestana_anio = st.tabs(["Lista del mes", f"Cómo termina {anio}"])

    with pestana_lista:
        if not any(m.mes.year == anio for m in plan):
            st.info(f"{anio} ya no tiene meses por planear.", icon=":material/info:")
        del_anio, nombres, defecto = _meses_del_anio(vista, hoy, anio)
        elegido_nombre = (
            st.segmented_control(
                "Mes",
                nombres,
                default=defecto,
                key=_clave_mes(vista, anio),
                label_visibility="collapsed",
            )
            or defecto
        )
        del_mes = del_anio[nombres.index(elegido_nombre)]
        elegido_nombre = nombre_mes(del_mes.mes)
        # Lo pospuesto en diciembre pasa a enero aunque el año planeado
        # termine ahí.
        siguiente = nombre_mes(mes_siguiente(del_mes.mes))
        en_curso = vista.con_lo_registrado and del_mes.mes == actual

        if del_mes.mes < actual:
            st.info(
                f"{elegido_nombre.capitalize()} ya pasó y lo ves como lo "
                "planeaste, desde su día 1. Marca lo que sí pagaste. Para ver lo "
                "que de verdad tienes, elige «Con lo registrado» en Ajustes del "
                "plan.",
                icon=":material/history:",
            )

        # Con qué se cuenta ese mes lo dicen las cifras de arriba, que
        # siguen al mes abierto; aquí sólo lo que pasa al siguiente.
        if del_mes.pospuesto:
            st.caption(
                f"Pospones {moneda_md(del_mes.pospuesto)} a {siguiente}"
                + (
                    f", y pasan {moneda_md(del_mes.falta)} que no alcanzaron."
                    if del_mes.falta
                    else "."
                )
            )

        _lista_del_mes(del_mes, siguiente, hoy, en_curso)

        en_rojo = flujo[flujo["saldo"] < 0] if not flujo.empty else flujo
        if not en_rojo.empty:
            dia = en_rojo.iloc[0]
            st.warning(
                f"El {dia['fecha']:%d/%m} tu saldo quedaría en "
                f"{moneda_md(float(dia['saldo']), decimales=2)}: ese día sale más "
                "de lo que ha entrado. Pospón algo o muévelo después de tu nómina.",
                icon=":material/trending_down:",
            )

        decisiones = servicios.pagos.decisiones(del_mes.mes)
        if decisiones and st.button(
            f"Volver {elegido_nombre} a lo sugerido",
            icon=":material/restart_alt:",
            help="Olvida lo que decidiste y lo que marcaste este mes.",
        ):
            servicios.pagos.olvidar_decisiones(del_mes.mes)
            for resolucion in del_mes.resoluciones:
                for prefijo in ("decision", "parte", "hecho"):
                    st.session_state.pop(
                        _clave_widget(
                            prefijo, del_mes.mes, resolucion.obligacion.clave
                        ),
                        None,
                    )
            st.rerun()

        # ── Ajustar el plan ──────────────────────────────
        rotulo(f"Ajustar el plan de {elegido_nombre}")
        _retiro_simulado(del_mes.mes, hoy, vista.desde, plan[-1].mes)
        _gastos_planeados(del_mes.mes)
        with st.expander(
            "Lo que la simulación supone: ingresos y aportaciones",
            icon=":material/science:",
        ):
            _simulados()

    with pestana_anio:
        _proyeccion(plan, vista, flujo, final)


def _proyeccion(
    plan: list[MesDelPlan], vista: VistaDelPlan, flujo: pd.DataFrame, final: str
) -> None:
    """Cómo termina el año con este plan: el cierre, el saldo día a día y cada mes."""
    servicios = obtener_servicios()
    cierre = servicios.pagos.cierre_del_plan(plan)

    with st.container(horizontal=True):
        st.metric(
            f"Terminas {final} con",
            moneda(cierre["neto"]),
            delta="en positivo" if cierre["neto"] >= 0 else "en negativo",
            delta_color="normal" if cierre["neto"] >= 0 else "inverse",
            delta_arrow="off",
            border=True,
            help="Efectivo al cierre menos lo que seguirías debiendo.",
        )
        st.metric(
            "Efectivo al cierre",
            moneda(cierre["efectivo"]),
            delta=f"al {flujo['fecha'].max():%d/%m/%Y}" if not flujo.empty else "—",
            delta_color="off",
            delta_arrow="off",
            border=True,
        )
        st.metric(
            "Seguirías debiendo",
            moneda(cierre["deudas"]),
            delta="lo pospuesto y lo que no alcanzó",
            delta_color="off",
            delta_arrow="off",
            border=True,
        )
        st.metric(
            "Intereses por posponer",
            moneda(cierre["intereses"]),
            delta="en todo el plan",
            delta_color="off",
            delta_arrow="off",
            border=True,
        )
        st.metric(
            "Queda en el fondo",
            moneda(servicios.pagos.fondo_restante(hasta=plan[-1].mes, hoy=vista.desde)),
            delta="tras la liquidación de diciembre",
            delta_color="off",
            delta_arrow="off",
            border=True,
            help=(
                "Lo que tiene hoy el fondo, más las aportaciones simuladas, menos "
                "lo que simulaste retirar."
            ),
        )

    rotulo("Tu saldo, día por día")
    if flujo.empty:
        st.caption("Sin movimientos proyectados.")
    else:
        st.altair_chart(grafico_saldo_proyectado(flujo))
        tabla_equivalente(
            flujo.rename(
                columns={
                    "fecha": "Fecha",
                    "concepto": "Concepto",
                    "origen": "De dónde",
                    "entra": "Entra",
                    "sale": "Sale",
                    "saldo": "Saldo",
                }
            ),
            etiqueta="Ver el calendario completo: qué día entra y sale cuánto",
        )

    rotulo(f"Mes por mes hasta {final}")
    st.dataframe(
        pd.DataFrame(
            [
                {
                    "mes": nombre_mes(m.mes),
                    "empiezas": m.efectivo_inicial,
                    "entra": m.ingresos,
                    "tienes": m.disponible,
                    "a_pagar": m.a_pagar,
                    "balance": m.balance,
                    "pospones": m.pospuesto,
                    "intereses": m.intereses,
                }
                for m in plan
            ]
        ),
        hide_index=True,
        column_config={
            "mes": st.column_config.TextColumn("Mes", pinned=True),
            "empiezas": st.column_config.NumberColumn("Empiezas con", format="$%.0f"),
            "entra": st.column_config.NumberColumn("Entra", format="$%.0f"),
            "tienes": st.column_config.NumberColumn(
                "Tienes para pagar", format="$%.0f"
            ),
            "a_pagar": st.column_config.NumberColumn(
                "Vas a pagar",
                format="$%.0f",
                help="Lo que decidiste y lo que no se pospone, alcance o no.",
            ),
            "balance": st.column_config.NumberColumn(
                "Te queda / falta",
                format="$%.0f",
                help="Tienes menos lo que vas a pagar. Negativo: lo que falta.",
            ),
            "pospones": st.column_config.NumberColumn("Pospones", format="$%.0f"),
            "intereses": st.column_config.NumberColumn("Intereses", format="$%.0f"),
        },
    )
    st.caption(
        "El plan sólo cuenta lo que tienes registrado o configurado: tus "
        "ingresos fijos, tus gastos fijos, las parcialidades, lo que debes y los "
        "gastos que planees en cada mes. No supone cuánto más vas a gastar. La "
        "tasa de cada tarjeta y hasta cuándo se puede posponer cada deuda se "
        "ponen en **Saldos y deudas → Por pagar**; los gastos e ingresos fijos, "
        "en **Fijos y deudas**."
    )
