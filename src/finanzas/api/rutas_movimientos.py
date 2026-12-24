from __future__ import annotations

import threading
from collections import OrderedDict
from datetime import date
from typing import Annotated, Any

import pandas as pd
from fastapi import APIRouter, Header, HTTPException, Query, status

from finanzas.api.esquemas import (
    Duplicado,
    MovimientoCambios,
    MovimientoNuevo,
    Pago,
    Traspaso,
)
from finanzas.api.serializar import filas
from finanzas.api.servicios import Servicios, obtener_servicios
from finanzas.data.repositories.catalogos_repository import CatalogosRepository
from finanzas.domain import captura
from finanzas.domain.enums import TipoMovimiento

rutas = APIRouter(prefix="/movimientos", tags=["movimientos"])

Datos = dict[str, Any]

#: Lo que la lista y el detalle enseñan; lo derivado para reportes no viaja.
COLUMNAS = [
    "id",
    "fecha",
    "tipo",
    "monto",
    "categoria_id",
    "categoria",
    "subcategoria_id",
    "subcategoria",
    "cuenta_id",
    "cuenta",
    "cuenta_destino_id",
    "cuenta_destino",
    "medio_pago_id",
    "medio_pago",
    "descripcion",
    "descripcion_banco",
    "empresa",
    "lugar",
    "hora",
    "necesidad",
    "naturaleza",
    "recurrente",
    "planeado",
    "proyecto",
    "etiquetas",
    "nota",
    "estado",
    "fecha_pago",
    "pagado",
]


class Recientes:
    """
    Recuerda lo ya registrado por clave, para no registrarlo dos veces.

    Si la señal se corta después de guardar, el teléfono no se entera y
    reintenta con la misma clave: se le contesta con lo que ya se creó.
    Vive en memoria; sólo cubre reintentos, no un reinicio del servidor.
    """

    def __init__(self, maximo: int = 500) -> None:
        self._vistos: OrderedDict[str, int] = OrderedDict()
        self._maximo = maximo
        self.candado = threading.Lock()

    def buscar(self, clave: str | None) -> int | None:
        return self._vistos.get(clave) if clave else None

    def anotar(self, clave: str | None, movimiento_id: int) -> None:
        if not clave:
            return
        self._vistos[clave] = movimiento_id
        while len(self._vistos) > self._maximo:
            self._vistos.popitem(last=False)


recientes = Recientes()
Clave = Annotated[str | None, Header(alias="Idempotency-Key", max_length=100)]


def _obtener(servicios: Servicios, movimiento_id: int) -> Datos:
    fila = servicios.movimientos.obtener(movimiento_id)
    if fila is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Ese movimiento ya no existe.")
    return filas(pd.DataFrame([fila]), COLUMNAS)[0]


def _revisar_subcategoria(subcategoria_id: int | None, categoria_id: int) -> None:
    """La web filtra las subcategorías; aquí hay que comprobarlo."""
    if not CatalogosRepository().subcategoria_pertenece_a(
        subcategoria_id, categoria_id
    ):
        raise ValueError("La subcategoría no es de esa categoría.")


def _respuesta(servicios: Servicios, movimiento_id: int) -> Datos:
    """
    El movimiento guardado y, si aplica, por qué el saldo no se mueve.

    Con un saldo verificado posterior, el de hoy ya lo incluye; sin
    decirlo, parece que no se guardó.
    """
    movimiento = _obtener(servicios, movimiento_id)
    fecha = movimiento["fecha_pago"] or movimiento["fecha"]
    cubren = servicios.patrimonio.saldos_que_lo_cubren(
        [movimiento["cuenta_id"], movimiento["cuenta_destino_id"]],
        date.fromisoformat(fecha),
    )
    aviso = ""
    if cubren:
        detalle = ", ".join(f"{cuenta} ({dia:%d/%m})" for cuenta, dia in cubren)
        aviso = (
            f"Guardado, pero el saldo de hoy no cambia: {detalle} tiene un saldo "
            "verificado de esa fecha o posterior."
        )
    return {"movimiento": movimiento, "aviso": aviso}


