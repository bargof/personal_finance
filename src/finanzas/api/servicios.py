from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache

from finanzas.application.services.analytics_service import AnalyticsService
from finanzas.application.services.catalogos_service import CatalogosService
from finanzas.application.services.compras_service import ComprasService
from finanzas.application.services.deseos_service import DeseosService
from finanzas.application.services.metas_service import MetasService
from finanzas.application.services.movimientos_service import MovimientosService
from finanzas.application.services.pagos_service import PagosService
from finanzas.application.services.patrimonio_service import PatrimonioService
from finanzas.application.services.presupuesto_service import PresupuestoService
from finanzas.application.services.proyectos_service import ProyectosService
from finanzas.application.services.suscripciones_service import SuscripcionesService


@dataclass(frozen=True, slots=True)
class Servicios:
    """Los servicios que consume la API; no guardan estado entre peticiones."""

    movimientos: MovimientosService = field(default_factory=MovimientosService)
    catalogos: CatalogosService = field(default_factory=CatalogosService)
    presupuesto: PresupuestoService = field(default_factory=PresupuestoService)
    metas: MetasService = field(default_factory=MetasService)
    patrimonio: PatrimonioService = field(default_factory=PatrimonioService)
    suscripciones: SuscripcionesService = field(default_factory=SuscripcionesService)
    analytics: AnalyticsService = field(default_factory=AnalyticsService)
    proyectos: ProyectosService = field(default_factory=ProyectosService)
    deseos: DeseosService = field(default_factory=DeseosService)
    pagos: PagosService = field(default_factory=PagosService)
    compras: ComprasService = field(default_factory=ComprasService)


@lru_cache(maxsize=1)
def obtener_servicios() -> Servicios:
    """Construye los servicios una vez; cada operación abre su conexión."""
    return Servicios()
