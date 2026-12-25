from __future__ import annotations

from datetime import date
from typing import Any

import pandas as pd

from finanzas.analytics.aggregations import MESES_ES
from finanzas.api.servicios import Servicios
from finanzas.application.services.pagos_service import (
    COMO_OTRO,
    COMO_PENDIENTE,
    COMO_VALES,
    PASADOS_PLAN,
)
from finanzas.domain.enums import EstadoPago
from finanzas.domain.plan import MesDelPlan

# ═══════════════════════════════════════════════════════════
# Las cuatro cifras del mes, con su desglose
#
# Las mismas de la web (`application/app/cifras_del_mes.py`),
# como datos: título, monto, una línea de detalle y de dónde
# sale. La app sólo las dibuja, así que Inicio y El plan no
# pueden decir cosas distintas, ni el teléfono otra que la web.
# ═══════════════════════════════════════════════════════════

Datos = dict[str, Any]


def nombre_mes(mes: date) -> str:
    """«septiembre 2026»."""
    return f"{MESES_ES[mes.month - 1]} {mes.year}"


def pesos(monto: float) -> str:
    """Un monto dentro de una frase; las cifras sueltas las formatea la app."""
    signo = "-" if monto < 0 else ""
    return f"{signo}${abs(monto):,.2f}"


def _renglon(
    concepto: str, monto: float, detalle: str = "", total: bool = False
) -> Datos:
    return {
        "concepto": concepto,
        "monto": round(float(monto), 2),
        "detalle": detalle,
        "total": total,
    }


def _seccion(titulo: str, renglones: list[Datos], nota: str = "") -> Datos:
    return {"titulo": titulo, "renglones": renglones, "nota": nota}


def _cifra(
    clave: str,
    titulo: str,
    monto: float,
    detalle: str,
    desglose: list[Datos],
    tono: str = "neutro",
) -> Datos:
    return {
        "clave": clave,
        "titulo": titulo,
        "monto": round(float(monto), 2),
        "detalle": detalle,
        "tono": tono,
        "desglose": [s for s in desglose if s["renglones"] or s["nota"]],
    }


def _del_plan(plan_mes: MesDelPlan) -> Datos:
    """Cada concepto del mes: cuánto se paga y cuánto se pospone."""
    renglones = [
        _renglon(
            r.obligacion.concepto,
            r.pagado + r.falta,
            "ya pagado"
            if r.ya_pagado
            else f"pospones {pesos(r.pospuesto)}"
            if r.pospuesto
            else "",
        )
        for r in plan_mes.resoluciones
        if not r.aparte
    ]
    renglones.append(_renglon("Vas a pagar", plan_mes.a_pagar, total=True))
    return _seccion("Con tu plan", renglones)


def _dia(fecha: object) -> str:
    return "" if fecha is None or pd.isna(fecha) else f"{pd.Timestamp(fecha):%d/%m}"


def cifras_planeadas(servicios: Servicios, plan_mes: MesDelPlan) -> list[Datos]:
    """Las cifras de un mes que no es el de hoy, como se planeó."""
    mes = plan_mes.mes
    corto = MESES_ES[mes.month - 1]
    anterior = nombre_mes(
        date(mes.year - (mes.month == 1), (mes.month - 2) % 12 + 1, 1)
    )
    entradas = servicios.pagos.entradas_planeadas(mes)
    if abs(sum(monto for _, monto in entradas) - plan_mes.ingresos) >= 0.01:
        entradas = []

    return [
        _cifra(
            "queda",
            "Queda después de pagar",
            plan_mes.balance,
            "con tu plan · " + ("no alcanza" if plan_mes.balance < 0 else "alcanza"),
            [
                _seccion(
                    "Cómo se calcula",
                    [
                        _renglon(f"Empiezas {corto} con", plan_mes.efectivo_inicial),
                        _renglon("+ Entra", plan_mes.ingresos),
                        _renglon("Vas a pagar", -plan_mes.a_pagar),
                        _renglon("= Queda", plan_mes.balance, total=True),
                    ],
                )
            ],
            "malo" if plan_mes.balance < 0 else "bueno",
        ),
        _cifra(
            "ingreso",
            f"Entra en {corto}",
            plan_mes.ingresos,
            "planeado",
            [
                _seccion(
                    f"Lo que entra en {nombre_mes(mes)}",
                    [_renglon(c, m) for c, m in entradas]
                    + [_renglon("= Entra", plan_mes.ingresos, total=True)],
                    "La nómina por lo esperado, más lo que simulaste: ingresos, "
                    "retiros del fondo y su liquidación.",
                )
            ],
        ),
        _cifra(
            "disponible",
            f"Empiezas {corto} con",
            plan_mes.efectivo_inicial,
            f"lo que deja {anterior}",
            [
                _seccion(
                    "De dónde sale",
                    [],
                    f"Lo que, según el plan, te queda al terminar {anterior}. No "
                    "cuenta lo que está en el fondo de ahorro.",
                )
            ],
        ),
        _cifra(
            "por_pagar",
            "Por pagar",
            plan_mes.a_pagar,
            f"pospones {pesos(plan_mes.pospuesto)}"
            if plan_mes.pospuesto
            else "con tu plan",
            [_del_plan(plan_mes)],
        ),
    ]