@rutas.get("")
def listar(
    texto: Annotated[str | None, Query(max_length=200)] = None,
    tipo: TipoMovimiento | None = None,
    cuenta: str | None = None,
    categoria: str | None = None,
    proyecto: str | None = None,
    desde: date | None = None,
    hasta: date | None = None,
    por_pagar: bool = False,
    limite: Annotated[int, Query(ge=1, le=200)] = 60,
    desplazamiento: Annotated[int, Query(ge=0)] = 0,
) -> Datos:
    """Los movimientos que cumplen los filtros, del más reciente al más viejo."""
    # Uno de más dice si hay otra página sin tener que contarlos todos.
    df = obtener_servicios().movimientos.buscar(
        texto=texto or None,
        tipos=[str(tipo)] if tipo else None,
        cuentas=[cuenta] if cuenta else None,
        categorias=[categoria] if categoria else None,
        proyectos=[proyecto] if proyecto else None,
        desde=desde,
        hasta=hasta,
        solo_por_pagar=por_pagar,
        limite=desplazamiento + limite + 1,
    )
    pagina = df.iloc[desplazamiento : desplazamiento + limite]
    return {
        "movimientos": filas(pagina, COLUMNAS),
        "hay_mas": len(df) > desplazamiento + limite,
    }


@rutas.get("/parecidos")
def parecidos(
    fecha: date, monto: float, excluir: Annotated[int | None, Query()] = None
) -> list[Datos]:
    """Lo registrado que podría ser el mismo: un aviso, no un veto."""
    df = obtener_servicios().movimientos.parecidos(
        fecha, monto, excluir=[excluir] if excluir else None
    )
    return filas(
        df, [c for c in ("id", "fecha", "descripcion", "cuenta", "monto") if c in df]
    )


@rutas.get("/{movimiento_id}")
def obtener(movimiento_id: int) -> Datos:
    return _obtener(obtener_servicios(), movimiento_id)


@rutas.post("", status_code=status.HTTP_201_CREATED)
def registrar(datos: MovimientoNuevo, clave: Clave = None) -> Datos:
    """Registra un movimiento con las mismas reglas que la web."""
    servicios = obtener_servicios()
    campos = datos.model_dump(exclude={"pagado", "fecha_pago"})
    _revisar_subcategoria(datos.subcategoria_id, datos.categoria_id)
    campos["fecha_pago"] = (datos.fecha_pago or datos.fecha) if datos.pagado else None
    with recientes.candado:
        movimiento_id = recientes.buscar(clave)
        if movimiento_id is None:
            movimiento_id = servicios.movimientos.registrar(**campos)
            recientes.anotar(clave, movimiento_id)
    return _respuesta(servicios, movimiento_id)


@rutas.patch("/{movimiento_id}")
def actualizar(movimiento_id: int, cambios: MovimientoCambios) -> Datos:
    """Cambia sólo los campos que vengan en la petición."""
    servicios = obtener_servicios()
    actual = _obtener(servicios, movimiento_id)
    campos = cambios.model_dump(exclude_unset=True)

    # Mandar null borra lo opcional; en lo obligatorio no significa nada.
    borrables = {
        "subcategoria_id",
        "cuenta_destino_id",
        "medio_pago_id",
        "hora",
        "fecha_pago",
    }
    campos = {k: v for k, v in campos.items() if v is not None or k in borrables}

    pagado = campos.pop("pagado", None)
    if pagado is False:
        campos["fecha_pago"] = None
    elif campos.get("fecha_pago") is None:
        campos.pop("fecha_pago", None)
        if pagado and not actual["pagado"]:
            campos["fecha_pago"] = campos.get("fecha") or date.fromisoformat(
                actual["fecha"]
            )

    categoria_id = campos.get("categoria_id", actual["categoria_id"])
    if categoria_id != actual["categoria_id"]:
        campos.setdefault("subcategoria_id", None)
    _revisar_subcategoria(
        campos.get("subcategoria_id", actual["subcategoria_id"]), categoria_id
    )
    servicios.movimientos.actualizar(movimiento_id, **campos)
    return _respuesta(servicios, movimiento_id)


