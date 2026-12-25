from __future__ import annotations

import sqlite3
from datetime import date

import pytest

from finanzas.application.services.compras_service import ComprasService
from finanzas.application.services.deseos_service import DeseosService
from finanzas.application.services.movimientos_service import MovimientosService
from finanzas.application.services.pagos_service import PagosService
from finanzas.application.services.patrimonio_service import PatrimonioService
from finanzas.application.services.proyectos_service import ProyectosService
from finanzas.application.services.suscripciones_service import SuscripcionesService
from finanzas.data.database import init_database
from finanzas.data.repositories.catalogos_repository import CatalogosRepository
from finanzas.data.repositories.deseos_repository import DeseosRepository
from finanzas.data.repositories.ingresos_fijos_repository import (
    IngresosFijosRepository,
)
from finanzas.data.repositories.listas_repository import ListasRepository
from finanzas.data.repositories.movimientos_repository import MovimientosRepository
from finanzas.data.repositories.patrimonio_repository import PatrimonioRepository
from finanzas.data.repositories.plan_repository import PlanRepository
from finanzas.data.repositories.proyectos_repository import ProyectosRepository
from finanzas.data.repositories.suscripciones_repository import SuscripcionesRepository

# ═══════════════════════════════════════════════════════════
# Comprar desde el plan
#
# Una lista del súper, un deseo o algo de un proyecto se pone en
# el plan con su fecha y su cuenta. Lo que importa fijar es qué
# dinero usa cada una, y que el plan y las listas no se
# contradigan sobre qué ya se compró.
# ═══════════════════════════════════════════════════════════

HOY = date(2026, 9, 10)
SEPTIEMBRE = date(2026, 9, 1)
OCTUBRE = date(2026, 10, 1)


@pytest.fixture
def patrimonio(db_path) -> PatrimonioService:
    return PatrimonioService(PatrimonioRepository(db_path))


@pytest.fixture
def pagos(db_path, patrimonio, ids_catalogo) -> PagosService:
    """Diez mil en la cuenta y nada que pagar."""
    patrimonio.verificar_saldo(ids_catalogo["cuenta"], SEPTIEMBRE, 10_000.0)
    return PagosService(
        MovimientosRepository(db_path),
        SuscripcionesRepository(db_path),
        patrimonio,
        IngresosFijosRepository(db_path),
        PlanRepository(db_path),
    )


@pytest.fixture
def deseos(db_path) -> DeseosService:
    return DeseosService(DeseosRepository(db_path))


@pytest.fixture
def movimientos(db_path) -> MovimientosService:
    return MovimientosService(
        MovimientosRepository(db_path), CatalogosRepository(db_path)
    )


@pytest.fixture
def compras(db_path, pagos, movimientos) -> ComprasService:
    return ComprasService(
        ListasRepository(db_path),
        DeseosRepository(db_path),
        pagos,
        movimientos,
        CatalogosRepository(db_path),
        SuscripcionesRepository(db_path),
    )


@pytest.fixture
def vales(db_path, patrimonio) -> int:
    """Una tarjeta de vales con 1,000."""
    cuenta = CatalogosRepository(db_path).crear_cuenta("Vales despensa", "Vales")
    patrimonio.verificar_saldo(cuenta, SEPTIEMBRE, 1_000.0)
    return cuenta


@pytest.fixture
def tarjeta(patrimonio, db_path, ids_catalogo) -> int:
    """La tarjeta corta el 15 y se paga el 5 del mes siguiente."""
    PatrimonioRepository(db_path).guardar_calendario_deuda(
        ids_catalogo["tarjeta"], 15, 5, None
    )
    return ids_catalogo["tarjeta"]


def _mes(pagos, mes=SEPTIEMBRE):
    return next(m for m in pagos.plan(SEPTIEMBRE, HOY) if m.mes == mes)


def _de(mes, concepto):
    return next(
        (r for r in mes.resoluciones if r.obligacion.concepto.startswith(concepto)),
        None,
    )


# ── Listas del súper ─────────────────────────────────────


def test_una_lista_suma_cantidad_por_precio(compras):
    compras.guardar_lista(
        "Quincena",
        [
            {"nombre": "Leche", "cantidad": 4, "precio": 28.5},
            {"nombre": "Huevo", "cantidad": None, "precio": 90},
            {"nombre": "Pan", "cantidad": 1, "precio": None},
            {"nombre": "  ", "cantidad": 3, "precio": 10},
        ],
    )
    (lista,) = compras.listas()

    assert [a["nombre"] for a in lista["articulos"]] == ["Leche", "Huevo", "Pan"]
    assert lista["total"] == 204.0