def cifras_del_mes(
    servicios: Servicios, mes: date, hoy: date, plan_mes: MesDelPlan | None
) -> tuple[list[Datos], list[Datos]]:
    """
    Las cifras del mes en curso, y los avisos que las acompañan.

    Con `plan_mes`, «Por pagar» y «Queda» siguen las decisiones del plan;
    sin él, son lo que hay hoy menos todo lo que toca pagar.
    """
    pagos = servicios.pagos
    resumen = pagos.resumen(mes, hoy)
    pendientes = pagos.por_pagar(mes, hoy)
    ingresos = pagos.ingresos(mes, hoy)
    fijos = pagos.ingresos_fijos_del_mes(mes, hoy)
    liquidos = servicios.patrimonio.activos_liquidos_detalle()
    vales = servicios.patrimonio.vales()

    queda = plan_mes.balance if plan_mes else resumen.queda
    por_pagar = plan_mes.a_pagar if plan_mes else resumen.por_pagar
    vencidos = (
        pendientes[pendientes["estado"] == str(EstadoPago.VENCIDO)]
        if not pendientes.empty
        else pendientes
    )
    vencido = float(vencidos["monto"].sum()) if not vencidos.empty else 0.0

    # ── Queda ────────────────────────────────────────────
    sin_plan = _seccion(
        "Sin plan" if plan_mes else "Cómo se calcula",
        [
            _renglon("Disponible hoy", resumen.disponible),
            _renglon("Gastos fijos sin pagar", -resumen.fijos_pendientes),
            _renglon("Exigible de deudas", -resumen.exigible),
            _renglon("Resto del saldo de tarjetas", -resumen.saldo_tarjetas),
            _renglon("Gastos sin pagar", -resumen.sin_pagar),
            _renglon("= Queda", resumen.queda, total=True),
        ],
        (
            f"No cuenta lo que falta por recibir ({pesos(resumen.por_recibir)}); con "
            f"eso quedarían {pesos(resumen.queda + resumen.por_recibir)}."
        )
        if resumen.por_recibir
        else "",
    )
    desglose_queda = [sin_plan]
    if plan_mes:
        planeado = pagos.meses_pasados() == PASADOS_PLAN
        desglose_queda.insert(
            0,
            _seccion(
                "Con tu plan",
                [
                    _renglon(
                        "Empiezas el mes con (planeado)"
                        if planeado
                        else "Disponible hoy",
                        plan_mes.efectivo_inicial,
                    ),
                    _renglon("+ Entra este mes", plan_mes.ingresos),
                    _renglon("Vas a pagar", -plan_mes.a_pagar),
                    _renglon("= Queda", plan_mes.balance, total=True),
                ],
                "Cuenta lo que falta por entrar este mes y deja fuera lo que pospones.",
            ),
        )

    # ── Ingreso ──────────────────────────────────────────
    def registrados(papel: str) -> list[Datos]:
        if ingresos.empty:
            return []
        elegidos = ingresos[ingresos["cuenta_como"] == papel]
        return [
            _renglon(
                f.descripcion or f.categoria, f.monto, f"{_dia(f.fecha)} · {f.cuenta}"
            )
            for f in elegidos.itertuples()
        ]

    desglose_ingreso = [
        _seccion(
            "Ingresos fijos",
            [
                _renglon(f.concepto, f.monto, f"{_dia(f.fecha)} · {f.estado}")
                for f in fijos.itertuples()
            ],
            "Cuentan siempre: con lo que llegó si ya se registró, con lo esperado "
            "si no.",
        ),
        _seccion("Otros ingresos registrados", registrados(COMO_OTRO)),
        _seccion("Registrados como pendientes", registrados(COMO_PENDIENTE)),
        _seccion("Aparte: vales, no cuentan", registrados(COMO_VALES)),
        _seccion(
            "En el mes",
            [
                _renglon("Ya llegó", resumen.recibido),
                _renglon("Falta por llegar", resumen.por_recibir),
                _renglon("= Ingreso del mes", resumen.ingresos, total=True),
            ],
        ),
    ]

    # ── Disponible y por pagar ───────────────────────────
    con_saldo = int((liquidos["monto"] > 0).sum()) if not liquidos.empty else 0
    desglose_disponible = [
        _seccion(
            "Lo que puedes usar hoy",
            [
                _renglon(f.concepto, f.monto, " · ".join(p for p in (f.tipo,) if p))
                for f in liquidos.itertuples()
                if abs(f.monto) > 0.005
            ]
            + [_renglon("= Disponible", resumen.disponible, total=True)],
        )
    ]
    detalle_disponible = f"en {con_saldo} cuenta{'s' if con_saldo != 1 else ''}"
    if not vales.empty:
        detalle_disponible += f" · aparte {pesos(vales['monto'].sum())} en vales"
        desglose_disponible.append(
            _seccion(
                "Aparte: vales",
                [_renglon(f.concepto, f.monto) for f in vales.itertuples()],
                "Son tuyos, pero no pagan tus cuentas: no se suman a lo disponible "
                "ni al plan.",
            )
        )
    desglose_pagar = [
        _seccion(
            "Todo lo que toca pagar",
            [
                _renglon(
                    f.concepto,
                    f.monto,
                    " · ".join(
                        p
                        for p in (
                            str(f.estado),
                            f"límite {_dia(f.fecha_limite)}"
                            if _dia(f.fecha_limite)
                            else "",
                        )
                        if p
                    ),
                )
                for f in pendientes.itertuples()
            ]
            + [_renglon("= Sin plan", resumen.por_pagar, total=True)],
        )
    ]
    if plan_mes:
        desglose_pagar.insert(0, _del_plan(plan_mes))

    if plan_mes:
        detalle_pagar = f"sin plan {pesos(resumen.por_pagar)}"
    elif vencido:
        detalle_pagar = f"{pesos(vencido)} vencido"
    else:
        cuantos = len(pendientes)
        detalle_pagar = f"{cuantos} pago{'s' if cuantos != 1 else ''}"

    cifras = [
        _cifra(
            "queda",
            "Queda después de pagar",
            queda,
            ("con tu plan · " if plan_mes else "")
            + ("no alcanza" if queda < 0 else "alcanza"),
            desglose_queda,
            "malo" if queda < 0 else "bueno",
        ),
        _cifra(
            "ingreso",
            "Ingreso del mes",
            resumen.ingresos,
            f"faltan {pesos(resumen.por_recibir)}"
            if resumen.por_recibir
            else "todo recibido",
            desglose_ingreso,
        ),
        _cifra(
            "disponible",
            "Disponible hoy",
            resumen.disponible,
            detalle_disponible,
            desglose_disponible,
        ),
        _cifra(
            "por_pagar",
            "Por pagar",
            por_pagar,
            detalle_pagar,
            desglose_pagar,
            "malo" if vencido and not plan_mes else "neutro",
        ),
    ]

    avisos = []
    if vencido:
        cuantos = len(vencidos)
        avisos.append(
            {
                "nivel": "error",
                "texto": f"{cuantos} pago{'s' if cuantos != 1 else ''} "
                f"vencido{'s' if cuantos != 1 else ''} por {pesos(vencido)}.",
            }
        )
    if queda < 0:
        avisos.append(
            {
                "nivel": "aviso",
                "texto": (
                    f"Con tu plan te faltan {pesos(-queda)} este mes: quedan como "
                    "deuda nueva para el siguiente."
                    if plan_mes
                    else f"Con lo disponible hoy te faltan {pesos(-queda)} para "
                    "cubrir todo lo por pagar."
                ),
            }
        )
    return cifras, avisos
