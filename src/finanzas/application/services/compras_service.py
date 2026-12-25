from __future__ import annotations

import sqlite3
from collections.abc import Iterable, Mapping
from datetime import date
from typing import Any

import pandas as pd

from finanzas.application.services.movimientos_service import MovimientosService
from finanzas.application.services.pagos_service import PagosService
from finanzas.data.repositories.catalogos_repository import CatalogosRepository
from finanzas.data.repositories.deseos_repository import DeseosRepository
from finanzas.data.repositories.listas_repository import Articulo, ListasRepository
from finanzas.data.repositories.suscripciones_repository import SuscripcionesRepository
from finanzas.domain.enums import (
    Naturaleza,
    Necesidad,
    TipoCuenta,
    TipoMovimiento,
)

# ═══════════════════════════════════════════════════════════
# Qué se puede comprar
#
# Las listas del súper son plantillas: lo de siempre, con lo que
# suele costar. Junto con los deseos y las cosas de los proyectos
# son lo que se puede elegir al planear una compra en el plan. Al
# hacerla se registra desde ahí, con lo que ya se sabe de ella;
# los gastos fijos, igual.
# ═══════════════════════════════════════════════════════════


#: La categoría que se propone para una lista del súper, si existe.
CATEGORIA_DEL_SUPER = "Supermercado"


class ListaInvalidaError(ValueError):
    """La lista no tiene los datos mínimos para guardarse."""


