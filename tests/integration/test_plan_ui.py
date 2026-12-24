from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from finanzas.application.services.catalogos_service import CatalogosService
from finanzas.application.services.movimientos_service import MovimientosService
from finanzas.application.services.pagos_service import PagosService
from finanzas.application.services.patrimonio_service import PatrimonioService
from finanzas.application.services.suscripciones_service import SuscripcionesService
from finanzas.config.settings import settings
from finanzas.data.seed import preparar_base

# ═══════════════════════════════════════════════════════════
# El plan de pagos recorrido con clics: decidir en una cuenta
# se guarda y cambia con cuánto se termina el año.
# ═══════════════════════════════════════════════════════════

PAGINA = (
    Path(__file__).resolve().parents[2]
    / "src"
    / "finanzas"
    / "application"
    / "app"
    / "app_pages"
    / "pagos.py"
)


@pytest.fixture
def con_tarjeta(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> int:
    """Una tarjeta que debe 4,000 y 20,000 disponibles: alcanza para todo."""
    ruta = tmp_path / "ui.db"
    preparar_base(str(ruta))
    monkeypatch.setattr(type(settings), "db_path", property(lambda _self: ruta))
    st.cache_resource.clear()
    st.cache_data.clear()

    cuentas = {
        fila.nombre: int(fila.id) for fila in CatalogosService().cuentas().itertuples()
    }
    patrimonio = PatrimonioService()
    ayer = date.today().replace(day=1)
    patrimonio.verificar_saldo(cuentas["Cuenta principal"], ayer, 20_000.0)
    patrimonio.verificar_saldo(cuentas["Tarjeta crédito"], ayer, 4_000.0)
    patrimonio.fijar_reglas_deuda(cuentas["Tarjeta crédito"], tasa_anual=0.6)
    return cuentas["Tarjeta crédito"]


def _pagina() -> AppTest:
    prueba = AppTest.from_file(str(PAGINA), default_timeout=60)
    prueba.run()
    assert not prueba.exception, [str(e) for e in prueba.exception]
    return prueba


def _ir_al_mes_siguiente(prueba: AppTest) -> None:
    """El mes que sigue al abierto; en diciembre, enero del año siguiente."""
    meses = next(s for s in prueba.segmented_control if s.label == "Mes")
    indice = meses.options.index(meses.value)
    if indice + 1 < len(meses.options):
        meses.set_value(meses.options[indice + 1]).run()
    else:
        anios = next(s for s in prueba.segmented_control if s.label == "Año")
        anios.set_value(anios.options[anios.options.index(anios.value) + 1]).run()
        meses = next(s for s in prueba.segmented_control if s.label == "Mes")
        assert meses.value == "enero"
    assert not prueba.exception, [str(e) for e in prueba.exception]


def _cierre(prueba: AppTest) -> str:
    return next(m.value for m in prueba.metric if m.label.startswith("Terminas "))


def test_cada_cuenta_tiene_su_selector(con_tarjeta):
    prueba = _pagina()

    selectores = [s for s in prueba.segmented_control if s.label == "Qué hacer"]

    assert len(selectores) == 1
    assert selectores[0].value == "Pagar"
    assert "Posponer" in selectores[0].options


def _elegir_anio(prueba: AppTest, anio: int) -> None:
    anios = next(s for s in prueba.segmented_control if s.label == "Año")
    anios.set_value(str(anio)).run()
    assert not prueba.exception, [str(e) for e in prueba.exception]


def test_posponer_se_guarda_y_cambia_el_cierre(con_tarjeta):
    # Los intereses de lo pospuesto corren desde el mes siguiente: en
    # diciembre sólo se ven en el cierre del año que sigue.
    hoy = date.today()
    prueba = _pagina()
    _elegir_anio(prueba, hoy.year + 1)
    antes = _cierre(prueba)
    _elegir_anio(prueba, hoy.year)

    selector = next(s for s in prueba.segmented_control if s.label == "Qué hacer")
    selector.set_value("Posponer").run()
    assert not prueba.exception, [str(e) for e in prueba.exception]

    mes = hoy.replace(day=1)
    decisiones = PagosService().decisiones(mes)
    assert decisiones[f"tarjeta:{con_tarjeta}"][0] == "posponer"
    # Pospuesta, la tarjeta sigue debiéndose con intereses: termina peor.
    _elegir_anio(prueba, hoy.year + 1)
    assert _cierre(prueba) != antes


def test_pagar_una_parte_deja_el_campo_a_la_vista(con_tarjeta):
    """
    El campo del monto no debe desaparecer al elegir «Pagar una parte».

    Pasaba cuando lo que alcanza a pagarse era el monto completo: el
    selector se deducía del pago, volvía a «Pagar» y escondía el campo.
    """
    prueba = _pagina()
    selector = next(s for s in prueba.segmented_control if s.label == "Qué hacer")
    selector.set_value("Pagar una parte").run()
    assert not prueba.exception, [str(e) for e in prueba.exception]

    selector = next(s for s in prueba.segmented_control if s.label == "Qué hacer")
    campo = [n for n in prueba.number_input if n.label == "Cuánto pagas ahora"]
    assert selector.value == "Pagar una parte"
    assert len(campo) == 1

    campo[0].set_value(1_500.0).run()
    assert not prueba.exception, [str(e) for e in prueba.exception]

    mes = date.today().replace(day=1)
    assert PagosService().decisiones(mes)[f"tarjeta:{con_tarjeta}"] == (
        "parcial",
        1_500.0,
    )
    campo = [n for n in prueba.number_input if n.label == "Cuánto pagas ahora"]
    assert len(campo) == 1
    assert campo[0].value == 1_500.0


def test_se_puede_decidir_en_un_mes_siguiente(con_tarjeta):
    """Posponer en septiembre y decidir en octubre qué pasa con ella."""
    prueba = _pagina()
    selector = next(s for s in prueba.segmented_control if s.label == "Qué hacer")
    selector.set_value("Posponer").run()

    _ir_al_mes_siguiente(prueba)

    tarjeta = next(s for s in prueba.segmented_control if s.label == "Qué hacer")
    # Llega del mes anterior como algo que toca pagar.
    assert tarjeta.value == "Pagar"
    tarjeta.set_value("Posponer").run()
    assert not prueba.exception, [str(e) for e in prueba.exception]

    hoy = date.today()
    indice = hoy.year * 12 + hoy.month
    octubre = date(indice // 12, indice % 12 + 1, 1)
    assert PagosService().decisiones(octubre)[f"tarjeta:{con_tarjeta}"][0] == "posponer"


def test_simular_un_retiro_del_fondo(con_tarjeta):
    catalogos = CatalogosService()
    fondo = catalogos.crear_cuenta("Fondo de ahorro", "Ahorro")
    catalogos.actualizar_cuenta(fondo, "Fondo de ahorro", "Ahorro", "", True, True)
    PatrimonioService().verificar_saldo(fondo, date.today().replace(day=1), 10_000.0)
    # Con aportación cada mes el fondo tiene de dónde retirar también en
    # enero, después de que diciembre lo liquida.
    PagosService().crear_simulado(
        "aportacion", "Aportación", 3_000.0, 30, cuenta_id=fondo
    )

    prueba = _pagina()
    _ir_al_mes_siguiente(prueba)

    campo = next(
        n for n in prueba.number_input if n.label == "Retirar de Fondo de ahorro"
    )
    assert not campo.disabled
    campo.set_value(2_500.0).run()
    boton = next(b for b in prueba.button if b.label == "Aplicar" and not b.disabled)
    boton.click().run()
    assert not prueba.exception, [str(e) for e in prueba.exception]

    hoy = date.today()
    indice = hoy.year * 12 + hoy.month
    siguiente = date(indice // 12, indice % 12 + 1, 1)
    assert PagosService().retiro_simulado(siguiente, fondo) == 2_500.0


def test_las_cifras_de_arriba_siguen_las_decisiones(con_tarjeta):
    prueba = _pagina()

    def cifra(nombre):
        return next(m.value for m in prueba.metric if m.label == nombre)

    antes = cifra("Por pagar")
    selector = next(s for s in prueba.segmented_control if s.label == "Qué hacer")
    selector.set_value("Posponer").run()

    assert antes == "$4,000"
    assert cifra("Por pagar") == "$0"
    assert cifra("Queda después de pagar") == "$20,000"


def test_pagar_una_parte_de_algo_que_no_se_pospone_mueve_las_cifras(con_tarjeta):
    """La renta a medias: «Por pagar» baja y el resto pasa al mes siguiente."""
    from finanzas.application.services.suscripciones_service import (
        SuscripcionesService,
    )

    hoy = date.today()
    SuscripcionesService().crear(
        servicio="Renta",
        costo_por_cobro=3_000.0,
        proximo_cobro=date(hoy.year, hoy.month, min(hoy.day + 1, 28)),
        clase="Gasto fijo",
    )
    prueba = _pagina()

    def cifra(nombre):
        return next(m.value for m in prueba.metric if m.label == nombre)

    renta = next(
        i
        for i, s in enumerate(
            s for s in prueba.segmented_control if s.label == "Qué hacer"
        )
        if "Posponer" not in s.options
    )
    antes = cifra("Por pagar")
    [s for s in prueba.segmented_control if s.label == "Qué hacer"][renta].set_value(
        "Pagar una parte"
    ).run()
    campo = next(n for n in prueba.number_input if n.label == "Cuánto pagas ahora")
    campo.set_value(1_000.0).run()
    assert not prueba.exception, [str(e) for e in prueba.exception]

    assert cifra("Por pagar") != antes
    assert any("Pospones \\$2,000" in c.value for c in prueba.caption)


def test_planear_un_gasto_lo_pone_en_el_mes(con_tarjeta):
    prueba = _pagina()
    antes = _cierre(prueba)

    mes = date.today().replace(day=1)
    prueba.text_input(key=f"gasto_planeado_concepto_{mes:%Y-%m}").set_value("Viaje")
    prueba.number_input(key=f"gasto_planeado_monto_{mes:%Y-%m}").set_value(1_500.0)
    next(b for b in prueba.button if b.label == "Agregar al plan").click().run()
    assert not prueba.exception, [str(e) for e in prueba.exception]

    assert PagosService().gastos_planeados(mes)["concepto"].tolist() == ["Viaje"]
    assert _cierre(prueba) != antes
    assert any("**Viaje**" in m.value for m in prueba.markdown)


def test_arriba_ya_no_se_elige_el_mes(con_tarjeta):
    prueba = _pagina()

    assert not [s for s in prueba.selectbox if s.label == "Mes"]


def test_lo_del_mes_anterior_sin_pago_se_pregunta(con_tarjeta):
    hoy = date.today()
    indice = hoy.year * 12 + hoy.month - 2
    anterior = date(indice // 12, indice % 12 + 1, 1)
    SuscripcionesService().crear(
        servicio="Gimnasio",
        costo_por_cobro=500.0,
        proximo_cobro=anterior.replace(day=15),
        clase="Gasto fijo",
    )

    prueba = _pagina()
    meses = next(s for s in prueba.segmented_control if s.label == "Mes")

    # Con lo registrado arranca en el mes en curso.
    assert meses.value == meses.options[0]
    assert any(m.value.startswith("**¿Ya pagaste esto de") for m in prueba.markdown)
    assert any(c.label == "Gimnasio" for c in prueba.checkbox)


def _casilla(prueba: AppTest, concepto: str):
    return next(c for c in prueba.checkbox if c.label.strip("~") == concepto)


def test_una_tarjeta_no_se_marca_pagada(con_tarjeta):
    """
    Lo pagado de una tarjeta lo dice el traspaso que se registra.

    Su casilla no la tacha: pide registrar el pago, y hasta entonces sigue
    por pagar.
    """
    prueba = _pagina()
    selector = next(s for s in prueba.segmented_control if s.label == "Qué hacer")
    assert "Pagado" not in selector.options

    casilla = _casilla(prueba, "Resto del saldo de Tarjeta crédito")
    casilla.check().run()
    assert not prueba.exception, [str(e) for e in prueba.exception]

    mes = date.today().replace(day=1)
    assert PagosService().decisiones(mes) == {}
    assert not _casilla(prueba, "Resto del saldo de Tarjeta crédito").value


def test_el_traspaso_a_la_tarjeta_la_tacha(con_tarjeta):
    """Registrado el pago, la tarjeta sale de lo pendiente y queda tachada."""
    cuentas = {
        fila.nombre: int(fila.id) for fila in CatalogosService().cuentas().itertuples()
    }
    traspaso = int(
        CatalogosService().categorias().query("tipo == 'Transferencia'").iloc[0]["id"]
    )
    MovimientosService().registrar(
        fecha=date.today(),
        tipo="Transferencia",
        monto=4_000.0,
        categoria_id=traspaso,
        cuenta_id=cuentas["Cuenta principal"],
        cuenta_destino_id=con_tarjeta,
        descripcion="Pago de la tarjeta",
    )

    prueba = _pagina()

    pagada = _casilla(prueba, "Pago de Tarjeta crédito")
    assert pagada.label.startswith("~~")
    assert pagada.value and pagada.disabled


def test_marcar_pagado_lo_tacha_y_lo_saca_de_lo_que_pagas(con_tarjeta):
    hoy = date.today()
    SuscripcionesService().crear(
        servicio="Gimnasio",
        costo_por_cobro=500.0,
        proximo_cobro=date(hoy.year, hoy.month, min(hoy.day + 1, 28)),
        clase="Gasto fijo",
    )
    prueba = _pagina()
    antes = next(m for m in prueba.metric if m.label == "Por pagar").value

    casilla = _casilla(prueba, "Gimnasio")
    clave = casilla.key
    casilla.check().run()
    assert not prueba.exception, [str(e) for e in prueba.exception]

    decididas = PagosService().decisiones(hoy.replace(day=1))
    assert [d for d, _ in decididas.values()] == ["pagado"]
    assert next(m for m in prueba.metric if m.label == "Por pagar").value != antes
    assert prueba.checkbox(key=clave).label == "~~Gimnasio~~"

    # Desmarcarla lo regresa a por pagar.
    prueba.checkbox(key=clave).uncheck().run()
    assert not prueba.exception, [str(e) for e in prueba.exception]
    assert PagosService().decisiones(hoy.replace(day=1)) == {}
    assert prueba.checkbox(key=clave).label == "Gimnasio"


def test_una_parte_decidida_hoy_guarda_lo_que_se_debia(con_tarjeta):
    """Así lo que se abone después cuenta para esa parte."""
    prueba = _pagina()
    selector = next(s for s in prueba.segmented_control if s.label == "Qué hacer")
    selector.set_value("Pagar una parte").run()
    campo = next(n for n in prueba.number_input if n.label == "Cuánto pagas ahora")
    campo.set_value(1_500.0).run()
    assert not prueba.exception, [str(e) for e in prueba.exception]

    from finanzas.data.repositories.plan_repository import PlanRepository

    mes = date.today().replace(day=1)
    assert PlanRepository().bases(mes) == {f"tarjeta:{con_tarjeta}": 4_000.0}


def test_se_planea_el_anio_siguiente_completo(con_tarjeta):
    """Al elegir el año que sigue, la lista trae sus doce meses."""
    prueba = _pagina()
    anios = next(s for s in prueba.segmented_control if s.label == "Año")
    hoy = date.today()
    assert anios.options == [str(hoy.year), str(hoy.year + 1)]
    assert anios.value == str(hoy.year)

    anios.set_value(str(hoy.year + 1)).run()
    assert not prueba.exception, [str(e) for e in prueba.exception]
    meses = next(s for s in prueba.segmented_control if s.label == "Mes")
    assert len(meses.options) == 12
    assert meses.value == "enero"
    assert [t.label for t in prueba.tabs] == [
        "Lista del mes",
        f"Cómo termina {hoy.year + 1}",
    ]
    assert any(
        m.label == f"Terminas diciembre {hoy.year + 1} con" for m in prueba.metric
    )


def test_las_cifras_de_arriba_siguen_al_mes_abierto(con_tarjeta):
    """Otro mes, como se planeó; al volver al de hoy, las reales."""
    prueba = _pagina()
    etiquetas = [m.label for m in prueba.metric]
    assert "Ingreso del mes" in etiquetas

    _ir_al_mes_siguiente(prueba)
    meses = next(s for s in prueba.segmented_control if s.label == "Mes")
    etiquetas = [m.label for m in prueba.metric]
    assert f"Entra en {meses.value}" in etiquetas
    assert f"Empiezas {meses.value} con" in etiquetas
    assert "Ingreso del mes" not in etiquetas

    # Al salir y volver, la página abre otra vez el mes de hoy.
    otra = _pagina()
    assert "Ingreso del mes" in [m.label for m in otra.metric]
