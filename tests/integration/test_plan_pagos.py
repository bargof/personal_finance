from __future__ import annotations

from datetime import date

import pandas as pd
import pytest

from finanzas.application.services.movimientos_service import MovimientosService
from finanzas.application.services.pagos_service import (
    PASADOS_PLAN,
    PASADOS_REGISTROS,
    PagosService,
)
from finanzas.application.services.patrimonio_service import PatrimonioService
from finanzas.application.services.suscripciones_service import SuscripcionesService
from finanzas.data.repositories.catalogos_repository import CatalogosRepository
from finanzas.data.repositories.ingresos_fijos_repository import (
    IngresosFijosRepository,
)
from finanzas.data.repositories.movimientos_repository import MovimientosRepository
from finanzas.data.repositories.patrimonio_repository import PatrimonioRepository
from finanzas.data.repositories.plan_repository import PlanRepository
from finanzas.data.repositories.suscripciones_repository import SuscripcionesRepository
from finanzas.domain.enums import ClaseCargo, TipoMovimiento

# ═══════════════════════════════════════════════════════════
# El plan de pagos armado con lo que hay en la base: qué pagar
# primero, cómo quedan los meses hasta diciembre y con cuánto
# se termina el año.
# ═══════════════════════════════════════════════════════════

HOY = date(2026, 9, 20)
SEPTIEMBRE = date(2026, 9, 1)


@pytest.fixture
def patrimonio(db_path: str) -> PatrimonioService:
    return PatrimonioService(PatrimonioRepository(db_path))


@pytest.fixture
def pagos(db_path, patrimonio) -> PagosService:
    return PagosService(
        MovimientosRepository(db_path),
        SuscripcionesRepository(db_path),
        patrimonio,
        IngresosFijosRepository(db_path),
        PlanRepository(db_path),
    )


@pytest.fixture
def escenario(db_path, pagos, patrimonio, ids_catalogo):
    """
    El caso que motivó el plan: no alcanza para todo.

    Hay 6,000 en la cuenta; la renta de 3,000 no se puede posponer, la
    tarjeta debe 4,000 al 65 % y un adeudo de 4,000 se puede dejar hasta
    diciembre. Entran 7,000 de nómina cada mes.
    """
    catalogos = CatalogosRepository(db_path)
    adeudo = catalogos.crear_cuenta("Adeudo escuela", "Préstamo")
    patrimonio.verificar_saldo(ids_catalogo["cuenta"], date(2026, 9, 1), 6_000.0)
    patrimonio.verificar_saldo(ids_catalogo["tarjeta"], date(2026, 9, 1), 4_000.0)
    patrimonio.verificar_saldo(adeudo, date(2026, 9, 1), 20_000.0)
    patrimonio.fijar_reglas_deuda(ids_catalogo["tarjeta"], tasa_anual=0.65)
    patrimonio.fijar_reglas_deuda(adeudo, posponer_hasta=date(2026, 12, 31))
    patrimonio.fijar_exigible(adeudo, 4_000.0, declarado_el=date(2026, 9, 1))

    SuscripcionesService(SuscripcionesRepository(db_path), catalogos).crear(
        servicio="Renta",
        costo_por_cobro=3_000.0,
        categoria_id=ids_catalogo["vivienda"],
        proximo_cobro=date(2026, 9, 25),
        clase=ClaseCargo.GASTO_FIJO,
    )
    pagos.crear_ingreso_fijo(
        concepto="Nómina",
        monto=7_000.0,
        dia=30,
        categoria_id=ids_catalogo["sueldo"],
        cuenta_id=ids_catalogo["cuenta"],
        texto="NOMINA",
    )
    return {"adeudo": adeudo, "tarjeta": ids_catalogo["tarjeta"]}


def _renta(pagos) -> int:
    return int(pagos.calendario(SEPTIEMBRE, HOY).iloc[0]["id"])


def _del_mes(plan_mes, clave_empieza):
    return next(
        r for r in plan_mes.resoluciones if r.obligacion.clave.startswith(clave_empieza)
    )


def test_el_primer_mes_trae_lo_mismo_que_por_pagar(pagos, escenario):
    septiembre = pagos.plan(SEPTIEMBRE, HOY)[0]

    assert sum(r.obligacion.monto for r in septiembre.resoluciones) == pytest.approx(
        pagos.resumen(SEPTIEMBRE, HOY).por_pagar
    )


def test_llega_hasta_diciembre(pagos, escenario):
    plan = pagos.plan(SEPTIEMBRE, HOY)

    assert [m.mes.month for m in plan] == [9, 10, 11, 12]


def test_con_hasta_llega_al_diciembre_del_anio_que_sigue(pagos, escenario):
    plan = pagos.plan(SEPTIEMBRE, HOY, hasta=date(SEPTIEMBRE.year + 1, 12, 1))

    assert plan[0].mes == SEPTIEMBRE
    assert plan[-1].mes == date(SEPTIEMBRE.year + 1, 12, 1)
    assert len(plan) == 16


def test_el_horizonte_no_cambia_los_primeros_meses(pagos, escenario):
    """Planear más lejos no mueve lo que se decide en los meses de antes."""
    corto = pagos.plan(SEPTIEMBRE, HOY)
    largo = pagos.plan(SEPTIEMBRE, HOY, hasta=date(SEPTIEMBRE.year + 1, 12, 1))

    for antes, despues in zip(corto, largo[: len(corto)], strict=True):
        assert antes.balance == pytest.approx(despues.balance)
        assert antes.pospuesto == pytest.approx(despues.pospuesto)


def test_renta_y_tarjeta_primero_el_adeudo_se_pospone(pagos, escenario):
    """
    Hay 6,000 y además la nómina del 30: 13,000.

    Renta 3,000 y tarjeta 4,000 se pagan; el adeudo, que se puede dejar
    hasta diciembre, va con lo que sobra.
    """
    septiembre = pagos.plan(SEPTIEMBRE, HOY)[0]

    assert _del_mes(septiembre, "fijo:").pagado == 3_000.0
    assert _del_mes(septiembre, "tarjeta:").pagado == 4_000.0
    assert [r.obligacion.clave.split(":")[0] for r in septiembre.resoluciones] == [
        "fijo",
        "tarjeta",
        "exigible",
    ]


def test_con_poco_dinero_el_adeudo_es_lo_que_se_pospone(
    pagos, patrimonio, escenario, ids_catalogo
):
    patrimonio.verificar_saldo(ids_catalogo["cuenta"], date(2026, 9, 1), 0.0)
    pagos.eliminar_ingreso_fijo(int(pagos.ingresos_fijos().iloc[0]["id"]))
    # 7,600 del mes: renta 3,000 y tarjeta 4,000; al adeudo le quedan 600.
    pagos.crear_ingreso_fijo(concepto="Nómina", monto=7_600.0, dia=30)

    septiembre = pagos.plan(SEPTIEMBRE, HOY)[0]

    assert _del_mes(septiembre, "tarjeta:").pagado == 4_000.0
    assert _del_mes(septiembre, "exigible:").pospuesto > 0


def test_decidir_a_mano_se_guarda_y_manda(pagos, escenario):
    clave = f"tarjeta:{escenario['tarjeta']}"
    pagos.decidir(SEPTIEMBRE, clave, "posponer")

    septiembre = pagos.plan(SEPTIEMBRE, HOY)[0]
    tarjeta = _del_mes(septiembre, "tarjeta:")

    assert tarjeta.pospuesto == 4_000.0
    assert tarjeta.manual

    pagos.decidir(SEPTIEMBRE, clave, None)
    assert not _del_mes(pagos.plan(SEPTIEMBRE, HOY)[0], "tarjeta:").manual