@rutas.post("/{movimiento_id}/pago")
def cambiar_pago(movimiento_id: int, pago: Pago) -> Datos:
    """Marca un adeudo como pagado, o lo devuelve a por pagar."""
    servicios = obtener_servicios()
    _obtener(servicios, movimiento_id)
    if pago.pagado:
        servicios.movimientos.marcar_pagado(movimiento_id, pago.fecha)
    else:
        servicios.movimientos.marcar_por_pagar(movimiento_id)
    return _respuesta(servicios, movimiento_id)


@rutas.post("/{movimiento_id}/duplicado", status_code=status.HTTP_201_CREATED)
def duplicar(movimiento_id: int, datos: Duplicado, clave: Clave = None) -> Datos:
    servicios = obtener_servicios()
    _obtener(servicios, movimiento_id)
    with recientes.candado:
        nuevo = recientes.buscar(clave)
        if nuevo is None:
            nuevo = servicios.movimientos.duplicar(movimiento_id, datos.fecha)
            recientes.anotar(clave, nuevo)
    return _respuesta(servicios, nuevo)


@rutas.delete("/{movimiento_id}", status_code=status.HTTP_204_NO_CONTENT)
def eliminar(movimiento_id: int) -> None:
    servicios = obtener_servicios()
    _obtener(servicios, movimiento_id)
    servicios.movimientos.eliminar(movimiento_id)


# ── Traspasos y catálogos ────────────────────────────────

rutas_captura = APIRouter(tags=["captura"])


@rutas_captura.post("/traspasos", status_code=status.HTTP_201_CREATED)
def traspasar(datos: Traspaso, clave: Clave = None) -> Datos:
    """Registra dinero entre cuentas propias: pagar una tarjeta, retirar."""
    servicios = obtener_servicios()
    categorias = servicios.catalogos.categorias()
    propias = categorias[categorias["tipo"] == str(TipoMovimiento.TRANSFERENCIA)]
    if propias.empty:
        raise ValueError("Falta una categoría de traspaso en Catálogos.")
    with recientes.candado:
        movimiento_id = recientes.buscar(clave)
        if movimiento_id is None:
            movimiento_id = servicios.movimientos.registrar(
                fecha=datos.fecha,
                tipo=str(TipoMovimiento.TRANSFERENCIA),
                monto=datos.monto,
                categoria_id=int(propias.iloc[0]["id"]),
                cuenta_id=datos.origen_id,
                cuenta_destino_id=datos.destino_id,
                descripcion=datos.descripcion,
            )
            recientes.anotar(clave, movimiento_id)
    return _respuesta(servicios, movimiento_id)


@rutas_captura.get("/catalogos")
def catalogos() -> Datos:
    """Todo lo que el formulario de captura necesita, de una vez."""
    servicios = obtener_servicios()
    opciones = servicios.catalogos.opciones_captura()
    return {
        "categorias": filas(opciones["categorias"], ["id", "nombre", "tipo"]),
        "subcategorias": filas(
            opciones["subcategorias"], ["id", "categoria_id", "nombre"]
        ),
        "cuentas": filas(
            opciones["cuentas"], ["id", "nombre", "tipo", "restringida", "lado"]
        ),
        "medios_pago": filas(opciones["medios_pago"], ["id", "nombre"]),
        "proyectos": servicios.movimientos.nombres_de_proyecto(),
        "empresas": servicios.movimientos.empresas(),
        "lugares": servicios.movimientos.lugares(),
        "tipos": [
            {
                "nombre": str(tipo),
                "etiqueta_cuenta": captura.etiqueta_cuenta(tipo),
                "campos": sorted(captura.CAMPOS_POR_TIPO[tipo]),
            }
            for tipo in TipoMovimiento
        ],
    }
