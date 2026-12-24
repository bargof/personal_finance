from __future__ import annotations

from datetime import date
from typing import Any

import pandas as pd

from finanzas.api.cifras import pesos
from finanzas.api.serializar import filas, valor
from finanzas.api.servicios import Servicios
from finanzas.domain.enums import EstadoPago, TipoPatrimonio

# ═══════════════════════════════════════════════════════════
# Las cuentas, agrupadas como en Saldos y deudas
#
# Lo que tienes y lo que debes, cada grupo con su subtotal y
# cada cuenta con cómo se movió desde el último cierre de mes.
# ═══════════════════════════════════════════════════════════

Datos = dict[str, Any]

GRUPOS_ACTIVO = {
    "Efectivo": "Efectivo",
    "Débito": "Débito",
    "Vales": "Vales",
    "Ahorro": "Ahorro",
    "Inversión": "Inversiones",
    "Crédito": "Tarjetas con saldo a favor",
}
GRUPOS_PASIVO = {"Crédito": "Tarjetas de crédito", "Préstamo": "Préstamos"}
CENTAVO = 0.005


def _nota_de_deuda(exigible: pd.Series | None) -> tuple[str, bool]:
    """Lo que ya toca pagar de una deuda y para cuándo."""
    if exigible is None or not str(exigible["estado"]):
        return "", False
    if float(exigible["pendiente"]) <= 0:
        return "al corriente", False
    vencida = str(exigible["estado"]) == str(EstadoPago.VENCIDO)
    limite = exigible["fecha_limite"]
    cuando = f" antes del {pd.Timestamp(limite):%d/%m}" if pd.notna(limite) else ""
    verbo = "vencido" if vencida else "pagar"
    return f"{verbo} {pesos(float(exigible['pendiente']))}{cuando}", vencida


def _cuenta(fila: Any, serie: list[float], exigible: pd.Series | None) -> Datos:
    es_deuda = fila.lado == str(TipoPatrimonio.PASIVO)
    partes: list[str] = []
    alerta = False
    if es_deuda:
        nota, alerta = _nota_de_deuda(exigible)
        partes.append(nota)
    elif fila.saldo < 0:
        partes.append("en negativo: falta registrar de dónde llegó")
        alerta = True
    else:
        partes.append(str(fila.institucion or ""))
        if fila.restringida:
            partes.append("restringida")
    if not fila.verificado:
        partes.append("sin verificar")
    return {
        "id": int(fila.cuenta_id),
        "nombre": str(fila.cuenta),
        "tipo": str(fila.tipo),
        "es_deuda": es_deuda,
        # Como lo enseña el banco: una deuda, en positivo.
        "saldo": round(float(fila.saldo_visto), 2),
        "nota": " · ".join(p for p in partes if p),
        "alerta": alerta,
        "restringida": bool(fila.restringida),
        "verificado_el": valor(fila.ancla_fecha),
        "serie": [round(-v if es_deuda else v, 2) for v in serie],
    }


def _lado(titulo: str, total: float, grupos: dict[str, list[Datos]]) -> Datos:
    return {
        "titulo": titulo,
        "total": round(float(total), 2),
        "grupos": [
            {
                "nombre": nombre,
                "subtotal": round(sum(c["saldo"] for c in cuentas), 2),
                "cuentas": cuentas,
            }
            for nombre, cuentas in grupos.items()
            if cuentas
        ],
    }


def _posicion(fila: Any) -> Datos:
    """Un bien o una deuda que no es cuenta, con la misma forma."""
    return {
        "id": None,
        "nombre": str(fila.nombre),
        "tipo": str(fila.subtipo or ""),
        "es_deuda": str(fila.tipo) == str(TipoPatrimonio.PASIVO),
        "saldo": round(float(fila.saldo), 2),
        "nota": str(fila.institucion or ""),
        "alerta": False,
        "restringida": False,
        "verificado_el": None,
        "serie": [],
    }


def armar_cuentas(servicios: Servicios, hoy: date) -> Datos:
    """El balance de hoy: los dos lados, los totales y lo que no cuadra."""
    patrimonio = servicios.patrimonio
    saldos = patrimonio.saldos(hoy)
    resumen = patrimonio.resumen(hoy)
    cierre, series, totales = patrimonio.desde_el_cierre(hoy)
    exigibles = patrimonio.exigibles(hoy)
    if not exigibles.empty:
        exigibles = exigibles.set_index("cuenta_id")

    tienes: dict[str, list[Datos]] = {}
    debes: dict[str, list[Datos]] = {}
    en_cero: list[Datos] = []
    if not saldos.empty:
        saldos = saldos.sort_values("saldo_visto", ascending=False)
    for fila in saldos.itertuples():
        cuenta_id = int(fila.cuenta_id)
        serie = list(series.get(cuenta_id, []))
        exigible = exigibles.loc[cuenta_id] if cuenta_id in exigibles.index else None
        cuenta = _cuenta(fila, serie, exigible)
        if abs(fila.saldo) < CENTAVO and not any(abs(v) > CENTAVO for v in serie):
            en_cero.append(cuenta)
        elif cuenta["es_deuda"] and fila.saldo > CENTAVO:
            # Una tarjeta con saldo a favor es dinero tuyo: va en positivo
            # del lado de lo que tienes, y así los dos totales cuadran.
            a_favor = cuenta | {
                "saldo": round(float(fila.saldo), 2),
                "serie": [round(v, 2) for v in serie],
                "nota": "a favor",
            }
            tienes.setdefault(GRUPOS_ACTIVO["Crédito"], []).append(a_favor)
        elif cuenta["es_deuda"]:
            grupo = GRUPOS_PASIVO.get(str(fila.tipo), "Otras deudas")
            debes.setdefault(grupo, []).append(cuenta)
        elif fila.saldo < 0:
            en_contra = cuenta | {
                "saldo": round(-float(fila.saldo), 2),
                "serie": [round(-v, 2) for v in serie],
            }
            debes.setdefault("Cuentas en negativo", []).append(en_contra)
        else:
            grupo = GRUPOS_ACTIVO.get(str(fila.tipo), "Otras cuentas")
            tienes.setdefault(grupo, []).append(cuenta)

    for posicion in patrimonio.balance().itertuples():
        dato = _posicion(posicion)
        if dato["es_deuda"]:
            debes.setdefault("Otras deudas", []).append(dato)
        else:
            tienes.setdefault("Otros bienes", []).append(dato)
    if resumen["por_pagar"]:
        debes["Gastos sin pagar"] = [
            {
                "id": None,
                "nombre": "Gastos sin pagar",
                "tipo": "",
                "es_deuda": True,
                "saldo": round(float(resumen["por_pagar"]), 2),
                "nota": "ya gastado, sin salir de ninguna cuenta",
                "alerta": False,
                "restringida": False,
                "verificado_el": None,
                "serie": [],
            }
        ]

    return {
        "resumen": resumen | {"liquidos": patrimonio.activos_liquidos(hoy)},
        "cierre": cierre.isoformat(),
        "series": totales,
        "tienes": _lado("Tienes", resumen["activos"], tienes),
        "debes": _lado("Debes", resumen["pasivos"], debes),
        "en_cero": en_cero,
        "descuadres": filas(patrimonio.descuadres()),
        "evolucion": filas(
            patrimonio.evolucion(), ["periodo", "deudas", "patrimonio_neto"]
        ),
    }