def test_un_pago_parcial_necesita_monto(pagos, escenario):
    with pytest.raises(ValueError, match="cuánto"):
        pagos.decidir(SEPTIEMBRE, "tarjeta:1", "parcial")


def test_posponer_la_tarjeta_cuesta_intereses_en_octubre(pagos, escenario):
    pagos.decidir(SEPTIEMBRE, f"tarjeta:{escenario['tarjeta']}", "posponer")

    _, octubre, *_ = pagos.plan(SEPTIEMBRE, HOY)

    # 65 % al año sobre 4,000, un mes.
    assert octubre.intereses == pytest.approx(4_000.0 * 0.65 / 12, abs=0.01)


def test_las_parcialidades_futuras_no_pasan_de_la_deuda(
    pagos, patrimonio, db_path, ids_catalogo
):
    prestamo = CatalogosRepository(db_path).crear_cuenta("Préstamo corto", "Préstamo")
    patrimonio.verificar_saldo(prestamo, date(2026, 9, 1), 2_500.0)
    patrimonio.fijar_calendario_deuda(prestamo, dia_pago=10, pago_mensual=1_000.0)

    plan = pagos.plan(SEPTIEMBRE, HOY)
    parcialidades = [
        r.obligacion.monto
        for mes in plan[1:]
        for r in mes.resoluciones
        if r.obligacion.clave.startswith("parcialidad:") and not r.obligacion.atrasada
    ]

    # Septiembre ya pide 2,000 —la parcialidad del 10, vencida, y la del
    # 10 de octubre—: de la deuda quedan 500 para los meses siguientes.
    assert parcialidades == [500.0]


# ── El calendario y el cierre del año ────────────────────


def test_el_calendario_termina_en_lo_mismo_que_el_plan(pagos, escenario):
    plan = pagos.plan(SEPTIEMBRE, HOY)
    flujo = pagos.flujo_del_plan(plan, HOY)

    assert flujo["saldo"].iloc[-1] == pytest.approx(plan[-1].queda, abs=0.05)
    assert flujo["fecha"].is_monotonic_increasing


def test_cada_dia_dice_cuanto_entra_y_cuanto_sale(pagos, escenario):
    flujo = pagos.flujo_del_plan(pagos.plan(SEPTIEMBRE, HOY), HOY)
    rentas = flujo[flujo["concepto"] == "Renta"]

    assert rentas["fecha"].tolist() == [
        date(2026, 9, 25),
        date(2026, 10, 25),
        date(2026, 11, 25),
        date(2026, 12, 25),
    ]
    assert (rentas["sale"] == 3_000.0).all()
    nominas = flujo[flujo["concepto"] == "Nómina"]
    assert nominas["fecha"].tolist() == [
        date(2026, 9, 30),
        date(2026, 10, 30),
        date(2026, 11, 30),
        date(2026, 12, 30),
    ]
    assert (nominas["entra"] == 7_000.0).all()


def test_con_cuanto_se_termina_el_ano(pagos, escenario):
    plan = pagos.plan(SEPTIEMBRE, HOY)
    cierre = pagos.cierre_del_plan(plan)

    assert cierre["efectivo"] == plan[-1].queda
    assert cierre["neto"] == pytest.approx(cierre["efectivo"] - cierre["deudas"])


def test_sin_nada_que_planear_el_calendario_queda_vacio(pagos):
    flujo = pagos.flujo_del_plan(pagos.plan(SEPTIEMBRE, HOY), HOY)

    assert flujo.empty


# ── Un gasto fijo que se puede posponer hasta una fecha ──


@pytest.fixture
def parcialidad_fija(db_path, ids_catalogo):
    """El adeudo como gasto fijo: 4,000 cada día 30, posponible hasta diciembre."""
    cargos = SuscripcionesService(
        SuscripcionesRepository(db_path), CatalogosRepository(db_path)
    )
    return cargos, cargos.crear(
        servicio="Pago adeudo",
        costo_por_cobro=4_000.0,
        categoria_id=ids_catalogo["vivienda"],
        proximo_cobro=date(2026, 9, 30),
        clase=ClaseCargo.GASTO_FIJO,
        posponible=True,
        posponer_hasta=date(2026, 12, 31),
    )


def test_el_tope_de_un_gasto_fijo_se_guarda(parcialidad_fija):
    cargos, cargo = parcialidad_fija

    fila = cargos.listar().set_index("id").loc[cargo]

    assert fila["posponible"]
    assert fila["posponer_hasta"] == date(2026, 12, 31)


def test_si_deja_de_ser_posponible_pierde_su_tope(parcialidad_fija):
    cargos, cargo = parcialidad_fija

    cargos.actualizar(cargo, posponible=False)

    assert pd.isna(cargos.listar().set_index("id").loc[cargo, "posponer_hasta"])


def test_se_pospone_hasta_diciembre_y_ahi_se_paga_todo(pagos, parcialidad_fija):
    """
    Sin dinero: la de cada mes se pospone al siguiente, donde ya toca
    pagarla; como no alcanza, lo que falta se vuelve deuda nueva. En
    diciembre, su tope, se junta todo: las cuatro, 16,000.
    """
    plan = pagos.plan(SEPTIEMBRE, HOY)
    diciembre = plan[-1]

    assert [m.pospuesto for m in plan[:3]] == [4_000.0, 4_000.0, 4_000.0]
    assert [m.falta for m in plan[:3]] == [0.0, 4_000.0, 8_000.0]
    assert diciembre.obligaciones == 16_000.0
    assert diciembre.falta == 16_000.0
    assert any(
        r.obligacion.concepto == "Faltante de noviembre" for r in diciembre.resoluciones
    )


def test_lo_vencido_que_se_puede_posponer_sigue_pudiendo(pagos, parcialidad_fija):
    """Pasado el día 30, la de septiembre sigue pudiendo esperar a diciembre."""
    octubre = pagos.plan(date(2026, 10, 1), date(2026, 10, 5))[0]
    adeudo = [r for r in octubre.resoluciones if r.obligacion.concepto == "Pago adeudo"]

    assert adeudo
    assert all(not r.obligacion.atrasada for r in adeudo)
    assert all(r.falta == 0 and r.pospuesto > 0 for r in adeudo)


# ── Un adeudo que se va acumulando hasta diciembre ───────


@pytest.fixture
def adeudo_acumulado(db_path, patrimonio, ids_catalogo):
    """
    El caso real: 4,000 cada día 30, dos meses ya exigibles al 30/09 y
    se puede dejar todo para pagarlo en diciembre.
    """
    adeudo = CatalogosRepository(db_path).crear_cuenta("Adeudo", "Préstamo")
    patrimonio.verificar_saldo(adeudo, date(2026, 9, 1), 57_978.45)
    patrimonio.fijar_calendario_deuda(adeudo, dia_pago=30, pago_mensual=4_000.0)
    patrimonio.fijar_reglas_deuda(adeudo, posponer_hasta=date(2026, 12, 31))
    patrimonio.fijar_exigible(
        adeudo,
        8_000.0,
        fecha_limite=date(2026, 9, 30),
        declarado_el=date(2026, 9, 30),
        nota="Agosto y septiembre",
    )
    return adeudo


