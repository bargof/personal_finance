from __future__ import annotations

from datetime import date, time

from pydantic import BaseModel, ConfigDict, Field

from finanzas.domain.enums import (
    EstadoMovimiento,
    Naturaleza,
    Necesidad,
    Prioridad,
    TipoMovimiento,
)
from finanzas.domain.plan import Decision

# ═══════════════════════════════════════════════════════════
# Lo que la app puede mandar
#
# Aquí sólo se revisa la forma: tipos, largos y campos
# conocidos. Las reglas del negocio —qué cuenta admite qué, si
# algo se puede posponer— siguen siendo de los servicios.
# ═══════════════════════════════════════════════════════════

Texto = Field(default="", max_length=500)


class Entrada(BaseModel):
    """Base estricta: un campo mal escrito se rechaza en vez de ignorarse."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class MovimientoNuevo(Entrada):
    """
    Un movimiento por registrar.

    `pagado=False` lo deja como adeudo. Sin `fecha_pago`, lo pagado se
    pagó el día del gasto.
    """

    fecha: date
    tipo: TipoMovimiento
    monto: float
    categoria_id: int
    cuenta_id: int
    subcategoria_id: int | None = None
    cuenta_destino_id: int | None = None
    medio_pago_id: int | None = None
    descripcion: str = Texto
    necesidad: Necesidad = Necesidad.ESENCIAL
    naturaleza: Naturaleza = Naturaleza.VARIABLE
    recurrente: bool = False
    planeado: bool = True
    proyecto: str = Texto
    etiquetas: str = Texto
    nota: str = Field(default="", max_length=5000)
    estado: EstadoMovimiento = EstadoMovimiento.CONFIRMADO
    pagado: bool = True
    fecha_pago: date | None = None
    empresa: str = Texto
    lugar: str = Texto
    hora: time | None = None


class MovimientoCambios(Entrada):
    """Lo que cambia de un movimiento; lo que no venga se queda igual."""

    fecha: date | None = None
    tipo: TipoMovimiento | None = None
    monto: float | None = None
    categoria_id: int | None = None
    cuenta_id: int | None = None
    subcategoria_id: int | None = None
    cuenta_destino_id: int | None = None
    medio_pago_id: int | None = None
    descripcion: str | None = Field(default=None, max_length=500)
    necesidad: Necesidad | None = None
    naturaleza: Naturaleza | None = None
    recurrente: bool | None = None
    planeado: bool | None = None
    proyecto: str | None = Field(default=None, max_length=500)
    etiquetas: str | None = Field(default=None, max_length=500)
    nota: str | None = Field(default=None, max_length=5000)
    estado: EstadoMovimiento | None = None
    pagado: bool | None = None
    fecha_pago: date | None = None
    empresa: str | None = Field(default=None, max_length=500)
    lugar: str | None = Field(default=None, max_length=500)
    hora: time | None = None


class Duplicado(Entrada):
    fecha: date


class Pago(Entrada):
    pagado: bool = True
    fecha: date | None = None


class Traspaso(Entrada):
    """Dinero que se mueve entre dos cuentas propias."""

    origen_id: int
    destino_id: int
    monto: float
    fecha: date
    descripcion: str = Texto


class DecisionDelPlan(Entrada):
    """Qué hacer con un concepto del mes; sin decisión, vuelve a la sugerencia."""

    clave: str = Field(min_length=1, max_length=300)
    decision: Decision | None = None
    monto: float | None = Field(default=None, ge=0)


class Retiro(Entrada):
    cuenta_id: int
    monto: float = Field(ge=0)


class GastoPlaneado(Entrada):
    concepto: str = Field(min_length=1, max_length=200)
    monto: float = Field(gt=0)


class SaldoVerificado(Entrada):
    """El saldo como lo enseña el banco: una deuda va en positivo."""

    fecha: date
    saldo: float
    nota: str = Texto


class MetaNueva(Entrada):
    objetivo: str = Field(min_length=1, max_length=200)
    monto_meta: float = Field(gt=0)
    acumulado: float = Field(default=0.0, ge=0)
    aporte_mensual_planeado: float = Field(default=0.0, ge=0)
    fecha_limite: date | None = None
    prioridad: Prioridad = Prioridad.MEDIA
    notas: str = Texto


class Abono(Entrada):
    monto: float = Field(gt=0)


class DeseoNuevo(Entrada):
    nombre: str = Field(min_length=1, max_length=200)
    costo: float = Field(gt=0)
    categoria_id: int | None = None
    prioridad: Prioridad = Prioridad.MEDIA
    enlace: str = Field(default="", max_length=2000)
    notas: str = Texto


class Comprado(Entrada):
    comprado: bool = True
