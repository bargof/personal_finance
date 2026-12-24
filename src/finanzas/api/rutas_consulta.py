from __future__ import annotations

from datetime import date
from typing import Annotated, Any

import pandas as pd
from fastapi import APIRouter, Depends, HTTPException, status

from finanzas.analytics import aggregations as agg
from finanzas.api.cifras import cifras_del_mes, nombre_mes
from finanzas.api.cuentas import armar_cuentas
from finanzas.api.esquemas import SaldoVerificado
from finanzas.api.objetivos import compras, metas
from finanzas.api.plan import mes_actual, primer_dia
from finanzas.api.rutas_movimientos import COLUMNAS
from finanzas.api.serializar import filas
from finanzas.api.servicios import obtener_servicios
from finanzas.domain.calendario import proximo_cobro

rutas = APIRouter(tags=["consulta"])

Datos = dict[str, Any]


def periodo_valido(periodo: str | None = None) -> str:
    """El periodo pedido —«YYYY-MM» o «historico»—; por defecto, este mes."""
    if periodo is None:
        return agg.periodo_de(date.today())
    if periodo.lower() == "historico":
        return agg.HISTORICO
    try:
        return agg.periodo_de(date.fromisoformat(f"{periodo}-01"))
    except ValueError:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "El periodo va como 2026-12."
        ) from None


Periodo = Annotated[str, Depends(periodo_valido)]


@rutas.get("/inicio")
def inicio() -> Datos:
    """¿Alcanza este mes?, ¿qué se puede comprar? y ¿cómo van las metas?"""
    servicios, hoy = obtener_servicios(), date.today()
    plan_mes = mes_actual(servicios.pagos.vista_del_plan(hoy, anio=hoy.year), hoy)
    cifras, avisos = cifras_del_mes(servicios, primer_dia(hoy), hoy, plan_mes)
    queda = next(c["monto"] for c in cifras if c["clave"] == "queda")
    balance = servicios.patrimonio.resumen(hoy)
    return {
        "hoy": hoy.isoformat(),
        "mes": nombre_mes(hoy),
        "cifras": cifras,
        "avisos": avisos,
        "balance": balance,
        "metas": metas(servicios),
        "compras": compras(servicios, queda),
        "ultimos": filas(servicios.movimientos.buscar(limite=6), COLUMNAS),
    }


@rutas.get("/periodos")
def periodos() -> list[Datos]:
    """Los meses con movimientos más el actual, y el histórico al final."""
    disponibles = list(obtener_servicios().analytics.periodos_disponibles())
    actual = agg.periodo_de(date.today())
    if actual not in disponibles:
        disponibles.insert(0, actual)
    return [{"clave": p, "nombre": agg.etiqueta_periodo(p)} for p in disponibles] + [
        {"clave": "historico", "nombre": agg.HISTORICO}
    ]


@rutas.get("/analisis")
def analisis(periodo: Periodo) -> Datos:
    """En qué se fue el dinero, cómo va el año y por dónde se fuga."""
    servicios = obtener_servicios()
    tablero = servicios.analytics.tablero(periodo)
    resumen, movimientos = tablero.resumen, tablero.movimientos
    datos: Datos = {
        "periodo": "historico" if tablero.es_historico else periodo,
        "nombre": tablero.etiqueta,
        "hay_datos": tablero.hay_datos,
        "resumen": {
            "ingresos": resumen.ingresos,
            "gastos": resumen.gastos,
            "ahorro_inversion": resumen.ahorro_inversion,
            "disponible": resumen.disponible,
            "tasa_ahorro": resumen.tasa_ahorro,
            "pct_esencial": resumen.pct_esencial,
            "pct_deseos": resumen.pct_deseos,
            "max_deseos": tablero.reglas.max_deseos,
            "gastos_fijos": resumen.suscripciones_mensuales,
            "meses_fondo": resumen.meses_fondo_emergencia,
            "meta_meses_fondo": tablero.reglas.meses_fondo_emergencia,
        },
        "score": tablero.score.total,
        "score_desglose": filas(tablero.score.desglose),
        "accion": tablero.accion_sugerida,
        "tendencia": filas(
            tablero.tendencia,
            ["periodo", "etiqueta", "ingresos", "gastos", "ahorro_inversion"],
        ),
        "por_categoria": filas(tablero.por_categoria, ["categoria", "gasto"]),
        "fugas": tablero.fugas,
        "mezcla": [],
        "subcategorias": [],
        "calendario": [],
    }
    if tablero.hay_datos:
        por_necesidad = servicios.analytics.mezcla(movimientos, "necesidad")
        datos["mezcla"] = filas(
            por_necesidad.rename(columns={"necesidad": "nombre"}), ["nombre", "gasto"]
        )
        datos["subcategorias"] = filas(
            servicios.analytics.por_subcategoria(movimientos, top=12)
        )
        datos["calendario"] = filas(
            servicios.analytics.calendario(movimientos, periodo), ["dia", "gasto"]
        )
    return datos