def _exigible(patrimonio, cuenta, hoy):
    return patrimonio.exigibles(hoy).set_index("cuenta_id").loc[cuenta]


def test_hoy_son_los_dos_meses_capturados(patrimonio, adeudo_acumulado):
    fila = _exigible(patrimonio, adeudo_acumulado, date(2026, 9, 30))

    assert fila["exigible"] == 8_000.0
    assert fila["fecha_limite"] == date(2026, 9, 30)


def test_en_octubre_se_suma_la_de_octubre(patrimonio, adeudo_acumulado):
    fila = _exigible(patrimonio, adeudo_acumulado, date(2026, 10, 5))

    assert fila["exigible"] == 12_000.0
    assert fila["fecha_limite"] == date(2026, 10, 30)
    # Lo de agosto y septiembre ya venció.
    assert fila["estado"] == "Vencido"


def test_los_abonos_lo_descuentan(patrimonio, adeudo_acumulado, db_path, ids_catalogo):
    MovimientosService(MovimientosRepository(db_path)).registrar(
        fecha=date(2026, 10, 15),
        tipo=TipoMovimiento.TRANSFERENCIA,
        monto=3_000.0,
        categoria_id=ids_catalogo["ahorro"],
        cuenta_id=ids_catalogo["cuenta"],
        cuenta_destino_id=adeudo_acumulado,
    )

    fila = _exigible(patrimonio, adeudo_acumulado, date(2026, 11, 5))

    assert fila["exigible"] == 16_000.0
    assert fila["abonado"] == 3_000.0
    assert fila["pendiente"] == 13_000.0


def _del_adeudo(mes_plan, cuenta):
    return [
        r
        for r in mes_plan.resoluciones
        if r.obligacion.clave.split(":")[1] == str(cuenta)
        and r.obligacion.clave.split(":")[0] in ("exigible", "parcialidad")
    ]


def test_pospuesto_todo_se_junta_en_diciembre(pagos, adeudo_acumulado):
    """Sin dinero: se pospone mes con mes y en diciembre son 20,000."""
    plan = pagos.plan(SEPTIEMBRE, date(2026, 9, 30))

    # Lo del adeudo y los faltantes que lo fueron cubriendo.
    assert plan[-1].obligaciones == 20_000.0
    assert plan[-1].falta == 20_000.0
    # Lo pospuesto en un mes llega al siguiente para pagarse: sin dinero,
    # falta; sólo lo nuevo de cada mes se pospone solo.
    assert [m.falta for m in plan[:3]] == [0.0, 8_000.0, 12_000.0]


def test_desde_octubre_no_se_pide_dos_veces_la_de_octubre(pagos, adeudo_acumulado):
    plan = pagos.plan(date(2026, 10, 1), date(2026, 10, 5))
    claves = [r.obligacion.clave for m in plan for r in m.resoluciones]

    assert f"parcialidad:{adeudo_acumulado}:2026-10" not in claves
    octubre = _del_adeudo(plan[0], adeudo_acumulado)
    assert sum(r.obligacion.monto for r in octubre) == 12_000.0
    assert octubre[0].obligacion.concepto == "Pago de Adeudo (Agosto y septiembre)"


# ── Retiros simulados del fondo de ahorro ────────────────


@pytest.fixture
def fondo(db_path, patrimonio):
    """Un fondo de ahorro restringido con 10,000."""
    catalogos = CatalogosRepository(db_path)
    cuenta = catalogos.crear_cuenta("Fondo", "Ahorro")
    catalogos.actualizar_cuenta(cuenta, "Fondo", "Ahorro", "", True, True)
    patrimonio.verificar_saldo(cuenta, date(2026, 9, 1), 10_000.0)
    return cuenta


@pytest.mark.parametrize(
    ("hoy", "mes", "se_puede"),
    [
        (date(2026, 9, 20), date(2026, 9, 1), True),
        (date(2026, 9, 21), date(2026, 9, 1), True),
        (date(2026, 9, 22), date(2026, 9, 1), False),
        (date(2026, 9, 30), date(2026, 10, 1), True),
        (date(2026, 9, 30), date(2026, 8, 1), False),
    ],
)
def test_el_retiro_se_pide_antes_del_22(pagos, hoy, mes, se_puede):
    assert pagos.puede_pedirse_retiro(mes, hoy) is se_puede


def test_el_retiro_entra_el_30_del_mes(pagos, fondo):
    octubre = date(2026, 10, 1)
    pagos.fijar_retiro(octubre, fondo, 3_000.0, date(2026, 9, 30))

    plan = pagos.plan(SEPTIEMBRE, date(2026, 9, 30))
    flujo = pagos.flujo_del_plan(plan, date(2026, 9, 30))
    retiro = flujo[flujo["concepto"].str.startswith("Retiro de Fondo")]

    assert plan[1].ingresos == 3_000.0
    assert retiro["fecha"].tolist() == [date(2026, 10, 30)]
    assert retiro["entra"].tolist() == [3_000.0]
    assert flujo["saldo"].iloc[-1] == pytest.approx(plan[-1].queda, abs=0.05)


def test_pasado_el_22_ya_no_se_puede_pedir(pagos, fondo):
    with pytest.raises(ValueError, match="22"):
        pagos.fijar_retiro(SEPTIEMBRE, fondo, 1_000.0, date(2026, 9, 25))


def test_entre_todos_los_meses_no_pasan_del_fondo(pagos, fondo):
    hoy = date(2026, 9, 30)
    pagos.fijar_retiro(date(2026, 10, 1), fondo, 6_000.0, hoy)

    with pytest.raises(ValueError, match="el fondo tendría 4,000.00"):
        pagos.fijar_retiro(date(2026, 11, 1), fondo, 5_000.0, hoy)
    pagos.fijar_retiro(date(2026, 11, 1), fondo, 4_000.0, hoy)


def test_solo_de_una_cuenta_restringida(pagos, fondo, ids_catalogo):
    with pytest.raises(ValueError, match="restringida"):
        pagos.fijar_retiro(date(2026, 10, 1), ids_catalogo["cuenta"], 100.0, HOY)


def test_cero_quita_el_retiro(pagos, fondo):
    octubre = date(2026, 10, 1)
    pagos.fijar_retiro(octubre, fondo, 3_000.0, HOY)
    pagos.fijar_retiro(octubre, fondo, 0.0, HOY)

    assert pagos.retiro_simulado(octubre, fondo) == 0.0


def test_lo_que_queda_en_el_fondo(pagos, fondo):
    hoy = date(2026, 9, 30)
    pagos.fijar_retiro(date(2026, 10, 1), fondo, 3_000.0, hoy)
    pagos.fijar_retiro(date(2026, 11, 1), fondo, 2_000.0, hoy)

    assert pagos.fondo_restante(hasta=date(2026, 10, 1), hoy=hoy) == 7_000.0
    assert pagos.fondo_restante(hasta=date(2026, 11, 1), hoy=hoy) == 5_000.0
    # En diciembre se liquida: el fondo queda en cero.
    assert pagos.fondo_restante(hoy=hoy) == 0.0


# ── El resumen de acciones del plan ──────────────────────


