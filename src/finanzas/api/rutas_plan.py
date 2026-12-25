from __future__ import annotations

from datetime import date
from typing import Annotated, Any

from fastapi import APIRouter, Path, Query, status

from finanzas.api import plan
from finanzas.api.esquemas import (
    CambioDeGasto,
    DecisionDelPlan,
    GastoPlaneado,
    PagoHecho,
    Retiro,
)
from finanzas.api.rutas_movimientos import Clave, recientes
from finanzas.api.servicios import obtener_servicios

rutas = APIRouter(prefix="/plan", tags=["plan"])

Mes = Annotated[str, Path(pattern=r"^20\d{2}-(0[1-9]|1[0-2])$")]


def _primer_dia(mes: str) -> date:
    return date.fromisoformat(f"{mes}-01")


def _plan_de(mes: str) -> dict[str, Any]:
    """El plan rehecho tras un cambio: cambiar un mes mueve los siguientes."""
    return plan.armar_plan(obtener_servicios(), int(mes[:4]), date.today())


@rutas.get("")
def ver(anio: Annotated[int | None, Query(ge=2000, le=2100)] = None) -> dict[str, Any]:
    """La lista de cada mes hasta diciembre del año, y cómo termina."""
    hoy = date.today()
    # Más allá del año siguiente el plan no llega, en la web tampoco.
    elegido = min(max(anio or hoy.year, hoy.year - 1), hoy.year + 1)
    return plan.armar_plan(obtener_servicios(), elegido, hoy)


@rutas.get("/opciones")
def opciones() -> dict[str, Any]:
    """Qué se puede poner en el plan y con qué cuentas se puede pagar."""
    return plan.opciones_de_compra(obtener_servicios(), date.today())


@rutas.put("/{mes}/decision")
def decidir(mes: Mes, datos: DecisionDelPlan) -> dict[str, Any]:
    """Pagar, pagar una parte, posponer o marcar como pagado."""
    plan.decidir(
        obtener_servicios(),
        _primer_dia(mes),
        datos.clave,
        datos.decision,
        datos.monto,
        date.today(),
    )
    return _plan_de(mes)


@rutas.delete("/{mes}/decisiones")
def olvidar(mes: Mes) -> dict[str, Any]:
    """Vuelve el mes a lo que sugiere el plan."""
    obtener_servicios().pagos.olvidar_decisiones(_primer_dia(mes))
    return _plan_de(mes)


@rutas.put("/{mes}/retiro")
def simular_retiro(mes: Mes, datos: Retiro) -> dict[str, Any]:
    """Simula retirar del fondo ese mes; cero lo quita."""
    obtener_servicios().pagos.fijar_retiro(
        _primer_dia(mes), datos.cuenta_id, datos.monto
    )
    return _plan_de(mes)


@rutas.post("/{mes}/gastos", status_code=status.HTTP_201_CREATED)
def planear_gasto(mes: Mes, datos: GastoPlaneado) -> dict[str, Any]:
    """Agrega al plan un gasto que todavía no se hace; no se registra."""
    obtener_servicios().pagos.planear_gasto(_primer_dia(mes), **datos.model_dump())
    return _plan_de(mes)


@rutas.put("/{mes}/gastos/{gasto_id}")
def cambiar_gasto(mes: Mes, gasto_id: int, datos: CambioDeGasto) -> dict[str, Any]:
    """Cambia la fecha, la cuenta o el monto de algo que ya está en el plan."""
    obtener_servicios().pagos.cambiar_gasto_planeado(
        gasto_id, _primer_dia(mes), **datos.model_dump()
    )
    return _plan_de(mes)


@rutas.post("/{mes}/registro", status_code=status.HTTP_201_CREATED)
def registrar(mes: Mes, datos: PagoHecho, clave: Clave = None) -> dict[str, Any]:
    """Registra como gasto una compra o un gasto fijo del plan, y lo tacha."""
    with recientes.candado:
        if recientes.buscar(clave) is None:
            movimiento_id = obtener_servicios().compras.registrar(**datos.model_dump())
            recientes.anotar(clave, movimiento_id)
    return _plan_de(mes)


@rutas.delete("/{mes}/gastos/{gasto_id}")
def quitar_gasto(mes: Mes, gasto_id: int) -> dict[str, Any]:
    obtener_servicios().pagos.quitar_gasto_planeado(gasto_id)
    return _plan_de(mes)