class ComprasService:
    """Las listas del súper y lo que se puede elegir para el plan."""

    def __init__(
        self,
        listas: ListasRepository | None = None,
        deseos: DeseosRepository | None = None,
        pagos: PagosService | None = None,
        movimientos: MovimientosService | None = None,
        catalogos: CatalogosRepository | None = None,
        suscripciones: SuscripcionesRepository | None = None,
    ) -> None:
        self._listas = listas or ListasRepository()
        self._deseos = deseos or DeseosRepository()
        self._pagos = pagos or PagosService()
        self._movimientos = movimientos or MovimientosService()
        self._catalogos = catalogos or CatalogosRepository()
        self._suscripciones = suscripciones or SuscripcionesRepository()

    def listas(self) -> list[dict[str, Any]]:
        """Las listas del súper con sus artículos y su `total`."""
        return [
            lista
            | {
                "total": round(
                    sum(a["cantidad"] * a["precio"] for a in lista["articulos"]), 2
                )
            }
            for lista in self._listas.listar()
        ]

    def guardar_lista(
        self,
        nombre: str,
        articulos: Iterable[Mapping[str, Any]],
        lista_id: int | None = None,
    ) -> int:
        """
        Crea una lista, o reemplaza la que se indique con todo y artículos.

        Los renglones sin nombre se ignoran; sin precio valen cero, para
        poder armar la lista antes de saber cuánto cuesta cada cosa.

        Raises
        ------
        ListaInvalidaError
            Si falta el nombre, ya hay otra que se llama igual, algún
            artículo trae una cantidad o un precio que no puede ser, o la
            lista ya no existe.
        """
        limpio = (nombre or "").strip()
        if not limpio:
            raise ListaInvalidaError("Ponle un nombre a la lista.")
        renglones = [a for a in map(_articulo, articulos) if a is not None]
        try:
            guardada = self._listas.guardar(limpio, renglones, lista_id)
        except sqlite3.IntegrityError as error:
            raise ListaInvalidaError(
                f"Ya tienes una lista llamada «{limpio}»."
            ) from error
        if guardada is None:
            raise ListaInvalidaError("Esa lista ya no existe.")
        return guardada

    def eliminar_lista(self, lista_id: int) -> None:
        """Borra una lista; lo ya planeado con ella se queda en el plan."""
        self._listas.eliminar(lista_id)

    def por_comprar(self, hoy: date | None = None) -> pd.DataFrame:
        """
        Los deseos y las cosas de proyectos que se pueden poner en el plan.

        Lo que ya está planeado de este mes en adelante no sale otra vez;
        lo que se planeó para un mes que ya pasó, sí.
        """
        hoy = hoy or date.today()
        deseos = self._deseos.listar(proyecto=None)
        if deseos.empty:
            return deseos
        planeado = deseos["planeado_para"] >= pd.Timestamp(hoy.year, hoy.month, 1)
        return deseos[~planeado].reset_index(drop=True)

    def cuentas(self, hoy: date | None = None) -> pd.DataFrame:
        """Con qué se puede pagar una compra, con el saldo de hoy."""
        return self._pagos.cuentas_para_comprar(hoy)

    def cuenta_sugerida(self, del_super: bool, hoy: date | None = None) -> int | None:
        """
        La cuenta con que se propone pagar.

        El súper, con los vales si hay; lo demás, con la de débito. Es sólo
        la que sale elegida: cualquiera sirve para cualquier compra.
        """
        cuentas = self.cuentas(hoy)
        preferidos = [str(TipoCuenta.VALES)] if del_super else []
        for tipo in [*preferidos, str(TipoCuenta.DEBITO)]:
            de_ese_tipo = cuentas[cuentas["tipo"] == tipo]
            if not de_ese_tipo.empty:
                return int(de_ese_tipo.iloc[0]["cuenta_id"])
        return None

    # ── Registrar lo que se marca en el plan ─────────────

    def por_registrar(self, claves: Iterable[str] = ()) -> dict[str, dict[str, Any]]:
        """
        Con qué se abre el registro de lo que se marca en el plan, por clave.

        Trae todas las compras planeadas sin registrar y, de `claves`, los
        cargos fijos. El monto y la cuenta van como se planearon; lo que no
        se sabe va en None.
        """
        categorias = self._catalogos.listar_categorias()
        del_super = categorias[
            (categorias["nombre"] == CATEGORIA_DEL_SUPER)
            & (categorias["tipo"] == str(TipoMovimiento.GASTO))
        ]["id"]
        gastos = self._pagos.gastos_planeados()
        pedidos = {}
        for gasto in gastos[gastos["movimiento_id"].isna()].itertuples():
            categoria = _entero(gasto.categoria_id)
            if not pd.isna(gasto.lista_id) and not del_super.empty:
                categoria = int(del_super.iloc[0])
            suelto = not pd.isna(gasto.deseo_id) and not gasto.proyecto
            clave = f"planeado:{gasto.id}"
            pedidos[clave] = {
                "clave": clave,
                "concepto": str(gasto.concepto),
                "monto": float(gasto.monto),
                "cuenta_id": _entero(gasto.cuenta_id),
                "categoria_id": categoria,
                "necesidad": str(Necesidad.DESEO if suelto else Necesidad.ESENCIAL),
                "etiquetas": _etiquetas(gasto.lista, gasto.proyecto, gasto.deseo_id),
            }

        fijos = [clave for clave in claves if clave.startswith("fijo:")]
        if fijos:
            cargos = self._suscripciones.listar().set_index("id")
            for clave in fijos:
                cargo_id = int(clave.split(":")[1])
                if cargo_id not in cargos.index:
                    continue
                cargo = cargos.loc[cargo_id]
                pedidos[clave] = {
                    "clave": clave,
                    "concepto": str(cargo["servicio"]),
                    "monto": float(cargo["costo_por_cobro"]),
                    "cuenta_id": _entero(cargo["cuenta_id"]),
                    "categoria_id": _entero(cargo["categoria_id"]),
                    "necesidad": str(cargo["necesidad"]),
                    "etiquetas": f"planeado, {str(cargo['clase']).lower()}",
                }
        return pedidos

    def registrar(
        self,
        clave: str,
        fecha: date,
        monto: float,
        cuenta_id: int,
        categoria_id: int,
        necesidad: str = Necesidad.ESENCIAL,
    ) -> int:
        """
        Registra como gasto algo del plan y lo da por hecho en él.

        Lo de un proyecto suma en él, y las etiquetas dicen que venía del
        plan y de dónde. Devuelve el identificador del movimiento.

        Parameters
        ----------
        clave : str
            La de una compra planeada («planeado:3») o la de un cargo fijo
            en su fecha («fijo:6:2027-01-01»).

        Raises
        ------
        ValueError
            Si ya no está en el plan, ya se había registrado, la fecha no ha
            llegado o con esa cuenta no se puede pagar.
        """
        if clave in self._pagos.registrados():
            raise ValueError("Eso ya está registrado.")
        pedido = self.por_registrar([clave]).get(clave)
        if pedido is None:
            raise ValueError("Eso ya no está en el plan. Actualiza la lista.")
        if fecha > date.today():
            raise ValueError("Se registra el día que lo pagas, no antes.")
        if int(cuenta_id) not in set(self.cuentas()["cuenta_id"].astype(int)):
            raise ValueError("Con esa cuenta no se puede pagar.")

        es_fijo = clave.startswith("fijo:")
        if es_fijo and self._pagos.cargo_registrado(clave):
            raise ValueError("Eso ya está registrado.")
        extra = self._de_cargo(clave, categoria_id) if es_fijo else {}
        if not es_fijo:
            gastos = self._pagos.gastos_planeados()
            (extra["proyecto"],) = gastos[
                gastos["id"] == int(clave.removeprefix("planeado:"))
            ]["proyecto"]

        movimiento_id = self._movimientos.registrar(
            fecha=fecha,
            tipo=str(TipoMovimiento.GASTO),
            monto=float(monto),
            categoria_id=int(categoria_id),
            cuenta_id=int(cuenta_id),
            descripcion=pedido["concepto"],
            necesidad=str(necesidad),
            etiquetas=pedido["etiquetas"],
            **extra,
        )
        if es_fijo:
            self._pagos.enlazar_cargo(clave, movimiento_id)
        else:
            self._pagos.enlazar_compra(
                int(clave.removeprefix("planeado:")),
                movimiento_id,
                fecha,
                monto,
                cuenta_id,
            )
        return movimiento_id

    def _de_cargo(self, clave: str, categoria_id: int) -> dict[str, Any]:
        """Lo que un gasto fijo lleva además: es recurrente, y su subcategoría."""
        cargo = (
            self._suscripciones.listar().set_index("id").loc[int(clave.split(":")[1])]
        )
        misma = _entero(cargo["categoria_id"]) == int(categoria_id)
        return {
            "naturaleza": str(Naturaleza.FIJO),
            "recurrente": True,
            "subcategoria_id": _entero(cargo["subcategoria_id"]) if misma else None,
        }