def test_el_resumen_junta_lo_que_se_decidio(pagos, escenario, fondo):
    hoy = date(2026, 9, 20)
    octubre = date(2026, 10, 1)
    pagos.decidir(SEPTIEMBRE, f"tarjeta:{escenario['tarjeta']}", "posponer")
    pagos.fijar_retiro(octubre, fondo, 1_500.0, hoy)

    acciones = pagos.acciones_del_plan(pagos.plan(SEPTIEMBRE, hoy), hoy)
    por_accion = acciones.set_index("accion")

    assert por_accion.loc["Posponer", "mes"] == SEPTIEMBRE
    assert por_accion.loc["Posponer", "detalle"] == "Se paga en octubre 2026"
    assert por_accion.loc["Retirar del fondo (simulado)", "monto"] == 1_500.0
    assert por_accion.loc["Retirar del fondo (simulado)", "detalle"] == "Entra el 30/10"


def test_el_faltante_aparece_como_deuda_nueva_en_el_resumen(pagos, parcialidad_fija):
    acciones = pagos.acciones_del_plan(pagos.plan(SEPTIEMBRE, HOY))
    deudas = acciones[acciones["accion"] == "Queda como deuda nueva"]

    assert deudas.iloc[0]["concepto"] == "Faltante de octubre"
    assert deudas.iloc[0]["monto"] == 4_000.0


def test_sin_decisiones_no_hay_acciones(pagos, escenario):
    assert pagos.acciones_del_plan(pagos.plan(SEPTIEMBRE, HOY)).empty


def test_el_resumen_dice_lo_que_se_decidio_aunque_no_alcance(
    pagos, patrimonio, escenario, ids_catalogo
):
    """Pagar una parte sin dinero sigue siendo «pagar una parte»."""
    patrimonio.verificar_saldo(ids_catalogo["cuenta"], date(2026, 9, 1), 0.0)
    pagos.eliminar_ingreso_fijo(int(pagos.ingresos_fijos().iloc[0]["id"]))
    pagos.decidir(SEPTIEMBRE, f"tarjeta:{escenario['tarjeta']}", "parcial", 1_500.0)

    acciones = pagos.acciones_del_plan(pagos.plan(SEPTIEMBRE, HOY))
    parte = acciones[acciones["accion"] == "Pagar una parte"].iloc[0]

    assert parte["monto"] == 1_500.0
    assert "no alcanzan" in parte["detalle"]


# ── La renta del 1 se paga con el mes anterior, también en el plan ──


@pytest.fixture
def renta_del_1(db_path, ids_catalogo):
    cargos = SuscripcionesService(
        SuscripcionesRepository(db_path), CatalogosRepository(db_path)
    )
    cargos.crear(
        servicio="Renta",
        costo_por_cobro=3_000.0,
        categoria_id=ids_catalogo["vivienda"],
        proximo_cobro=date(2026, 10, 1),
        clase=ClaseCargo.GASTO_FIJO,
    )


def test_cada_mes_del_plan_paga_la_renta_del_siguiente(
    pagos, renta_del_1, db_path, ids_catalogo
):
    # La de septiembre ya se pagó; aquí sólo importan las que vienen.
    MovimientosService(MovimientosRepository(db_path)).registrar(
        fecha=date(2026, 9, 1),
        tipo=TipoMovimiento.GASTO,
        monto=3_000.0,
        categoria_id=ids_catalogo["vivienda"],
        cuenta_id=ids_catalogo["cuenta"],
        descripcion="Renta",
    )
    plan = pagos.plan(SEPTIEMBRE, date(2026, 9, 30))
    rentas = {
        m.mes.month: [
            r.obligacion.vence
            for r in m.resoluciones
            if r.obligacion.concepto == "Renta"
        ]
        for m in plan
    }

    assert rentas == {
        9: [date(2026, 10, 1)],
        10: [date(2026, 11, 1)],
        11: [date(2026, 12, 1)],
        12: [date(2027, 1, 1)],
    }


# ── Ingresos y aportaciones simulados ────────────────────


def test_la_aportacion_hace_crecer_el_fondo(pagos, fondo):
    hoy = date(2026, 9, 30)
    pagos.crear_simulado("aportacion", "Aportación ITAM", 2_491.58, 30, cuenta_id=fondo)

    # La de hoy, 30 de septiembre, ya pasó: está registrada o no, de verdad.
    assert pagos.fondo_restante(hasta=SEPTIEMBRE, hoy=hoy) == 10_000.0
    assert pagos.fondo_restante(hasta=date(2026, 11, 1), hoy=hoy) == pytest.approx(
        10_000.0 + 2 * 2_491.58
    )


def test_con_las_aportaciones_se_puede_retirar_mas(pagos, fondo):
    hoy = date(2026, 9, 30)
    pagos.crear_simulado("aportacion", "Aportación ITAM", 2_491.58, 30, cuenta_id=fondo)
    pagos.fijar_retiro(date(2026, 10, 1), fondo, 10_000.0, hoy)

    # En noviembre ya está la aportación de octubre, y la de noviembre entra
    # el 30 junto con el retiro: cuentan las dos.
    pagos.fijar_retiro(date(2026, 11, 1), fondo, 2 * 2_491.58, hoy)
    with pytest.raises(ValueError, match="noviembre"):
        pagos.fijar_retiro(date(2026, 11, 1), fondo, 5_000.0, hoy)


def test_la_aportacion_del_mes_cuenta_para_su_retiro(pagos, fondo):
    """Con 10,000 en el fondo y 2,491.58 que entran el 30, se retiran 12,491.58."""
    hoy = date(2026, 10, 10)
    pagos.crear_simulado("aportacion", "Aportación ITAM", 2_491.58, 30, cuenta_id=fondo)

    pagos.fijar_retiro(date(2026, 10, 1), fondo, 12_491.58, hoy)
    with pytest.raises(ValueError, match="octubre"):
        pagos.fijar_retiro(date(2026, 10, 1), fondo, 12_500.0, hoy)

    assert pagos.fondo_restante(hasta=date(2026, 10, 1), hoy=hoy) == 0.0


def test_la_aportacion_no_es_dinero_para_pagar(pagos, fondo):
    hoy = date(2026, 9, 30)
    antes = pagos.plan(SEPTIEMBRE, hoy)[1].ingresos
    pagos.crear_simulado("aportacion", "Aportación ITAM", 2_491.58, 30, cuenta_id=fondo)

    assert pagos.plan(SEPTIEMBRE, hoy)[1].ingresos == antes


def test_el_aguinaldo_entra_en_diciembre(pagos):
    hoy = date(2026, 9, 30)
    pagos.crear_simulado("ingreso", "Aguinaldo", 7_300.0, 20, mes=date(2026, 12, 1))

    plan = pagos.plan(SEPTIEMBRE, hoy)
    flujo = pagos.flujo_del_plan(plan, hoy)
    aguinaldo = flujo[flujo["concepto"] == "Aguinaldo (simulado)"]

    assert [m.ingresos for m in plan] == [0.0, 0.0, 0.0, 7_300.0]
    assert aguinaldo["fecha"].tolist() == [date(2026, 12, 20)]
    assert flujo["saldo"].iloc[-1] == pytest.approx(plan[-1].queda, abs=0.05)


def test_lo_simulado_aparece_en_las_acciones(pagos, fondo):
    hoy = date(2026, 9, 30)
    pagos.crear_simulado("ingreso", "Aguinaldo", 7_300.0, 20, mes=date(2026, 12, 1))
    pagos.crear_simulado("aportacion", "Aportación ITAM", 2_491.58, 30, cuenta_id=fondo)

    acciones = pagos.acciones_del_plan(pagos.plan(SEPTIEMBRE, hoy), hoy)

    assert (acciones["accion"] == "Aportación simulada al fondo").sum() == 3
    assert acciones[acciones["accion"] == "Ingreso simulado"]["concepto"].tolist() == [
        "Aguinaldo"
    ]