def test_guardar_una_lista_la_reemplaza_entera(compras):
    lista_id = compras.guardar_lista("Quincena", [{"nombre": "Leche", "precio": 28}])
    compras.guardar_lista("Mensual", [{"nombre": "Arroz", "precio": 40}], lista_id)
    (lista,) = compras.listas()

    assert (lista["id"], lista["nombre"], lista["total"]) == (lista_id, "Mensual", 40)


@pytest.mark.parametrize(
    ("nombre", "articulo", "mensaje"),
    [
        ("", {"nombre": "Leche"}, "nombre"),
        ("Quincena", {"nombre": "Leche"}, "Ya tienes"),
        ("Otra", {"nombre": "Leche", "cantidad": 0}, "más de cero"),
        ("Otra", {"nombre": "Leche", "precio": -1}, "positivo"),
    ],
)
def test_una_lista_se_valida(compras, nombre, articulo, mensaje):
    compras.guardar_lista("Quincena", [])
    with pytest.raises(ValueError, match=mensaje):
        compras.guardar_lista(nombre, [articulo])


def test_borrar_la_lista_no_borra_lo_planeado(compras, pagos):
    lista_id = compras.guardar_lista("Quincena", [{"nombre": "Leche", "precio": 28}])
    pagos.planear_gasto(SEPTIEMBRE, "Quincena", 28.0, lista_id=lista_id)
    assert pagos.gastos_planeados()["origen"].tolist() == ["Súper"]
    compras.eliminar_lista(lista_id)

    assert pagos.gastos_planeados()["origen"].tolist() == ["Gasto planeado"]


# ── Con qué se paga ──────────────────────────────────────


def test_la_fecha_manda_sobre_el_mes(pagos, ids_catalogo):
    pagos.planear_gasto(
        SEPTIEMBRE, "Botas", 1_800.0, date(2026, 10, 12), ids_catalogo["cuenta"]
    )

    assert _de(_mes(pagos), "Botas") is None
    botas = _de(_mes(pagos, OCTUBRE), "Botas")
    assert botas.obligacion.vence == date(2026, 10, 12)
    assert botas.pagado == 1_800.0


def test_con_vales_no_usa_el_efectivo(pagos, vales):
    antes = _mes(pagos)
    pagos.planear_gasto(SEPTIEMBRE, "Súper", 700.0, date(2026, 9, 12), vales)
    pagos.planear_gasto(SEPTIEMBRE, "Farmacia", 500.0, date(2026, 9, 20), vales)
    despues = _mes(pagos)

    assert despues.balance == antes.balance
    assert despues.a_pagar == antes.a_pagar
    assert despues.obligaciones == antes.obligaciones
    assert "te quedarían $300.00" in _de(despues, "Súper").razon
    assert "faltan $200.00" in _de(despues, "Farmacia").razon


def test_lo_comprado_con_vales_ya_no_cuenta_contra_ellos(pagos, vales):
    primero = pagos.planear_gasto(SEPTIEMBRE, "Súper", 700.0, date(2026, 9, 12), vales)
    pagos.planear_gasto(SEPTIEMBRE, "Farmacia", 500.0, date(2026, 9, 20), vales)
    pagos.decidir(SEPTIEMBRE, f"planeado:{primero}", "pagado")

    assert "te quedarían $500.00" in _de(_mes(pagos), "Farmacia").razon


def test_con_tarjeta_se_paga_cuando_toca_la_tarjeta(pagos, tarjeta):
    """Comprado el 12, entra en el corte del 15 y se paga el 5 de octubre."""
    antes = _mes(pagos)
    pagos.planear_gasto(SEPTIEMBRE, "Botas", 1_800.0, date(2026, 9, 12), tarjeta)
    septiembre, octubre = _mes(pagos), _mes(pagos, OCTUBRE)

    assert septiembre.balance == antes.balance
    assert "05/10/2026" in _de(septiembre, "Botas").razon
    cargo = _de(octubre, "Botas")
    assert cargo.obligacion.vence == date(2026, 10, 5)
    assert cargo.pagado == 1_800.0
    assert cargo.obligacion.posponible


