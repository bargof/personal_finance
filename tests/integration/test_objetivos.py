from __future__ import annotations

from datetime import date

import pytest

from finanzas.application.services.deseos_service import DeseosService
from finanzas.application.services.patrimonio_service import PatrimonioService
from finanzas.data.repositories.catalogos_repository import CatalogosRepository
from finanzas.data.repositories.deseos_repository import DeseosRepository
from finanzas.data.repositories.patrimonio_repository import PatrimonioRepository

# ═══════════════════════════════════════════════════════════
# Lo que dibujan las tarjetas de cuentas y los objetivos: cómo
# se movió cada saldo desde el cierre y qué es seguro comprar.
# ═══════════════════════════════════════════════════════════


@pytest.fixture
def deseos(db_path) -> DeseosService:
    servicio = DeseosService(DeseosRepository(db_path))
    servicio.agregar("Audífonos", 650.0, prioridad="Media")
    servicio.agregar("Botas", 1_800.0, prioridad="Alta")
    servicio.agregar("Viaje", 9_000.0, prioridad="Alta")
    return servicio


def test_es_seguro_si_queda_el_colchon(deseos):
    compras = deseos.compras_seguras(2_000.0, tope=0.0, colchon=500.0).set_index(
        "nombre"
    )

    assert bool(compras.loc["Audífonos", "seguro"])
    assert compras.loc["Audífonos", "queda"] == 1_350.0
    # Cabe, pero dejaría menos que el colchón.
    assert not bool(compras.loc["Botas", "seguro"])
    assert "colchón" in compras.loc["Botas", "motivo"]
    assert not bool(compras.loc["Viaje", "seguro"])


def test_el_tope_manda_aunque_alcance(deseos):
    compras = deseos.compras_seguras(50_000.0, tope=1_000.0).set_index("nombre")

    assert bool(compras.loc["Audífonos", "seguro"])
    assert not bool(compras.loc["Botas", "seguro"])
    assert "tope" in compras.loc["Botas", "motivo"]


def test_los_seguros_van_primero_por_prioridad(deseos):
    compras = deseos.compras_seguras(50_000.0)

    assert compras["nombre"].tolist() == ["Botas", "Viaje", "Audífonos"]


def test_la_regla_se_guarda(db_path):
    catalogos = CatalogosRepository(db_path)
    reglas = catalogos.leer_reglas()
    reglas.compra_segura_tope = 2_000.0
    reglas.compra_segura_colchon = 5_000.0
    catalogos.guardar_reglas(reglas)

    leidas = catalogos.leer_reglas()
    assert (leidas.compra_segura_tope, leidas.compra_segura_colchon) == (
        2_000.0,
        5_000.0,
    )


def test_desde_el_cierre_termina_en_el_resumen(db_path, ids_catalogo):
    patrimonio = PatrimonioService(PatrimonioRepository(db_path))
    patrimonio.verificar_saldo(ids_catalogo["cuenta"], date(2026, 9, 30), 1_000.0)
    patrimonio.verificar_saldo(ids_catalogo["cuenta"], date(2026, 10, 10), 1_500.0)
    patrimonio.verificar_saldo(ids_catalogo["tarjeta"], date(2026, 9, 30), 400.0)
    hoy = date(2026, 10, 15)

    cierre, por_cuenta, totales = patrimonio.desde_el_cierre(hoy)
    resumen = patrimonio.resumen(hoy)

    assert cierre == date(2026, 9, 30)
    assert len(totales["activos"]) == 16
    assert por_cuenta[ids_catalogo["cuenta"]][0] == 1_000.0
    assert por_cuenta[ids_catalogo["cuenta"]][-1] == 1_500.0
    assert totales["activos"][-1] == resumen["activos"]
    assert totales["pasivos"][-1] == resumen["pasivos"]
    assert totales["patrimonio_neto"][-1] == resumen["patrimonio_neto"]