@pytest.mark.parametrize(
    ("campos", "mensaje"),
    [
        ({"tipo": "otro"}, "ingreso o una aportación"),
        ({"concepto": " "}, "concepto"),
        ({"monto": 0.0}, "positivo"),
        ({"dia": 32}, "del 1 al 31"),
        ({"tipo": "aportacion", "cuenta_id": None}, "restringida"),
    ],
)
def test_un_simulado_se_valida(pagos, campos, mensaje):
    datos = {"tipo": "ingreso", "concepto": "Algo", "monto": 100.0, "dia": 15} | campos
    with pytest.raises(ValueError, match=mensaje):
        pagos.crear_simulado(**datos)


def test_quitar_un_simulado(pagos):
    simulado = pagos.crear_simulado("ingreso", "Aguinaldo", 7_300.0, 20)
    pagos.eliminar_simulado(simulado)

    assert pagos.simulados().empty


# ── La liquidación del fondo en diciembre ────────────────


def test_en_diciembre_el_fondo_entrega_lo_que_no_se_retiro(pagos, fondo):
    """10,000 de hoy, más tres aportaciones, menos 3,000 retirados en octubre."""
    hoy = date(2026, 9, 30)
    pagos.crear_simulado("aportacion", "Aportación ITAM", 2_491.58, 30, cuenta_id=fondo)
    pagos.fijar_retiro(date(2026, 10, 1), fondo, 3_000.0, hoy)

    liquidacion = pagos.liquidaciones_del_mes(date(2026, 12, 1), hoy)
    plan = pagos.plan(SEPTIEMBRE, hoy)
    flujo = pagos.flujo_del_plan(plan, hoy)
    evento = flujo[flujo["concepto"] == "Liquidación de Fondo (simulado)"]

    esperado = round(10_000.0 + 3 * 2_491.58 - 3_000.0, 2)
    assert liquidacion == [("Fondo", esperado)]
    assert plan[-1].ingresos == pytest.approx(esperado)
    assert evento["fecha"].tolist() == [date(2026, 12, 7)]
    assert flujo["saldo"].iloc[-1] == pytest.approx(plan[-1].queda, abs=0.05)
    assert pagos.fondo_restante(hoy=hoy) == 0.0


def test_la_liquidacion_solo_cae_en_diciembre(pagos, fondo):
    assert pagos.liquidaciones_del_mes(date(2026, 11, 1), date(2026, 9, 30)) == []


def test_despues_de_liquidar_ya_no_se_puede_retirar_lo_de_antes(pagos, fondo):
    """El plan puede llegar a enero: el fondo empieza de cero."""
    hoy = date(2026, 9, 30)
    with pytest.raises(ValueError, match="enero 2027"):
        pagos.fijar_retiro(date(2027, 1, 1), fondo, 1_000.0, hoy)


def test_la_liquidacion_aparece_en_las_acciones(pagos, fondo):
    hoy = date(2026, 9, 30)
    acciones = pagos.acciones_del_plan(pagos.plan(SEPTIEMBRE, hoy), hoy)

    liquidacion = acciones[acciones["accion"] == "Liquidación del fondo (simulado)"]
    assert liquidacion["monto"].tolist() == [10_000.0]


def test_desde_un_mes_que_ya_paso_la_renta_del_1_no_se_pierde(
    pagos, renta_del_1, db_path, ids_catalogo
):
    """El 1 de octubre, sin pagar aún, el plan desde septiembre la pide."""
    MovimientosService(MovimientosRepository(db_path)).registrar(
        fecha=date(2026, 9, 1),
        tipo=TipoMovimiento.GASTO,
        monto=3_000.0,
        categoria_id=ids_catalogo["vivienda"],
        cuenta_id=ids_catalogo["cuenta"],
        descripcion="Renta",
    )
    pagos.fijar_meses_pasados(PASADOS_PLAN)
    plan = pagos.plan(SEPTIEMBRE, date(2026, 10, 1))
    rentas = [
        r.obligacion.vence
        for m in plan
        for r in m.resoluciones
        if r.obligacion.concepto == "Renta"
    ]

    assert date(2026, 10, 1) in rentas
    assert rentas.count(date(2026, 10, 1)) == 1


# ── Meses que ya pasaron: con lo registrado o con lo planeado ──


def test_los_meses_pasados_se_cuentan_con_lo_registrado(pagos):
    assert pagos.meses_pasados() == PASADOS_REGISTROS


def test_con_lo_registrado_un_mes_pasado_no_se_simula(pagos, escenario):
    """Pedido desde septiembre el 10 de octubre, el plan arranca en octubre."""
    hoy = date(2026, 10, 10)
    plan = pagos.plan(SEPTIEMBRE, hoy)

    assert plan[0].mes == date(2026, 10, 1)
    assert plan[0].efectivo_inicial == pagos.resumen(date(2026, 10, 1), hoy).disponible
    assert [m.mes for m in plan] == [m.mes for m in pagos.plan(date(2026, 10, 1), hoy)]


def test_con_lo_planeado_un_mes_pasado_arranca_el_plan(pagos, escenario):
    hoy = date(2026, 10, 10)
    pagos.fijar_meses_pasados(PASADOS_PLAN)

    assert pagos.plan(SEPTIEMBRE, hoy)[0].mes == SEPTIEMBRE
    # El mes en curso y los que vienen no cambian con la opción.
    assert pagos.inicio_del_plan(date(2026, 11, 1), hoy) == date(2026, 11, 1)


def test_el_modo_de_los_meses_pasados_se_valida(pagos):
    with pytest.raises(ValueError, match="registros o con el plan"):
        pagos.fijar_meses_pasados("otro")


def test_con_lo_registrado_se_pregunta_por_lo_del_mes_anterior(pagos, escenario):
    """La renta del 25 de septiembre, sin pago registrado, llega a octubre."""
    hoy = date(2026, 10, 10)
    octubre = pagos.vista_del_plan(hoy).meses[0]
    renta = _del_mes(octubre, f"fijo:{_renta(pagos)}:2026-09-25")

    assert octubre.mes == date(2026, 10, 1)
    assert renta.obligacion.del_mes_anterior
    assert not _del_mes(
        octubre, f"fijo:{_renta(pagos)}:2026-10-25"
    ).obligacion.del_mes_anterior
    # Con lo que hay hoy más la nómina del 30, que todavía no llega.
    assert octubre.efectivo_inicial == pagos.resumen(date(2026, 10, 1), hoy).disponible
    assert octubre.ingresos == 7_000.0


def test_con_lo_planeado_no_se_pregunta_por_lo_anterior(pagos, escenario):
    pagos.fijar_meses_pasados(PASADOS_PLAN)
    meses = pagos.vista_del_plan(date(2026, 10, 10)).meses

    assert not any(r.obligacion.del_mes_anterior for m in meses for r in m.resoluciones)


