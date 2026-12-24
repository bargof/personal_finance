from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from finanzas.application.services.catalogos_service import CatalogosService
from finanzas.application.services.movimientos_service import MovimientosService
from finanzas.application.services.patrimonio_service import PatrimonioService
from finanzas.config.settings import settings
from finanzas.data.repositories.catalogos_repository import CatalogosRepository
from finanzas.data.seed import preparar_base
from finanzas.domain.enums import TipoCuenta, TipoMovimiento

# ═══════════════════════════════════════════════════════════
# El visor de cuentas del dashboard
#
# Enseña de un vistazo lo que hay en cada cuenta y lo que se
# debe en cada deuda. Es estado de hoy, no del periodo: tiene
# que estar aunque el mes elegido no tenga un solo movimiento.
# ═══════════════════════════════════════════════════════════

DASHBOARD = (
    Path(__file__).resolve().parents[2]
    / "src"
    / "finanzas"
    / "application"
    / "app"
    / "streamlit_app.py"
)


@pytest.fixture
def base_ui(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    """Base limpia a la que apunta la configuración global durante la prueba."""
    ruta = tmp_path / "ui.db"
    preparar_base(str(ruta))
    monkeypatch.setattr(type(settings), "db_path", property(lambda _self: ruta))
    # Los servicios y los cálculos se cachean por proceso; sin esto, la
    # prueba vería la base de la prueba anterior.
    st.cache_resource.clear()
    st.cache_data.clear()

    return str(ruta)


@pytest.fixture
def con_deuda(base_ui: str) -> str:
    """
    Una deuda modelada como cuenta de préstamo, con un abono hecho.

    Es el caso de una colegiatura que se paga en partes: el gasto se
    contó una vez, la deuda vive en su cuenta y cada abono es un
    traspaso hacia ella.
    """
    CatalogosService().crear_cuenta("Colegiatura", TipoCuenta.PRESTAMO, "Universidad")
    catalogos = CatalogosRepository(base_ui)
    cuentas = catalogos.mapa_nombre_id("cuentas")

    ayer = date.today() - timedelta(days=1)
    PatrimonioService().verificar_saldo(cuentas["Colegiatura"], ayer, 30_000.0)
    MovimientosService().registrar(
        fecha=date.today(),
        tipo=TipoMovimiento.TRANSFERENCIA,
        monto=5_000.0,
        categoria_id=catalogos.mapa_nombre_id("categorias")["Traspaso entre cuentas"],
        cuenta_id=cuentas["Cuenta principal"],
        cuenta_destino_id=cuentas["Colegiatura"],
        descripcion="Abono a la colegiatura",
    )

    return base_ui


def _dashboard() -> AppTest:
    prueba = AppTest.from_file(str(DASHBOARD), default_timeout=60)
    prueba.run()

    assert not prueba.exception, [str(e) for e in prueba.exception]
    return prueba


def _metricas(prueba: AppTest) -> dict[str, str]:
    return {metrica.label: metrica.value for metrica in prueba.metric}


def _libro(prueba: AppTest, titulo: str) -> str:
    """El HTML de una columna del libro de cuentas: «Tienes» o «Debes»."""
    return next(
        m.value
        for m in prueba.markdown
        if 'class="libro"' in m.value and f"<span>{titulo}</span>" in m.value
    )


def _renglon(libro_html: str, cuenta: str) -> str:
    """El monto del renglón de una cuenta en el libro."""
    inicio = libro_html.index(f'<span class="libro-nombre">{cuenta}</span>')
    monto = libro_html.index('<span class="libro-monto">', inicio)
    return libro_html[monto:].split(">", 1)[1].split("<", 1)[0]


def _total(libro_html: str) -> str:
    return libro_html.rsplit("<span>", 1)[1].split("<", 1)[0]


def test_el_visor_lista_las_cuentas_con_algo(base_ui):
    """
    Las cuentas con saldo o movimiento tienen su renglón; las vacías, no.

    Con una docena de tarjetas en pantalla no se leía ninguna: lo que está
    en cero y no se movió sólo ocupaba sitio.
    """
    catalogos = CatalogosRepository(base_ui)
    cuentas = catalogos.mapa_nombre_id("cuentas")
    PatrimonioService().verificar_saldo(
        cuentas["Cuenta principal"], date.today() - timedelta(days=1), 1_200.0
    )

    prueba = _dashboard()
    metricas = _metricas(prueba)
    tienes = _libro(prueba, "Tienes")

    assert _renglon(tienes, "Cuenta principal") == "$1,200"
    assert "Inversiones" not in tienes
    assert {
        "Ingreso del mes",
        "Disponible hoy",
        "Por pagar",
        "Queda después de pagar",
    } <= set(metricas)


def test_una_deuda_se_ve_en_positivo_y_baja_con_el_abono(con_deuda):
    """
    La cuenta de préstamo enseña lo que debes, y el abono la reduce.

    30.000 de deuda menos un abono de 5.000 dejan 25.000 debiendo; el
    abono no es un gasto, así que no aparece como tal.
    """
    prueba = _dashboard()
    metricas = _metricas(prueba)
    debes = _libro(prueba, "Debes")

    assert _renglon(debes, "Colegiatura") == "$25,000"
    assert _total(debes) == "$25,000"
    assert metricas["Gastos"] == "$0"


def test_el_visor_esta_aunque_el_periodo_no_tenga_movimientos(con_deuda):
    """
    «Cuánto tengo» no depende del mes que se esté mirando.

    Antes, un periodo sin movimientos cortaba la página entera y no
    quedaba dónde ver las cuentas.
    """
    prueba = AppTest.from_file(str(DASHBOARD), default_timeout=60)
    prueba.session_state["periodo_activo"] = "2020-01"
    prueba.run()

    assert not prueba.exception, [str(e) for e in prueba.exception]
    assert "Colegiatura" in _libro(prueba, "Debes")


def test_el_dashboard_y_pagos_del_mes_dicen_lo_mismo(con_deuda):
    """
    Ingreso y disponible son reales en las dos páginas y coinciden.

    «Por pagar» y «Queda» en Pagos del mes siguen el plan y lo dicen; el
    Dashboard muestra lo real, que es lo que Pagos del mes da como «sin él».
    """
    pagos = AppTest.from_file(
        str(DASHBOARD.parent / "app_pages" / "pagos.py"), default_timeout=60
    )
    pagos.run()
    assert not pagos.exception, [str(e) for e in pagos.exception]

    del_dashboard = _metricas(_dashboard())
    de_pagos = _metricas(pagos)

    for cifra in ("Ingreso del mes", "Disponible hoy"):
        assert del_dashboard[cifra] == de_pagos[cifra], cifra

    por_pagar = next(m for m in pagos.metric if m.label == "Por pagar")
    assert por_pagar.delta.startswith("con tu plan")
    assert por_pagar.delta.endswith(del_dashboard["Por pagar"])
