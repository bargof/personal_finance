from __future__ import annotations

from datetime import date
from typing import Any

import pandas as pd

from finanzas.api.cifras import cifras_del_mes, cifras_planeadas, nombre_mes, pesos
from finanzas.api.serializar import filas
from finanzas.api.servicios import Servicios
from finanzas.application.services.pagos_service import (
    DIA_ABONO_RETIRO,
    DIA_LIMITE_RETIRO,
    VistaDelPlan,
    es_de_deuda,
)
from finanzas.domain.enums import EstadoPago
from finanzas.domain.plan import (
    Decision,
    MesDelPlan,
    Resolucion,
    fin_de_mes,
    mes_siguiente,
)

# ═══════════════════════════════════════════════════════════
# El plan como lista para el teléfono
#
# Cada mes trae sus renglones ya acomodados —lo que quedó del
# mes anterior, lo pendiente y lo hecho— con las mismas reglas
# que `application/app/plan_de_pagos.py`. Cada renglón dice qué
# hace su casilla: marcar como pagado, desmarcarlo, o registrar
# el traspaso si es una deuda o un retiro, que no se marcan solos.
# ═══════════════════════════════════════════════════════════

Datos = dict[str, Any]

ANTERIOR, PENDIENTE, HECHO = "anterior", "pendiente", "hecho"
MARCAR, DESMARCAR, TRASPASO, NINGUNA = "marcar", "desmarcar", "traspaso", "ninguna"


def primer_dia(hoy: date) -> date:
    return date(hoy.year, hoy.month, 1)


def mes_actual(vista: VistaDelPlan, hoy: date) -> MesDelPlan | None:
    """El mes de hoy dentro del plan; None si el plan no lo trae."""
    return next((m for m in vista.meses if m.mes == primer_dia(hoy)), None)


def es_en_curso(vista: VistaDelPlan, mes: date, hoy: date) -> bool:
    """Si es el mes de hoy visto con lo registrado, no una simulación."""
    return vista.con_lo_registrado and mes == primer_dia(hoy)


def _lo_que_hace(r: Resolucion) -> str:
    """Lo que el plan está haciendo hoy con un concepto."""
    if r.ya_pagado:
        return str(Decision.PAGADO)
    if r.pagado <= 0 and r.pospuesto > 0:
        return str(Decision.POSPONER)
    if r.pagado + 0.005 < r.obligacion.monto:
        return str(Decision.PARCIAL)
    return str(Decision.PAGAR)


def _destino(r: Resolucion, siguiente: str) -> str:
    """Qué pasa con lo que no se paga completo; vacío si se paga todo."""
    partes = []
    if r.pospuesto > 0:
        partes.append(f"pasan {pesos(r.pospuesto)} a {siguiente}")
    if r.falta > 0:
        partes.append(f"no alcanza: faltan {pesos(r.falta)}")
    return ", ".join(partes)


def _renglon(
    identificador: str,
    concepto: str,
    monto: float,
    detalle: str,
    seccion: str,
    accion: str,
    **extra: Any,
) -> Datos:
    base: Datos = {
        "id": identificador,
        "clave": None,
        "concepto": concepto,
        "monto": round(float(monto), 2),
        "a_pagar": round(float(monto), 2),
        "detalle": detalle,
        "razon": "",
        "seccion": seccion,
        "accion": accion,
        "opciones": [],
        "decision": None,
        "decidido_a_mano": False,
        "parte": None,
        "traspaso": None,
    }
    return base | extra


def _de_resolucion(
    r: Resolucion,
    mes: date,
    siguiente: str,
    en_curso: bool,
    decidido: tuple[str, float | None] | None,
) -> Datos:
    o = r.obligacion
    if r.ya_pagado:
        return _renglon(
            o.clave,
            o.concepto,
            o.monto,
            f"{o.origen} · marcado como pagado",
            HECHO,
            DESMARCAR,
            clave=o.clave,
            decision=str(Decision.PAGADO),
        )

    detalle = [o.origen]
    if o.vence is not None:
        detalle.append(f"vence {o.vence:%d/%m}")
    if o.arrastrada:
        detalle.append("viene del mes anterior")
    if destino := _destino(r, siguiente):
        detalle.append(destino)

    opciones = [str(Decision.PAGAR), str(Decision.PARCIAL)]
    if o.puede_posponerse(fin_de_mes(mes)):
        opciones.append(str(Decision.POSPONER))
    actual = decidido[0] if decidido else _lo_que_hace(r)
    if actual not in opciones:
        actual = str(Decision.PAGAR)

    accion, traspaso = MARCAR, None
    if es_de_deuda(o.clave):
        # Una deuda no se marca: baja con el traspaso que se registra, y
        # eso sólo puede pasar en el mes que corre.
        accion = TRASPASO if en_curso else NINGUNA
        if en_curso:
            traspaso = {
                "origen_id": None,
                "destino_id": int(o.clave.split(":")[1]),
                "monto": round(float(r.pagado or o.monto), 2),
                "descripcion": f"Pago de {o.concepto}",
            }
    parte = decidido[1] if decidido and decidido[1] is not None else r.pagado
    return _renglon(
        o.clave,
        o.concepto,
        o.monto,
        " · ".join(p for p in detalle if p),
        ANTERIOR if o.del_mes_anterior else PENDIENTE,
        accion,
        clave=o.clave,
        a_pagar=round(r.pagado + r.falta, 2),
        razon=r.razon,
        opciones=opciones,
        decision=actual,
        decidido_a_mano=r.manual,
        parte=round(min(float(parte), float(o.monto)), 2),
        traspaso=traspaso,
    )