@pytest.mark.parametrize(
    ("dia", "verificado", "entra"),
    [
        # Antes de las dos quincenas: entran las dos.
        (3, None, 3_000.0 + 7_000.0),
        # La del 5 ya pasó, pero el último saldo verificado es del 1 de
        # septiembre: lo disponible todavía no la trae, así que se suma.
        (10, None, 3_000.0 + 7_000.0),
        # Con el saldo verificado después del 5, ya está en lo disponible.
        (10, 6, 7_000.0),
        # Verificado el 6, la del 30 todavía no está en ese saldo.
        (31, 6, 7_000.0),
        (31, 31, 0.0),
    ],
)
def test_una_quincena_que_ya_paso_esta_en_lo_disponible_si_se_verifico(
    pagos, patrimonio, escenario, ids_catalogo, dia, verificado, entra
):
    """Sin registrarla, cuenta como recibida sólo si un saldo verificado la trae."""
    pagos.crear_ingreso_fijo(concepto="Nómina · 1ª", monto=3_000.0, dia=5)
    if verificado is not None:
        patrimonio.verificar_saldo(
            ids_catalogo["cuenta"], date(2026, 10, verificado), 6_000.0
        )
    octubre = pagos.plan(date(2026, 10, 1), date(2026, 10, dia))[0]

    assert octubre.ingresos == entra


def test_lo_marcado_pagado_no_usa_el_dinero_del_mes(pagos, escenario):
    hoy = date(2026, 10, 10)
    clave = f"fijo:{_renta(pagos)}:2026-09-25"
    antes = pagos.vista_del_plan(hoy).meses[0]
    pagos.decidir(date(2026, 10, 1), clave, "pagado")
    octubre = pagos.vista_del_plan(hoy).meses[0]

    renta = _del_mes(octubre, clave)
    assert renta.ya_pagado
    assert renta.pagado == renta.pospuesto == renta.falta == 0.0
    # Los 3,000 que ya no salen alcanzan para lo que antes se posponía.
    assert octubre.pospuesto < antes.pospuesto


def test_un_cargo_pagado_lo_esta_en_cualquier_mes(pagos, escenario):
    """Marcado en un mes, la renta de esa fecha no se vuelve a pedir."""
    clave = f"fijo:{_renta(pagos)}:2026-10-25"
    pagos.decidir(date(2026, 11, 1), clave, "pagado")
    octubre = pagos.plan(SEPTIEMBRE, HOY)[1]

    assert _del_mes(octubre, clave).ya_pagado


def test_lo_pagado_aparece_en_las_acciones(pagos, escenario):
    pagos.decidir(SEPTIEMBRE, f"fijo:{_renta(pagos)}:2026-09-25", "pagado")
    acciones = pagos.acciones_del_plan(pagos.plan(SEPTIEMBRE, HOY), HOY)
    pagado = acciones[acciones["accion"] == "Ya pagado"]

    assert pagado["monto"].tolist() == [3_000.0]


@pytest.mark.parametrize("prefijo", ["tarjeta", "exigible", "parcialidad"])
def test_una_deuda_no_se_marca_pagada(pagos, escenario, prefijo):
    """Lo pagado de una deuda lo dice su saldo, que se recalcula cada vez."""
    with pytest.raises(ValueError, match="verifica el saldo"):
        pagos.decidir(SEPTIEMBRE, f"{prefijo}:{escenario['tarjeta']}", "pagado")


def test_verificar_el_saldo_de_un_adeudo_descuenta_lo_exigible(
    pagos, patrimonio, adeudo_acumulado
):
    """
    Pagar el adeudo sin registrar el movimiento, y sólo verificar su saldo.

    La deuda bajó 8,000: eso se pagó, y lo exigible baja lo mismo. Antes
    sólo contaban los movimientos, así que seguía pidiendo los 16,000.
    """
    hoy = date(2026, 11, 16)
    antes = _exigible(patrimonio, adeudo_acumulado, hoy)
    patrimonio.verificar_saldo(adeudo_acumulado, hoy, 57_978.45 - 8_000.0)
    despues = _exigible(patrimonio, adeudo_acumulado, hoy)

    assert antes["pendiente"] == 16_000.0
    assert despues["abonado"] == 8_000.0
    assert despues["pendiente"] == 8_000.0
    adeudo = _del_mes(pagos.plan(date(2026, 11, 1), hoy)[0], "exigible:")
    assert adeudo.obligacion.monto == 8_000.0


def test_un_saldo_que_sube_no_cuenta_como_abono(patrimonio, adeudo_acumulado):
    hoy = date(2026, 11, 16)
    patrimonio.verificar_saldo(adeudo_acumulado, hoy, 60_000.0)

    assert _exigible(patrimonio, adeudo_acumulado, hoy)["pendiente"] == 16_000.0


def test_lo_abonado_despues_de_decidir_una_parte_cuenta_para_ella(
    pagos, patrimonio, escenario
):
    """
    Decidí pagar 1,000 de la tarjeta cuando debía 4,000; pagué y verifiqué.

    Ahora debe 2,500: ya se abonaron 1,500, que cubren la parte decidida.
    El plan no debe pedir los 1,000 otra vez.
    """
    hoy = date(2026, 9, 20)
    clave = f"tarjeta:{escenario['tarjeta']}"
    pagos.decidir(SEPTIEMBRE, clave, "parcial", 1_000.0, base=4_000.0)
    patrimonio.verificar_saldo(escenario["tarjeta"], hoy, 2_500.0)

    tarjeta = _del_mes(pagos.vista_del_plan(hoy).meses[0], "tarjeta:")

    assert tarjeta.obligacion.monto == 2_500.0
    assert tarjeta.pagado == 0.0
    assert tarjeta.pospuesto == 2_500.0
    assert "ya abonaste 1,500.00" in tarjeta.razon


def test_lo_abonado_descuenta_solo_lo_que_cubre(pagos, patrimonio, escenario):
    """Decidí pagar 1,000; sólo se abonaron 400: faltan 600 de esa parte."""
    hoy = date(2026, 9, 20)
    clave = f"tarjeta:{escenario['tarjeta']}"
    pagos.decidir(SEPTIEMBRE, clave, "parcial", 1_000.0, base=4_000.0)
    patrimonio.verificar_saldo(escenario["tarjeta"], hoy, 3_600.0)

    tarjeta = _del_mes(pagos.vista_del_plan(hoy).meses[0], "tarjeta:")

    assert tarjeta.pagado == 600.0
    assert tarjeta.pospuesto == 3_000.0


def test_una_parte_decidida_sin_base_no_cambia(pagos, patrimonio, escenario):
    """Lo decidido antes de guardar la base se queda como estaba."""
    hoy = date(2026, 9, 20)
    clave = f"tarjeta:{escenario['tarjeta']}"
    pagos.decidir(SEPTIEMBRE, clave, "parcial", 1_000.0)
    patrimonio.verificar_saldo(escenario["tarjeta"], hoy, 2_500.0)

    tarjeta = _del_mes(pagos.vista_del_plan(hoy).meses[0], "tarjeta:")

    assert tarjeta.pagado == 1_000.0


def test_una_parcialidad_pagada_no_borra_lo_exigible(pagos, adeudo_acumulado, db_path):
    """
    Marcada pagada la parcialidad de octubre —un dato viejo, de antes de que
    eso se prohibiera—, al llegar octubre no esconde los 12,000 exigibles.
    """
    PlanRepository(db_path).guardar_ajuste(
        date(2026, 10, 1), f"parcialidad:{adeudo_acumulado}:2026-10", "pagado", None
    )
    adeudo = _del_mes(pagos.plan(date(2026, 10, 1), date(2026, 10, 5))[0], "exigible:")

    assert not adeudo.ya_pagado
    assert adeudo.obligacion.monto == 12_000.0