@rutas.get("/presupuesto")
def presupuesto(periodo: Periodo) -> Datos:
    """El presupuesto de un mes, por categoría."""
    if agg.es_historico(periodo):
        raise ValueError("El presupuesto se ve por mes.")
    servicios = obtener_servicios()
    reglas = servicios.catalogos.reglas()
    tablero = servicios.presupuesto.tablero(periodo, reglas.alerta_presupuesto)
    lineas = filas(
        tablero,
        [
            "categoria_id",
            "categoria",
            "presupuesto_activo",
            "gasto_del_mes",
            "disponible",
            "pct_usado",
            "estado",
        ],
    )
    return {
        "periodo": periodo,
        "nombre": agg.etiqueta_periodo(periodo),
        "presupuesto": sum(fila["presupuesto_activo"] or 0 for fila in lineas),
        "gasto": sum(fila["gasto_del_mes"] or 0 for fila in lineas),
        "lineas": [
            fila
            for fila in lineas
            if fila["presupuesto_activo"] or fila["gasto_del_mes"]
        ],
    }


@rutas.get("/cuentas")
def cuentas() -> Datos:
    """Lo que tienes y lo que debes hoy."""
    return armar_cuentas(obtener_servicios(), date.today())


@rutas.post("/cuentas/{cuenta_id}/saldo", status_code=status.HTTP_201_CREATED)
def verificar_saldo(cuenta_id: int, datos: SaldoVerificado) -> Datos:
    """Guarda el saldo que enseña el banco: desde ahí se calcula el de hoy."""
    if datos.fecha > date.today():
        raise ValueError("Un saldo se verifica con fecha de hoy o anterior.")
    servicios = obtener_servicios()
    if cuenta_id not in servicios.patrimonio.nombres_de_cuentas():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Esa cuenta no existe.")
    servicios.patrimonio.verificar_saldo(
        cuenta_id, datos.fecha, datos.saldo, nota=datos.nota
    )
    return armar_cuentas(servicios, date.today())


@rutas.get("/fijos")
def fijos() -> Datos:
    """Lo que se repite cada mes: gastos fijos, ingresos fijos y deudas."""
    servicios = obtener_servicios()
    hoy = date.today()
    gastos = servicios.suscripciones.listar()
    # Lo guardado es un cobro conocido, que pudo ser hace meses.
    gastos["proximo_cobro"] = [
        proximo_cobro(gasto.proximo_cobro.date(), gasto.frecuencia, hoy)
        if gasto.activa and pd.notna(gasto.proximo_cobro)
        else None
        for gasto in gastos.itertuples()
    ]
    return {
        "resumen": servicios.suscripciones.resumen(),
        "gastos": filas(
            gastos,
            [
                "id",
                "servicio",
                "clase",
                "costo_por_cobro",
                "costo_mensual",
                "frecuencia",
                "proximo_cobro",
                "categoria",
                "cuenta",
                "activa",
            ],
        ),
        "ingresos": filas(
            servicios.pagos.ingresos_fijos(),
            ["id", "concepto", "monto", "dia", "cuenta", "activo"],
        ),
        "deudas": filas(
            servicios.patrimonio.exigibles(),
            [
                "cuenta_id",
                "cuenta",
                "deuda",
                "exigible",
                "pendiente",
                "fecha_limite",
                "estado",
                "fuente",
            ],
        ),
    }
