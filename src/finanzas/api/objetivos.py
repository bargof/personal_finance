from __future__ import annotations

from datetime import date
from typing import Any

from fastapi import APIRouter, HTTPException, status

from finanzas.api.esquemas import Abono, Comprado, DeseoNuevo, MetaNueva
from finanzas.api.plan import mes_actual
from finanzas.api.serializar import filas
from finanzas.api.servicios import Servicios, obtener_servicios

rutas = APIRouter(tags=["objetivos"])

Datos = dict[str, Any]


def metas(servicios: Servicios) -> list[Datos]:
    """Las metas, de la más adelantada a la que menos."""
    tablero = servicios.metas.tablero()
    if tablero.empty:
        return []
    return filas(
        tablero.sort_values("pct_avance", ascending=False),
        [
            "id",
            "objetivo",
            "monto_meta",
            "acumulado",
            "pct_avance",
            "estado",
            "fecha_limite",
            "aporte_necesario",
            "prioridad",
        ],
    )


def compras(servicios: Servicios, disponible: float) -> Datos:
    """Qué deseos es seguro comprar con lo que queda después del plan."""
    reglas = servicios.catalogos.reglas()
    tope, colchon = reglas.compra_segura_tope, reglas.compra_segura_colchon
    deseos = servicios.deseos.compras_seguras(disponible, tope, colchon)
    return {
        "disponible": round(float(disponible), 2),
        "tope": tope,
        "colchon": colchon,
        "deseos": filas(
            deseos,
            [
                "id",
                "nombre",
                "costo",
                "categoria",
                "prioridad",
                "enlace",
                "queda",
                "motivo",
                "seguro",
            ],
        ),
    }


def _existe(servicios: Servicios, que: str, identificador: int) -> None:
    """Los servicios no avisan si el id no existe; aquí se responde 404."""
    tabla = (
        servicios.metas.tablero()
        if que == "meta"
        else servicios.deseos.listar(incluir_comprados=True)
    )
    if tabla.empty or identificador not in set(tabla["id"].astype(int)):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Eso ya no existe.")


@rutas.get("/metas")
def ver_metas() -> list[Datos]:
    return metas(obtener_servicios())


@rutas.post("/metas", status_code=status.HTTP_201_CREATED)
def crear_meta(datos: MetaNueva) -> list[Datos]:
    servicios = obtener_servicios()
    servicios.metas.crear(**datos.model_dump())
    return metas(servicios)


@rutas.post("/metas/{meta_id}/abonos")
def abonar(meta_id: int, datos: Abono) -> list[Datos]:
    servicios = obtener_servicios()
    _existe(servicios, "meta", meta_id)
    servicios.metas.abonar(meta_id, datos.monto)
    return metas(servicios)


@rutas.delete("/metas/{meta_id}")
def eliminar_meta(meta_id: int) -> list[Datos]:
    servicios = obtener_servicios()
    _existe(servicios, "meta", meta_id)
    servicios.metas.eliminar(meta_id)
    return metas(servicios)


@rutas.get("/deseos")
def ver_deseos() -> Datos:
    """La lista de deseos medida contra lo que queda, y lo ya comprado."""
    servicios, hoy = obtener_servicios(), date.today()
    plan_mes = mes_actual(servicios.pagos.vista_del_plan(hoy, anio=hoy.year), hoy)
    disponible = plan_mes.balance if plan_mes else servicios.pagos.resumen(hoy).queda
    todos = servicios.deseos.listar(incluir_comprados=True)
    comprados = todos[todos["comprado"].astype(bool)] if not todos.empty else todos
    return compras(servicios, disponible) | {
        "comprados": filas(comprados, ["id", "nombre", "costo", "comprado_en"])
    }


@rutas.post("/deseos", status_code=status.HTTP_201_CREATED)
def agregar_deseo(datos: DeseoNuevo) -> Datos:
    obtener_servicios().deseos.agregar(**datos.model_dump())
    return ver_deseos()


@rutas.post("/deseos/{deseo_id}/comprado")
def cambiar_comprado(deseo_id: int, datos: Comprado) -> Datos:
    servicios = obtener_servicios()
    _existe(servicios, "deseo", deseo_id)
    if datos.comprado:
        servicios.deseos.marcar_comprado(deseo_id)
    else:
        servicios.deseos.devolver_a_la_lista(deseo_id)
    return ver_deseos()


@rutas.delete("/deseos/{deseo_id}")
def eliminar_deseo(deseo_id: int) -> Datos:
    servicios = obtener_servicios()
    _existe(servicios, "deseo", deseo_id)
    servicios.deseos.eliminar(deseo_id)
    return ver_deseos()


@rutas.get("/proyectos")
def ver_proyectos() -> list[Datos]:
    """Los proyectos con lo gastado contra su tope."""
    return filas(
        obtener_servicios().proyectos.listar(),
        [
            "proyecto",
            "descripcion",
            "presupuesto",
            "gasto",
            "disponible",
            "pct_usado",
            "activo",
            "movimientos",
        ],
    )