def test_con_lo_planeado_el_plan_arranca_en_el_mes_anterior(pagos, escenario):
    pagos.fijar_meses_pasados(PASADOS_PLAN)
    vista = pagos.vista_del_plan(date(2026, 10, 10))

    assert not vista.con_lo_registrado
    assert vista.desde == SEPTIEMBRE
    assert vista.meses[0].mes == SEPTIEMBRE
    # Desde su día 1: con lo que había y con la nómina por recibir.
    assert vista.meses[0].efectivo_inicial == 6_000.0
    assert vista.meses[0].ingresos == 7_000.0
    # Octubre hereda lo que dejó la simulación, no lo que hay hoy.
    assert vista.meses[1].efectivo_inicial == vista.meses[0].queda


def test_visto_desde_antes_no_cuenta_lo_registrado_despues(
    pagos, escenario, db_path, ids_catalogo
):
    """Desde el 1 de septiembre, la renta y la nómina de ese mes aún no pasan."""
    movimientos = MovimientosService(MovimientosRepository(db_path))
    movimientos.registrar(
        fecha=date(2026, 9, 25),
        tipo=TipoMovimiento.GASTO,
        monto=3_000.0,
        categoria_id=ids_catalogo["vivienda"],
        cuenta_id=ids_catalogo["cuenta"],
        descripcion="Renta",
    )
    movimientos.registrar(
        fecha=date(2026, 9, 30),
        tipo=TipoMovimiento.INGRESO,
        monto=7_000.0,
        categoria_id=ids_catalogo["sueldo"],
        cuenta_id=ids_catalogo["cuenta"],
        descripcion="NOMINA",
    )

    septiembre = pagos.plan(SEPTIEMBRE, SEPTIEMBRE)[0]

    assert _del_mes(septiembre, "fijo:").obligacion.monto == 3_000.0
    assert septiembre.efectivo_inicial == 6_000.0
    assert septiembre.ingresos == 7_000.0


def test_lo_decidido_para_una_parcialidad_vale_cuando_llega_su_mes(
    pagos, adeudo_acumulado
):
    """En octubre, la parcialidad de octubre ya es parte de lo exigible."""
    octubre = date(2026, 10, 1)
    clave = f"parcialidad:{adeudo_acumulado}:2026-10"
    planeado = pagos.plan(SEPTIEMBRE, date(2026, 9, 30))[1]
    assert any(r.obligacion.clave == clave for r in planeado.resoluciones)

    pagos.decidir(octubre, clave, "posponer")
    adeudo = _del_mes(pagos.plan(octubre, date(2026, 10, 5))[0], "exigible:")

    assert adeudo.manual
    assert adeudo.pospuesto == adeudo.obligacion.monto


# ── Gastos planeados ─────────────────────────────────────


def test_un_gasto_planeado_entra_a_su_mes(pagos, escenario):
    antes = pagos.plan(SEPTIEMBRE, HOY)
    pagos.planear_gasto(date(2026, 11, 15), "Viaje", 1_500.0)
    despues = pagos.plan(SEPTIEMBRE, HOY)

    noviembre = next(m for m in despues if m.mes == date(2026, 11, 1))
    viaje = next(r for r in noviembre.resoluciones if r.obligacion.concepto == "Viaje")
    assert viaje.obligacion.origen == "Gasto planeado"
    assert viaje.pagado == 1_500.0
    # Los meses de antes no cambian; noviembre cierra con 1,500 menos.
    assert despues[0].balance == antes[0].balance
    assert noviembre.balance == pytest.approx(
        next(m for m in antes if m.mes == date(2026, 11, 1)).balance - 1_500.0
    )


def test_un_gasto_planeado_no_se_pospone_solo(pagos, escenario):
    """Sin dinero para él, falta: se ve lo que costaría hacerlo."""
    pagos.planear_gasto(SEPTIEMBRE, "Laptop", 50_000.0)
    septiembre = pagos.plan(SEPTIEMBRE, HOY)[0]
    laptop = next(
        r for r in septiembre.resoluciones if r.obligacion.concepto == "Laptop"
    )

    assert laptop.pospuesto == 0.0
    assert laptop.falta > 0


def test_un_gasto_planeado_se_puede_pagar_en_parte(pagos, escenario):
    gasto = pagos.planear_gasto(SEPTIEMBRE, "Regalo", 1_000.0)
    pagos.decidir(SEPTIEMBRE, f"planeado:{gasto}", "parcial", 400.0)
    septiembre = pagos.plan(SEPTIEMBRE, HOY)[0]
    regalo = next(
        r for r in septiembre.resoluciones if r.obligacion.concepto == "Regalo"
    )

    assert regalo.pagado == 400.0
    assert regalo.pospuesto == 600.0


def test_los_gastos_planeados_aparecen_en_las_acciones(pagos, escenario):
    pagos.planear_gasto(date(2026, 10, 1), "Viaje", 1_500.0)
    acciones = pagos.acciones_del_plan(pagos.plan(SEPTIEMBRE, HOY), HOY)
    planeados = acciones[acciones["accion"] == "Gasto planeado"]

    assert planeados[["mes", "concepto", "monto"]].values.tolist() == [
        [date(2026, 10, 1), "Viaje", 1_500.0]
    ]


def test_quitar_un_gasto_planeado(pagos):
    gasto = pagos.planear_gasto(SEPTIEMBRE, "Viaje", 1_500.0)
    pagos.planear_gasto(date(2026, 10, 1), "Regalo", 500.0)
    pagos.quitar_gasto_planeado(gasto)

    assert pagos.gastos_planeados(SEPTIEMBRE).empty
    assert pagos.gastos_planeados()["concepto"].tolist() == ["Regalo"]


@pytest.mark.parametrize(
    ("concepto", "monto", "mensaje"),
    [(" ", 100.0, "descripción"), ("Viaje", 0.0, "positivo")],
)
def test_un_gasto_planeado_se_valida(pagos, concepto, monto, mensaje):
    with pytest.raises(ValueError, match=mensaje):
        pagos.planear_gasto(SEPTIEMBRE, concepto, monto)


# ── Un cargo fijo que se cobra a una tarjeta ─────────────


@pytest.fixture
def cargo_a_tarjeta(db_path, patrimonio, ids_catalogo):
    """Una suscripción de 75 que se cobra a la tarjeta el día 6."""
    catalogos = CatalogosRepository(db_path)
    patrimonio.verificar_saldo(ids_catalogo["tarjeta"], date(2026, 11, 1), 500.0)
    return SuscripcionesService(SuscripcionesRepository(db_path), catalogos).crear(
        servicio="Música",
        costo_por_cobro=75.0,
        categoria_id=ids_catalogo["vivienda"],
        cuenta_id=ids_catalogo["tarjeta"],
        proximo_cobro=date(2026, 11, 6),
    )


def _cargo(pagos, cargo_id, hoy):
    calendario = pagos.calendario(date(2026, 11, 1), hoy)
    return calendario[calendario["id"] == cargo_id].iloc[0]