def test_despues_del_corte_se_paga_un_mes_mas_tarde(pagos, tarjeta):
    pagos.planear_gasto(SEPTIEMBRE, "Botas", 1_800.0, date(2026, 9, 15), tarjeta)
    pagos.planear_gasto(SEPTIEMBRE, "Mochila", 900.0, date(2026, 9, 16), tarjeta)
    se_paga = pagos.gastos_planeados().set_index("concepto")["se_paga"]

    assert se_paga["Botas"] == date(2026, 10, 5)
    assert se_paga["Mochila"] == date(2026, 11, 5)


def test_al_comprarlo_con_tarjeta_ya_no_se_pide_aparte(pagos, tarjeta):
    """Desde que se compra, lo que falta lo dice el saldo de la tarjeta."""
    gasto = pagos.planear_gasto(
        SEPTIEMBRE, "Botas", 1_800.0, date(2026, 9, 12), tarjeta
    )
    pagos.decidir(SEPTIEMBRE, f"planeado:{gasto}", "pagado")

    assert _de(_mes(pagos), "Botas").ya_pagado
    assert _de(_mes(pagos, OCTUBRE), "Botas") is None


def test_una_tarjeta_sin_ciclo_se_cuenta_en_el_mes_de_la_compra(pagos, ids_catalogo):
    pagos.planear_gasto(
        SEPTIEMBRE, "Botas", 1_800.0, date(2026, 9, 12), ids_catalogo["tarjeta"]
    )
    septiembre = _mes(pagos)

    assert _de(septiembre, "Botas").pagado == 1_800.0
    assert _de(_mes(pagos, OCTUBRE), "Botas") is None


def test_no_se_paga_con_un_prestamo_ni_con_un_fondo(db_path, pagos):
    catalogos = CatalogosRepository(db_path)
    prestamo = catalogos.crear_cuenta("Préstamo", "Préstamo")
    with pytest.raises(ValueError, match="no se puede pagar"):
        pagos.planear_gasto(SEPTIEMBRE, "Botas", 1_800.0, None, prestamo)


def test_cambiar_la_fecha_y_la_cuenta(pagos, vales):
    gasto = pagos.planear_gasto(SEPTIEMBRE, "Súper", 700.0, date(2026, 9, 12))
    pagos.cambiar_gasto_planeado(
        gasto, SEPTIEMBRE, "Súper", 650.0, date(2026, 10, 3), vales
    )
    fila = pagos.gastos_planeados().iloc[0]

    assert (fila["mes"], fila["monto"], fila["cuenta_id"]) == (OCTUBRE, 650.0, vales)
    with pytest.raises(ValueError, match="ya no está"):
        pagos.cambiar_gasto_planeado(999, SEPTIEMBRE, "Súper", 1.0)


def test_el_super_se_propone_con_vales_y_lo_demas_no(compras, ids_catalogo):
    assert compras.cuenta_sugerida(del_super=True, hoy=HOY) == ids_catalogo["cuenta"]


def test_con_vales_el_super_los_propone(compras, vales, ids_catalogo):
    assert compras.cuenta_sugerida(del_super=True, hoy=HOY) == vales
    assert compras.cuenta_sugerida(del_super=False, hoy=HOY) == ids_catalogo["cuenta"]


# ── Deseos y proyectos ───────────────────────────────────


def test_lo_de_un_proyecto_no_se_mezcla_con_los_deseos(deseos, db_path):
    deseos.agregar("Botas", 1_800.0)
    deseos.agregar("Lámpara", 600.0, proyecto="Mudanza")
    proyectos = ProyectosService(ProyectosRepository(db_path))

    assert deseos.listar()["nombre"].tolist() == ["Botas"]
    assert deseos.listar(proyecto="Mudanza")["nombre"].tolist() == ["Lámpara"]
    assert len(deseos.listar(proyecto=None)) == 2
    mudanza = proyectos.listar().set_index("proyecto").loc["Mudanza"]
    assert mudanza["por_comprar"] == 600.0


def test_renombrar_o_borrar_el_proyecto_no_pierde_sus_cosas(deseos, db_path):
    proyectos = ProyectosService(ProyectosRepository(db_path))
    proyecto = proyectos.crear("Mudanza")
    deseos.agregar("Lámpara", 600.0, proyecto="Mudanza")
    proyectos.actualizar(proyecto, nombre="Casa nueva")
    assert deseos.listar(proyecto="Casa nueva")["nombre"].tolist() == ["Lámpara"]

    proyectos.eliminar(proyecto)
    assert deseos.listar()["nombre"].tolist() == ["Lámpara"]


