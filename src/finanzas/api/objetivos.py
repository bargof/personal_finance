from __future__ import annotations

from datetime import date
from typing import Any

from fastapi import APIRouter, HTTPException, status

from finanzas.api.esquemas import (
    Abono,
    Comprado,
    DeseoNuevo,
    ListaDelSuper,
    MetaNueva,
    ProyectoNuevo,
)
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
                "planeado_para",
            ],
        ),
    }


def _existe(servicios: Servicios, que: str, identificador: int) -> None:
    """Los servicios no avisan si el id no existe; aquí se responde 404."""
    tabla = (
        servicios.metas.tablero()
        if que == "meta"
        else servicios.deseos.listar(incluir_comprados=True, proyecto=None)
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
    """Los proyectos con lo gastado contra su tope y lo que falta comprar."""
    servicios = obtener_servicios()
    cosas = filas(
        servicios.deseos.listar(incluir_comprados=True, proyecto=None),
        ["id", "nombre", "costo", "enlace", "proyecto", "comprado_en", "planeado_para"],
    )
    proyectos = filas(
        servicios.proyectos.listar(),
        [
            "proyecto",
            "descripcion",
            "presupuesto",
            "gasto",
            "disponible",
            "pct_usado",
            "activo",
            "movimientos",
            "por_comprar",
        ],
    )
    return [
        p | {"cosas": [c for c in cosas if c["proyecto"] == p["proyecto"]]}
        for p in proyectos
    ]


@rutas.post("/proyectos", status_code=status.HTTP_201_CREATED)
def crear_proyecto(datos: ProyectoNuevo) -> list[Datos]:
    obtener_servicios().proyectos.crear(**datos.model_dump())
    return ver_proyectos()


@rutas.get("/listas")
def ver_listas() -> list[Datos]:
    """Las listas del súper, que son plantillas, con sus artículos."""
    return obtener_servicios().compras.listas()


@rutas.post("/listas", status_code=status.HTTP_201_CREATED)
def crear_lista(datos: ListaDelSuper) -> list[Datos]:
    obtener_servicios().compras.guardar_lista(**datos.model_dump())
    return ver_listas()


@rutas.put("/listas/{lista_id}")
def cambiar_lista(lista_id: int, datos: ListaDelSuper) -> list[Datos]:
    """Reemplaza la lista completa: su nombre y todos sus artículos."""
    obtener_servicios().compras.guardar_lista(**datos.model_dump(), lista_id=lista_id)
    return ver_listas()


@rutas.delete("/listas/{lista_id}")
def eliminar_lista(lista_id: int) -> list[Datos]:
    obtener_servicios().compras.eliminar_lista(lista_id)
    return ver_listas()