def test_un_cargo_a_tarjeta_sin_verificarla_se_sigue_pidiendo(pagos, cargo_a_tarjeta):
    hoy = date(2026, 11, 16)

    assert _cargo(pagos, cargo_a_tarjeta, hoy)["estado"] == "Vencido"
    claves = set(pagos.por_pagar(date(2026, 11, 1), hoy, detalle=True)["clave"])
    assert f"fijo:{cargo_a_tarjeta}:2026-11-06" in claves


def test_un_cargo_a_tarjeta_ya_viene_en_su_saldo_verificado(
    pagos, patrimonio, ids_catalogo, cargo_a_tarjeta
):
    """
    La tarjeta se verificó después del cobro: el saldo ya trae los 75.

    Se pagan con «Resto del saldo»; pedirlos también aparte los contaría
    dos veces.
    """
    hoy = date(2026, 11, 16)
    patrimonio.verificar_saldo(ids_catalogo["tarjeta"], hoy, 575.0)

    cargo = _cargo(pagos, cargo_a_tarjeta, hoy)
    assert cargo["estado"] == "Pagado"
    assert cargo["pagado_el"] == date(2026, 11, 6)
    por_pagar = pagos.por_pagar(date(2026, 11, 1), hoy, detalle=True)
    assert f"fijo:{cargo_a_tarjeta}:2026-11-06" not in set(por_pagar["clave"])
    assert por_pagar["monto"].sum() == pytest.approx(575.0)


def test_verificar_la_tarjeta_antes_del_cobro_no_lo_paga(
    pagos, patrimonio, ids_catalogo, cargo_a_tarjeta
):
    patrimonio.verificar_saldo(ids_catalogo["tarjeta"], date(2026, 11, 5), 500.0)

    assert _cargo(pagos, cargo_a_tarjeta, date(2026, 11, 16))["estado"] == "Vencido"


def test_un_cargo_de_debito_no_se_da_por_pagado_al_verificar(
    db_path, pagos, patrimonio, ids_catalogo
):
    """El saldo de una cuenta de débito no dice qué se pagó con él."""
    cargo_id = SuscripcionesService(
        SuscripcionesRepository(db_path), CatalogosRepository(db_path)
    ).crear(
        servicio="Renta",
        costo_por_cobro=3_000.0,
        categoria_id=ids_catalogo["vivienda"],
        cuenta_id=ids_catalogo["cuenta"],
        proximo_cobro=date(2026, 11, 6),
        clase=ClaseCargo.GASTO_FIJO,
    )
    hoy = date(2026, 11, 16)
    patrimonio.verificar_saldo(ids_catalogo["cuenta"], hoy, 1_000.0)

    assert _cargo(pagos, cargo_id, hoy)["estado"] == "Vencido"


# ── Lo simulado deja de contar cuando llega lo real ──────
#
# El aguinaldo que se adelanta, el retiro del fondo que ya se hizo: en
# cuanto se registra el movimiento real, el dinero ya está en las cuentas
# y seguir contando el simulado lo sumaría dos veces.


def _movimientos(db_path) -> MovimientosService:
    return MovimientosService(
        MovimientosRepository(db_path), CatalogosRepository(db_path)
    )


def test_el_aguinaldo_registrado_reemplaza_al_simulado(db_path, pagos, ids_catalogo):
    hoy = date(2026, 12, 18)
    pagos.crear_simulado("ingreso", "Aguinaldo", 7_300.0, 20, mes=date(2026, 12, 1))
    antes = pagos.simulados_del_mes(date(2026, 12, 1), "ingreso", hoy)

    _movimientos(db_path).registrar(
        fecha=date(2026, 12, 17),
        tipo=TipoMovimiento.INGRESO,
        monto=7_295.40,
        categoria_id=ids_catalogo["sueldo"],
        cuenta_id=ids_catalogo["cuenta"],
        descripcion="Depósito ITAM",
    )

    assert [s["monto"] for s in antes] == [7_300.0]
    assert pagos.simulados_del_mes(date(2026, 12, 1), "ingreso", hoy) == []


def test_la_aportacion_adelantada_no_se_simula_otra_vez(db_path, pagos, fondo):
    # En diciembre la aportación del 30 llega el 7, lejos de su día.
    hoy, diciembre = date(2026, 12, 23), date(2026, 12, 1)
    pagos.crear_simulado("aportacion", "Aportación", 2_491.58, 30, cuenta_id=fondo)
    sueldo = CatalogosRepository(db_path).mapa_nombre_id("categorias")["Sueldo"]

    _movimientos(db_path).registrar(
        fecha=date(2026, 12, 7),
        tipo=TipoMovimiento.INGRESO,
        monto=2_491.58,
        categoria_id=sueldo,
        cuenta_id=fondo,
        descripcion="Aportación al fondo de ahorro",
    )

    assert pagos.simulados_del_mes(diciembre, "aportacion", hoy) == []
    # El mes que sigue sí se simula.
    assert [
        s["monto"]
        for s in pagos.simulados_del_mes(date(2027, 1, 1), "aportacion", hoy)
    ] == [2_491.58]


def test_un_ingreso_distinto_no_cumple_el_simulado(db_path, pagos, ids_catalogo):
    hoy = date(2026, 12, 18)
    pagos.crear_simulado("ingreso", "Aguinaldo", 7_300.0, 20, mes=date(2026, 12, 1))

    _movimientos(db_path).registrar(
        fecha=date(2026, 12, 17),
        tipo=TipoMovimiento.INGRESO,
        monto=350.0,
        categoria_id=ids_catalogo["sueldo"],
        cuenta_id=ids_catalogo["cuenta"],
        descripcion="Me pagaron el café",
    )

    assert len(pagos.simulados_del_mes(date(2026, 12, 1), "ingreso", hoy)) == 1


def test_el_retiro_hecho_se_descuenta_del_simulado(db_path, pagos, fondo, ids_catalogo):
    hoy = date(2026, 10, 10)
    octubre = date(2026, 10, 1)
    pagos.fijar_retiro(octubre, fondo, 3_000.0, hoy)
    traspaso = CatalogosRepository(db_path).mapa_nombre_id("categorias")[
        "Traspaso entre cuentas"
    ]

    _movimientos(db_path).registrar(
        fecha=date(2026, 10, 5),
        tipo=TipoMovimiento.TRANSFERENCIA,
        monto=2_000.0,
        categoria_id=traspaso,
        cuenta_id=fondo,
        cuenta_destino_id=ids_catalogo["cuenta"],
    )

    # Ya llegaron 2,000 a la cuenta: del retiro simulado sólo faltan 1,000.
    assert pagos._retiros_del_mes(octubre, hoy) == [("Fondo", 1_000.0)]
    # Y el fondo no se descuenta dos veces: 10,000 − 2,000 reales − 1,000.
    assert pagos.fondo_restante(hasta=octubre, hoy=hoy) == pytest.approx(7_000.0)


def test_desmarcar_quita_la_marca_de_cualquier_mes(db_path, pagos):
    """
    Un cargo de una sola vez marcado como pagado vale en todos los meses.

    Desmarcarlo desde otro mes —la lista lo enseña tachado ahí también—
    tiene que quitar la marca de donde se puso; si no, seguiría pagado.
    """
    plan = PlanRepository(db_path)
    clave = "fijo:1:2026-09-15"
    pagos.decidir(date(2026, 9, 1), clave, "pagado")
    assert clave in plan.claves_pagadas()

    pagos.desmarcar_pagado(date(2026, 10, 1), clave)

    assert clave not in plan.claves_pagadas()
    assert pagos.decisiones(date(2026, 9, 1)) == {}