def test_lo_planeado_no_se_ofrece_otra_vez(compras, deseos, pagos):
    botas = deseos.agregar("Botas", 1_800.0)
    deseos.agregar("Lámpara", 600.0, proyecto="Mudanza")
    pagos.planear_gasto(SEPTIEMBRE, "Botas", 1_800.0, date(2026, 9, 12), deseo_id=botas)

    assert compras.por_comprar(HOY)["nombre"].tolist() == ["Lámpara"]
    # Lo que se planeó para un mes que ya pasó y no se compró, sí.
    assert len(compras.por_comprar(date(2026, 10, 2))) == 2


def test_tacharlo_en_el_plan_lo_saca_de_la_lista(deseos, pagos):
    botas = deseos.agregar("Botas", 1_800.0)
    gasto = pagos.planear_gasto(SEPTIEMBRE, "Botas", 1_800.0, deseo_id=botas)
    clave = f"planeado:{gasto}"

    pagos.decidir(SEPTIEMBRE, clave, "pagado")
    assert deseos.listar().empty

    pagos.desmarcar_pagado(SEPTIEMBRE, clave)
    assert deseos.listar()["nombre"].tolist() == ["Botas"]

    pagos.decidir(SEPTIEMBRE, clave, "pagado")
    pagos.olvidar_decisiones(SEPTIEMBRE)
    assert deseos.listar()["nombre"].tolist() == ["Botas"]
    assert not _de(_mes(pagos), "Botas").ya_pagado


def test_comprarlo_en_la_lista_lo_tacha_en_el_plan(deseos, pagos):
    botas = deseos.agregar("Botas", 1_800.0)
    gasto = pagos.planear_gasto(SEPTIEMBRE, "Botas", 1_800.0, deseo_id=botas)

    deseos.marcar_comprado(botas)
    assert _de(_mes(pagos), "Botas").ya_pagado

    # Y devolverlo lo regresa al plan, aunque se haya tachado en los dos.
    pagos.decidir(SEPTIEMBRE, f"planeado:{gasto}", "pagado")
    deseos.devolver_a_la_lista(botas)
    assert not _de(_mes(pagos), "Botas").ya_pagado


# ── Una base de antes ────────────────────────────────────


def test_una_base_anterior_conserva_lo_planeado(tmp_path):
    ruta = str(tmp_path / "vieja.db")
    init_database(ruta)
    with sqlite3.connect(ruta) as conexion:
        conexion.executescript(
            """
            DROP VIEW v_deseos;
            DROP VIEW v_proyectos;
            DROP TABLE plan_gastos;
            DROP TABLE listas_super;
            DROP TABLE lista_super_articulos;
            DROP TABLE deseos;
            CREATE TABLE deseos (
                id INTEGER PRIMARY KEY AUTOINCREMENT, nombre TEXT NOT NULL,
                costo REAL NOT NULL, categoria_id INTEGER,
                prioridad TEXT NOT NULL DEFAULT 'Media',
                enlace TEXT NOT NULL DEFAULT '', notas TEXT NOT NULL DEFAULT '',
                comprado_en TEXT,
                creado_en TEXT NOT NULL DEFAULT (datetime('now'))
            );
            CREATE TABLE plan_gastos (
                id INTEGER PRIMARY KEY AUTOINCREMENT, mes TEXT NOT NULL,
                concepto TEXT NOT NULL, monto REAL NOT NULL CHECK (monto > 0)
            );
            INSERT INTO plan_gastos (mes, concepto, monto)
                 VALUES ('2027-01', 'Viaje', 1800);
            INSERT INTO deseos (nombre, costo) VALUES ('Botas', 1800);
            """
        )
    init_database(ruta)

    (gasto,) = PlanRepository(ruta).gastos()
    assert (gasto["concepto"], gasto["fecha"], gasto["cuenta"]) == ("Viaje", None, None)
    assert DeseosRepository(ruta).listar()["nombre"].tolist() == ["Botas"]


# ── Registrar lo planeado ────────────────────────────────


def _categoria(db_path, nombre: str) -> int:
    categorias = CatalogosRepository(db_path).listar_categorias()
    return int(categorias.set_index("nombre").loc[nombre, "id"])