def _entero(valor: Any) -> int | None:
    return None if pd.isna(valor) else int(valor)


def _etiquetas(lista: object, proyecto: object, deseo_id: object) -> str:
    """
    Las etiquetas de lo que se registra desde el plan: «planeado» y su origen.

    Van separadas por comas, así que a los nombres se les quitan las suyas.
    """
    etiquetas = ["planeado"]
    if not pd.isna(lista):
        etiquetas.append(f"lista {str(lista).replace(',', ' ')}")
    elif not pd.isna(proyecto) and proyecto:
        etiquetas.append(f"proyecto {str(proyecto).replace(',', ' ')}")
    elif not pd.isna(deseo_id):
        etiquetas.append("deseos")
    return ", ".join(" ".join(e.split()) for e in etiquetas)


def _articulo(datos: Mapping[str, Any]) -> Articulo | None:
    """Un renglón de la lista, limpio; None si no tiene nombre."""
    nombre = str(datos.get("nombre") or "").strip()
    if not nombre:
        return None
    cantidad, precio = datos.get("cantidad"), datos.get("precio")
    cantidad = 1.0 if cantidad is None or pd.isna(cantidad) else float(cantidad)
    precio = 0.0 if precio is None or pd.isna(precio) else float(precio)
    if cantidad <= 0:
        raise ListaInvalidaError(f"¿Cuánto llevas de «{nombre}»? Pon más de cero.")
    if precio < 0:
        raise ListaInvalidaError(f"El precio de «{nombre}» va en positivo.")
    return nombre, cantidad, precio