def _retiros(
    servicios: Servicios, mes: date, hoy: date, en_curso: bool, fondos: pd.DataFrame
) -> list[Datos]:
    """Los retiros del fondo que se simulan ese mes: pasos del plan."""
    renglones = []
    for fondo in fondos.itertuples():
        cuenta_id = int(fondo.cuenta_id)
        simulado = servicios.pagos.retiro_simulado(mes, cuenta_id)
        if not simulado:
            continue
        retirado = (
            servicios.pagos.retirado_del_fondo(mes, cuenta_id, hoy) if en_curso else 0.0
        )
        concepto, clave = f"Retirar de {fondo.cuenta}", f"retiro:{cuenta_id}"
        if retirado + 0.005 >= simulado:
            renglones.append(
                _renglon(clave, concepto, retirado, "Ya lo retiraste", HECHO, NINGUNA)
            )
            continue
        falta = round(simulado - retirado, 2)
        renglones.append(
            _renglon(
                clave,
                concepto,
                falta,
                f"Se pide antes del {DIA_LIMITE_RETIRO} y entra el {DIA_ABONO_RETIRO}"
                + (f" · ya retiraste {pesos(retirado)}" if retirado else ""),
                PENDIENTE,
                TRASPASO if en_curso else NINGUNA,
                traspaso={
                    "origen_id": cuenta_id,
                    "destino_id": None,
                    "monto": falta,
                    "descripcion": f"Retiro de {fondo.cuenta}",
                }
                if en_curso
                else None,
            )
        )
    return renglones


def _ya_registrado(servicios: Servicios, mes: date, hoy: date) -> list[Datos]:
    """Lo que los movimientos ya dicen que se pagó en el mes que corre."""
    hechos = []
    calendario = servicios.pagos.calendario(mes, hoy)
    if not calendario.empty:
        pagados = calendario[calendario["estado"] == str(EstadoPago.PAGADO)]
        for cargo in pagados.itertuples():
            cuando = (
                f"pagado el {pd.Timestamp(cargo.pagado_el):%d/%m}"
                if pd.notna(cargo.pagado_el)
                else "pagado"
            )
            hechos.append(
                _renglon(
                    f"registrado:{cargo.id}:{cargo.fecha}",
                    str(cargo.servicio),
                    cargo.monto,
                    f"{cargo.clase} · {cuando}",
                    HECHO,
                    NINGUNA,
                )
            )
    for pago in servicios.pagos.pagos_a_deudas(mes, hoy).itertuples():
        hechos.append(
            _renglon(
                f"traspaso:{pago.id}",
                f"Pago de {pago.cuenta_destino}",
                pago.monto,
                f"Desde {pago.cuenta} el {pago.fecha:%d/%m}",
                HECHO,
                NINGUNA,
            )
        )
    return hechos