def test_registrar_el_super_baja_los_vales_y_lo_tacha(
    db_path, pagos, compras, movimientos, patrimonio, vales
):
    lista = compras.guardar_lista("Quincena", [{"nombre": "Leche", "precio": 300}])
    gasto = pagos.planear_gasto(
        SEPTIEMBRE, "Quincena", 300.0, HOY, vales, lista_id=lista
    )
    clave = f"planeado:{gasto}"
    pedido = compras.por_registrar()[clave]
    assert (pedido["monto"], pedido["cuenta_id"]) == (300.0, vales)
    assert pedido["categoria_id"] == _categoria(db_path, "Supermercado")

    # Costó más de lo planeado: vale lo que se registra.
    movimiento = compras.registrar(
        f"planeado:{gasto}", HOY, 320.0, vales, pedido["categoria_id"]
    )
    guardado = movimientos.obtener(movimiento)
    assert guardado["monto"] == 320.0
    assert guardado["etiquetas"] == "planeado, lista Quincena"
    saldos = patrimonio.saldos(HOY).set_index("cuenta_id")["saldo"]
    assert saldos[vales] == 680.0
    hecho = _de(_mes(pagos), "Quincena")
    assert hecho.ya_pagado
    assert hecho.obligacion.monto == 320.0
    assert compras.por_registrar() == {}

    with pytest.raises(ValueError, match="ya está registrado"):
        compras.registrar(
            f"planeado:{gasto}", HOY, 320.0, vales, pedido["categoria_id"]
        )
    with pytest.raises(ValueError, match="borra su movimiento"):
        pagos.desmarcar_pagado(SEPTIEMBRE, clave)
    pagos.olvidar_decisiones(SEPTIEMBRE)
    assert _de(_mes(pagos), "Quincena").ya_pagado


def test_al_registrarla_no_cuenta_dos_veces(db_path, pagos, compras, ids_catalogo):
    """Lo que queda es lo mismo antes y después: el efectivo ya bajó."""
    cuenta = ids_catalogo["cuenta"]
    gasto = pagos.planear_gasto(SEPTIEMBRE, "Silla", 900.0, HOY, cuenta)
    pagos.decidir(SEPTIEMBRE, f"planeado:{gasto}", "parcial", 100.0)
    pagos.decidir(SEPTIEMBRE, f"planeado:{gasto}", None)
    antes = _mes(pagos).balance
    compras.registrar(
        f"planeado:{gasto}", HOY, 900.0, cuenta, _categoria(db_path, "Compras")
    )
    assert _mes(pagos).balance == antes == 9_100.0


def test_borrar_el_movimiento_la_deja_pendiente(
    db_path, pagos, compras, movimientos, ids_catalogo
):
    cuenta = ids_catalogo["cuenta"]
    gasto = pagos.planear_gasto(SEPTIEMBRE, "Silla", 900.0, HOY, cuenta)
    movimiento = compras.registrar(
        f"planeado:{gasto}", HOY, 900.0, cuenta, _categoria(db_path, "Compras")
    )
    movimientos.eliminar(movimiento)
    assert not _de(_mes(pagos), "Silla").ya_pagado
    assert f"planeado:{gasto}" in compras.por_registrar()


def test_lo_de_un_proyecto_se_registra_en_el(
    db_path, pagos, compras, movimientos, deseos, ids_catalogo
):
    """Y si se compra antes de lo planeado, pasa a su mes de verdad."""
    cuenta = ids_catalogo["cuenta"]
    cosa = deseos.agregar("Lámpara", 600.0, proyecto="Mudanza")
    gasto = pagos.planear_gasto(
        OCTUBRE, "Lámpara", 600.0, date(2026, 10, 5), cuenta, deseo_id=cosa
    )
    pagos.decidir(OCTUBRE, f"planeado:{gasto}", "parcial", 100.0)
    movimiento = compras.registrar(
        f"planeado:{gasto}", HOY, 600.0, cuenta, _categoria(db_path, "Compras")
    )
    guardado = movimientos.obtener(movimiento)
    assert guardado["proyecto"] == "Mudanza"
    assert guardado["etiquetas"] == "planeado, proyecto Mudanza"
    assert deseos.listar(proyecto="Mudanza").empty
    assert _de(_mes(pagos), "Lámpara").ya_pagado
    assert pagos.decisiones(OCTUBRE) == {}