def _mes(
    servicios: Servicios,
    vista: VistaDelPlan,
    m: MesDelPlan,
    hoy: date,
    fondos: pd.DataFrame,
) -> Datos:
    pagos = servicios.pagos
    en_curso = es_en_curso(vista, m.mes, hoy)
    siguiente = nombre_mes(mes_siguiente(m.mes))
    decisiones = pagos.decisiones(m.mes)

    renglones = [
        _de_resolucion(
            r, m.mes, siguiente, en_curso, decisiones.get(r.obligacion.clave)
        )
        for r in m.resoluciones
    ]
    renglones += _retiros(servicios, m.mes, hoy, en_curso, fondos)
    if en_curso:
        renglones += _ya_registrado(servicios, m.mes, hoy)
    orden = {ANTERIOR: 0, PENDIENTE: 1, HECHO: 2}
    renglones.sort(key=lambda r: orden[r["seccion"]])

    if m.mes == primer_dia(hoy):
        cifras, avisos = cifras_del_mes(servicios, m.mes, hoy, m)
    else:
        cifras, avisos = cifras_planeadas(servicios, m), []
        if m.balance < 0:
            avisos.append(
                {
                    "nivel": "aviso",
                    "texto": f"Con tu plan te faltan {pesos(-m.balance)} en "
                    f"{nombre_mes(m.mes)}.",
                }
            )
    if m.pospuesto:
        avisos.append(
            {
                "nivel": "info",
                "texto": f"Pospones {pesos(m.pospuesto)} a {siguiente}.",
            }
        )

    return {
        "mes": f"{m.mes:%Y-%m}",
        "nombre": nombre_mes(m.mes),
        "en_curso": en_curso,
        "cifras": cifras,
        "avisos": avisos,
        "renglones": renglones,
        "hechos": sum(r["seccion"] == HECHO for r in renglones),
        "tiene_decisiones": bool(decisiones),
        "fondos": [
            {
                "cuenta_id": int(f.cuenta_id),
                "cuenta": str(f.cuenta),
                "saldo_hoy": float(f.saldo),
                "retiro": float(pagos.retiro_simulado(m.mes, int(f.cuenta_id))),
                "se_puede": pagos.puede_pedirse_retiro(m.mes, hoy),
                "limite": DIA_LIMITE_RETIRO,
                "abono": DIA_ABONO_RETIRO,
            }
            for f in fondos.itertuples()
        ],
        "gastos_planeados": filas(
            pagos.gastos_planeados(m.mes), ["id", "concepto", "monto"]
        ),
        "resumen": {
            "empiezas": m.efectivo_inicial,
            "entra": m.ingresos,
            "a_pagar": m.a_pagar,
            "balance": m.balance,
            "pospones": m.pospuesto,
            "intereses": m.intereses,
        },
    }


def armar_plan(servicios: Servicios, anio: int, hoy: date) -> Datos:
    """El plan hasta diciembre de `anio`: la lista de cada mes y el cierre."""
    vista = servicios.pagos.vista_del_plan(hoy, anio=anio)
    fondos = servicios.pagos.fondos(vista.desde)
    del_anio = [m for m in vista.meses if m.mes.year == anio] or vista.meses[-1:]
    flujo = servicios.pagos.flujo_del_plan(vista.meses, vista.desde)

    en_rojo = flujo[flujo["saldo"] < 0] if not flujo.empty else flujo
    cierre = None
    if vista.meses:
        cierre = servicios.pagos.cierre_del_plan(vista.meses) | {
            "fondo": servicios.pagos.fondo_restante(
                hasta=vista.meses[-1].mes, hoy=vista.desde
            ),
            "nombre": nombre_mes(vista.meses[-1].mes),
        }
    return {
        "anio": anio,
        "anios": sorted({vista.desde.year, hoy.year, hoy.year + 1}),
        "con_lo_registrado": vista.con_lo_registrado,
        "meses": [_mes(servicios, vista, m, hoy, fondos) for m in del_anio],
        "flujo": filas(flujo),
        "dia_en_rojo": filas(en_rojo.head(1))[0] if not en_rojo.empty else None,
        "cierre": cierre,
    }


def decidir(
    servicios: Servicios,
    mes: date,
    clave: str,
    decision: Decision | None,
    monto: float | None,
    hoy: date,
) -> None:
    """
    Guarda la decisión sobre un concepto, contra el plan como está ahora.

    Volver a comprobarlo aquí importa: el teléfono puede traer una lista
    vieja, y posponer algo que ya no se puede se guardaría sin efecto.

    Raises
    ------
    ValueError
        Si el concepto ya no está en el plan de ese mes o no admite la
        decisión.
    """
    pagos = servicios.pagos
    if decision is None:
        pagos.desmarcar_pagado(mes, clave)
        return

    vista = pagos.vista_del_plan(hoy, anio=mes.year)
    plan_mes = next((m for m in vista.meses if m.mes == mes), None)
    resolucion = next(
        (
            r
            for r in (plan_mes.resoluciones if plan_mes else [])
            if r.obligacion.clave == clave
        ),
        None,
    )
    if resolucion is None:
        raise ValueError("Ese concepto ya no está en el plan. Actualiza la lista.")

    obligacion = resolucion.obligacion
    if decision == Decision.POSPONER and not obligacion.puede_posponerse(
        fin_de_mes(mes)
    ):
        raise ValueError("Este concepto no se puede posponer.")
    if (
        decision == Decision.PARCIAL
        and monto is not None
        and monto > obligacion.monto + 0.005
    ):
        raise ValueError("La parte no puede pasar de lo que se debe.")
    pagos.decidir(
        mes,
        clave,
        str(decision),
        monto,
        base=float(obligacion.monto) if es_en_curso(vista, mes, hoy) else None,
    )