def test_una_compra_no_se_registra_antes_de_hacerla(
    db_path, pagos, compras, ids_catalogo
):
    cuenta = ids_catalogo["cuenta"]
    categoria = _categoria(db_path, "Compras")
    gasto = pagos.planear_gasto(SEPTIEMBRE, "Silla", 900.0, HOY, cuenta)
    with pytest.raises(ValueError, match="no antes"):
        compras.registrar(
            f"planeado:{gasto}", date(2999, 1, 1), 900.0, cuenta, categoria
        )
    with pytest.raises(ValueError, match="ya no está en el plan"):
        compras.registrar("planeado:999", HOY, 900.0, cuenta, categoria)
    with pytest.raises(ValueError, match="esa cuenta"):
        compras.registrar(f"planeado:{gasto}", HOY, 900.0, 999, categoria)


# ── Registrar un gasto fijo ──────────────────────────────


@pytest.fixture
def renta(db_path) -> int:
    """La renta del día 1, que se paga con el dinero del mes anterior."""
    catalogos = CatalogosRepository(db_path)
    vivienda = _categoria(db_path, "Vivienda")
    subcategorias = catalogos.listar_subcategorias(vivienda)
    return SuscripcionesService(SuscripcionesRepository(db_path), catalogos).crear(
        servicio="Renta",
        costo_por_cobro=3_000.0,
        categoria_id=vivienda,
        subcategoria_id=int(subcategorias.iloc[0]["id"]),
        proximo_cobro=OCTUBRE,
        clase="Gasto fijo",
        necesidad="Esencial",
    )


def test_registrar_la_renta_paga_la_suya_y_no_otra(
    db_path, pagos, compras, movimientos, renta, ids_catalogo
):
    """
    Pagada el 10, la de octubre queda lejos de su fecha y la de septiembre,
    cerca. Vale para la que se marcó, y el efectivo se cuenta una vez.
    """
    clave = f"fijo:{renta}:2026-10-01"
    septiembre = f"fijo:{renta}:2026-09-01"
    antes = {r.obligacion.clave: r.ya_pagado for r in _mes(pagos).resoluciones}
    assert antes == {clave: False, septiembre: False}
    balance = _mes(pagos).balance

    pedido = compras.por_registrar([clave])[clave]
    assert (pedido["monto"], pedido["etiquetas"]) == (3_000.0, "planeado, gasto fijo")
    movimiento = compras.registrar(
        clave, HOY, 3_000.0, ids_catalogo["cuenta"], pedido["categoria_id"]
    )
    guardado = movimientos.obtener(movimiento)
    assert (guardado["naturaleza"], bool(guardado["recurrente"])) == ("Fijo", True)
    assert guardado["subcategoria"]

    despues = {r.obligacion.clave: r.ya_pagado for r in _mes(pagos).resoluciones}
    assert despues == {septiembre: False}
    calendario = pagos.calendario(SEPTIEMBRE, HOY).set_index("fecha")
    assert calendario.loc[OCTUBRE, "movimiento_id"] == movimiento
    assert _mes(pagos).balance == balance
    assert clave in pagos.registrados()

    with pytest.raises(ValueError, match="ya está registrado"):
        compras.registrar(
            clave, HOY, 3_000.0, ids_catalogo["cuenta"], pedido["categoria_id"]
        )
    with pytest.raises(ValueError, match="borra su movimiento"):
        pagos.desmarcar_pagado(SEPTIEMBRE, clave)

    movimientos.eliminar(movimiento)
    assert not {r.obligacion.clave: r for r in _mes(pagos).resoluciones}[
        clave
    ].ya_pagado


def test_un_gasto_fijo_ya_reconocido_no_se_registra_otra_vez(
    db_path, compras, movimientos, renta, ids_catalogo
):
    """Una lista vieja en el teléfono no debe duplicar la renta."""
    vivienda = _categoria(db_path, "Vivienda")
    cuenta = ids_catalogo["cuenta"]
    movimientos.registrar(
        fecha=date(2026, 9, 28),
        tipo="Gasto",
        monto=3_000.0,
        categoria_id=vivienda,
        cuenta_id=cuenta,
        descripcion="Pago de renta",
    )
    with pytest.raises(ValueError, match="ya está registrado"):
        compras.registrar(f"fijo:{renta}:2026-10-01", HOY, 3_000.0, cuenta, vivienda)
    with pytest.raises(ValueError, match="ya no está en el plan"):
        compras.registrar("fijo:999:2026-10-01", HOY, 3_000.0, cuenta, vivienda)
