from __future__ import annotations

from collections.abc import Iterator
from datetime import date, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from finanzas.api.main import app
from finanzas.api.rutas_movimientos import recientes
from finanzas.api.servicios import obtener_servicios
from finanzas.application.services.suscripciones_service import SuscripcionesService
from finanzas.config.settings import settings
from finanzas.data.repositories.catalogos_repository import CatalogosRepository
from finanzas.data.seed import preparar_base

# ═══════════════════════════════════════════════════════════
# La API de la app móvil, de la petición a SQLite
# ═══════════════════════════════════════════════════════════

TOKEN = "t" * 43
HOY = date.today()
MES = f"{HOY:%Y-%m}"


@pytest.fixture
def base(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    """Base limpia y token de prueba en la configuración global."""
    ruta = tmp_path / "api.db"
    preparar_base(str(ruta))
    monkeypatch.setattr(type(settings), "db_path", property(lambda _self: ruta))
    monkeypatch.setattr(
        type(settings), "log_file_path", property(lambda _self: tmp_path / "api.log")
    )
    monkeypatch.setattr(settings, "api_token", SecretStr(TOKEN))
    recientes._vistos.clear()
    return str(ruta)


@pytest.fixture
def api(base: str) -> Iterator[TestClient]:
    with TestClient(app, headers={"Authorization": f"Bearer {TOKEN}"}) as cliente:
        yield cliente


@pytest.fixture
def ids(base: str) -> dict[str, int]:
    catalogos = CatalogosRepository(base)
    return catalogos.mapa_nombre_id("cuentas") | catalogos.mapa_nombre_id("categorias")


def _gasto(ids: dict[str, int], **cambios: object) -> dict[str, object]:
    return {
        "fecha": HOY.isoformat(),
        "tipo": "Gasto",
        "monto": 250.5,
        "categoria_id": ids["Restaurantes"],
        "cuenta_id": ids["Cuenta principal"],
        "descripcion": "Comida",
    } | cambios


# ── Quién entra ──────────────────────────────────────────


@pytest.mark.parametrize("cabecera", [None, "Bearer otro", "Bearer ", "Basic abc"])
def test_sin_el_token_no_se_entra(api: TestClient, cabecera: str | None) -> None:
    api.headers.pop("Authorization")
    cabeceras = {"Authorization": cabecera} if cabecera else {}

    assert api.get("/api/inicio", headers=cabeceras).status_code == 401


def test_todas_las_rutas_de_datos_piden_token(api: TestClient) -> None:
    api.headers.pop("Authorization")
    for ruta in ("cuentas", "movimientos", "plan", "catalogos", "deseos", "fijos"):
        assert api.get(f"/api/{ruta}").status_code == 401
    assert api.delete("/api/movimientos/1").status_code == 401
    assert api.get("/salud").status_code == 200
    assert api.get("/openapi.json").status_code == 404


def test_sin_token_configurado_no_arranca(
    base: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "api_token", SecretStr("corto"))
    with pytest.raises(RuntimeError, match="API_TOKEN"), TestClient(app):
        pass


# ── Con la base recién creada ────────────────────────────


@pytest.mark.parametrize(
    "ruta",
    [
        "inicio",
        "periodos",
        "analisis",
        "analisis?periodo=historico",
        "presupuesto",
        "cuentas",
        "fijos",
        "movimientos",
        "catalogos",
        "plan",
        f"plan?anio={HOY.year + 1}",
        "metas",
        "deseos",
        "proyectos",
        "listas",
        "plan/opciones",
    ],
)
def test_una_base_vacia_no_rompe_nada(api: TestClient, ruta: str) -> None:
    assert api.get(f"/api/{ruta}").status_code == 200


# ── Movimientos ──────────────────────────────────────────


def test_registrar_corregir_y_borrar(api: TestClient, ids: dict[str, int]) -> None:
    creado = api.post("/api/movimientos", json=_gasto(ids))
    assert creado.status_code == 201
    movimiento = creado.json()["movimiento"]
    assert movimiento["pagado"] is True
    assert movimiento["fecha_pago"] == HOY.isoformat()

    ruta = f"/api/movimientos/{movimiento['id']}"
    cambiado = api.patch(ruta, json={"monto": 300}).json()["movimiento"]
    assert cambiado["monto"] == 300
    assert cambiado["descripcion"] == "Comida"

    assert api.delete(ruta).status_code == 204
    assert api.get(ruta).status_code == 404


def test_reintentar_no_duplica(api: TestClient, ids: dict[str, int]) -> None:
    clave = {"Idempotency-Key": "abc"}
    primero = api.post("/api/movimientos", json=_gasto(ids), headers=clave).json()
    segundo = api.post("/api/movimientos", json=_gasto(ids), headers=clave).json()

    assert primero["movimiento"]["id"] == segundo["movimiento"]["id"]
    assert len(api.get("/api/movimientos").json()["movimientos"]) == 1


def test_un_adeudo_se_paga_despues(api: TestClient, ids: dict[str, int]) -> None:
    nuevo = api.post("/api/movimientos", json=_gasto(ids, pagado=False)).json()
    movimiento_id = nuevo["movimiento"]["id"]
    assert nuevo["movimiento"]["pagado"] is False

    # Corregir otra cosa no lo paga.
    igual = api.patch(f"/api/movimientos/{movimiento_id}", json={"nota": "x"}).json()
    assert igual["movimiento"]["pagado"] is False

    pago = api.post(f"/api/movimientos/{movimiento_id}/pago", json={}).json()
    assert pago["movimiento"]["pagado"] is True


def test_las_reglas_del_servicio_llegan_como_texto(
    api: TestClient, ids: dict[str, int]
) -> None:
    sin_destino = _gasto(
        ids, tipo="Transferencia", categoria_id=ids["Traspaso entre cuentas"]
    )
    respuesta = api.post("/api/movimientos", json=sin_destino)
    assert respuesta.status_code == 422
    assert "destino" in respuesta.json()["detail"]

    negativo = api.post("/api/movimientos", json=_gasto(ids, monto=-5))
    assert negativo.status_code == 422

    desconocido = api.post("/api/movimientos", json=_gasto(ids, montoo=5))
    assert "montoo" in desconocido.json()["detail"]

    inexistente = api.post("/api/movimientos", json=_gasto(ids, categoria_id=9999))
    assert inexistente.status_code == 422


def test_la_subcategoria_tiene_que_ser_de_su_categoria(
    api: TestClient, ids: dict[str, int]
) -> None:
    ajena = next(
        s
        for s in api.get("/api/catalogos").json()["subcategorias"]
        if s["categoria_id"] == ids["Vivienda"]
    )
    malo = api.post("/api/movimientos", json=_gasto(ids, subcategoria_id=ajena["id"]))
    assert malo.status_code == 422

    bueno = _gasto(ids, categoria_id=ids["Vivienda"], subcategoria_id=ajena["id"])
    creado = api.post("/api/movimientos", json=bueno).json()["movimiento"]
    # Al cambiar de categoría, la subcategoría vieja se suelta sola.
    cambio = api.patch(
        f"/api/movimientos/{creado['id']}", json={"categoria_id": ids["Restaurantes"]}
    )
    assert cambio.json()["movimiento"]["subcategoria_id"] is None


def test_la_lista_se_pagina(api: TestClient, ids: dict[str, int]) -> None:
    for n in range(5):
        fecha = (HOY - timedelta(days=n)).isoformat()
        api.post("/api/movimientos", json=_gasto(ids, fecha=fecha, monto=n + 1))

    primera = api.get("/api/movimientos?limite=3").json()
    segunda = api.get("/api/movimientos?limite=3&desplazamiento=3").json()

    assert [m["monto"] for m in primera["movimientos"]] == [1, 2, 3]
    assert primera["hay_mas"] is True
    assert [m["monto"] for m in segunda["movimientos"]] == [4, 5]
    assert segunda["hay_mas"] is False


# ── Cuentas ──────────────────────────────────────────────


def test_verificar_un_saldo_mueve_el_balance(
    api: TestClient, ids: dict[str, int]
) -> None:
    api.post(
        f"/api/cuentas/{ids['Cuenta principal']}/saldo",
        json={"fecha": HOY.isoformat(), "saldo": 10_000},
    )
    cuentas = api.post(
        f"/api/cuentas/{ids['Tarjeta crédito']}/saldo",
        json={"fecha": HOY.isoformat(), "saldo": 2_500},
    ).json()

    assert cuentas["tienes"]["total"] == 10_000
    assert cuentas["debes"]["total"] == 2_500
    assert cuentas["resumen"]["patrimonio_neto"] == 7_500
    for lado in ("tienes", "debes"):
        suma = sum(g["subtotal"] for g in cuentas[lado]["grupos"])
        assert suma == pytest.approx(cuentas[lado]["total"])


def test_una_tarjeta_a_favor_va_de_tu_lado(
    api: TestClient, ids: dict[str, int]
) -> None:
    cuentas = api.post(
        f"/api/cuentas/{ids['Tarjeta crédito']}/saldo",
        json={"fecha": HOY.isoformat(), "saldo": -300},
    ).json()

    grupo = cuentas["tienes"]["grupos"][0]
    assert grupo["nombre"] == "Tarjetas con saldo a favor"
    assert grupo["cuentas"][0]["saldo"] == 300


def test_no_se_verifica_un_saldo_del_futuro(
    api: TestClient, ids: dict[str, int]
) -> None:
    manana = (HOY + timedelta(days=1)).isoformat()
    respuesta = api.post(
        f"/api/cuentas/{ids['Cuenta principal']}/saldo",
        json={"fecha": manana, "saldo": 1},
    )
    assert respuesta.status_code == 422


# ── El plan ──────────────────────────────────────────────


def _mes_en_curso(plan: dict) -> dict:
    return next(m for m in plan["meses"] if m["en_curso"])


def test_inicio_y_plan_dicen_lo_mismo(api: TestClient, ids: dict[str, int]) -> None:
    api.post(
        f"/api/cuentas/{ids['Cuenta principal']}/saldo",
        json={"fecha": HOY.isoformat(), "saldo": 5_000},
    )
    api.post("/api/movimientos", json=_gasto(ids, pagado=False, monto=1_200))

    del_plan = _mes_en_curso(api.get("/api/plan").json())
    de_inicio = api.get("/api/inicio").json()

    assert de_inicio["cifras"] == del_plan["cifras"]
    queda = next(c for c in de_inicio["cifras"] if c["clave"] == "queda")
    assert queda["monto"] == 3_800


def test_marcar_y_desmarcar_un_concepto(api: TestClient) -> None:
    plan = api.post(
        f"/api/plan/{MES}/gastos", json={"concepto": "Regalo", "monto": 800}
    ).json()
    renglon = _mes_en_curso(plan)["renglones"][0]
    assert (renglon["concepto"], renglon["accion"]) == ("Regalo", "registrar")

    ruta = f"/api/plan/{MES}/decision"
    marcado = api.put(ruta, json={"clave": renglon["clave"], "decision": "pagado"})
    hecho = _mes_en_curso(marcado.json())["renglones"][0]
    assert (hecho["seccion"], hecho["accion"]) == ("hecho", "desmarcar")

    vuelto = api.put(ruta, json={"clave": renglon["clave"], "decision": None})
    assert _mes_en_curso(vuelto.json())["renglones"][0]["seccion"] == "pendiente"


def test_pagar_una_parte_y_volver_a_lo_sugerido(api: TestClient) -> None:
    plan = api.post(
        f"/api/plan/{MES}/gastos", json={"concepto": "Viaje", "monto": 1_000}
    ).json()
    clave = _mes_en_curso(plan)["renglones"][0]["clave"]
    ruta = f"/api/plan/{MES}/decision"

    demasiado = {"clave": clave, "decision": "parcial", "monto": 5_000}
    assert api.put(ruta, json=demasiado).status_code == 422

    parte = {"clave": clave, "decision": "parcial", "monto": 400}
    renglon = _mes_en_curso(api.put(ruta, json=parte).json())["renglones"][0]
    assert renglon["decision"] == "parcial"
    assert renglon["parte"] == 400

    limpio = _mes_en_curso(api.delete(f"/api/plan/{MES}/decisiones").json())
    assert limpio["tiene_decisiones"] is False


def test_decidir_sobre_algo_que_ya_no_esta(api: TestClient) -> None:
    respuesta = api.put(
        f"/api/plan/{MES}/decision", json={"clave": "fijo:99", "decision": "pagado"}
    )
    assert respuesta.status_code == 422


def test_pagar_la_tarjeta_es_un_traspaso(api: TestClient, ids: dict[str, int]) -> None:
    for cuenta, saldo in (("Cuenta principal", 9_000), ("Tarjeta crédito", 2_000)):
        api.post(
            f"/api/cuentas/{ids[cuenta]}/saldo",
            json={"fecha": (HOY - timedelta(days=1)).isoformat(), "saldo": saldo},
        )
    deuda = next(
        r
        for r in _mes_en_curso(api.get("/api/plan").json())["renglones"]
        if r["accion"] == "traspaso"
    )
    assert deuda["traspaso"]["destino_id"] == ids["Tarjeta crédito"]

    # No se marca a mano: lo dice su saldo.
    a_mano = {"clave": deuda["clave"], "decision": "pagado"}
    assert api.put(f"/api/plan/{MES}/decision", json=a_mano).status_code == 422

    pago = deuda["traspaso"] | {
        "origen_id": ids["Cuenta principal"],
        "fecha": HOY.isoformat(),
    }
    assert api.post("/api/traspasos", json=pago).status_code == 201
    cuentas = api.get("/api/cuentas").json()
    assert cuentas["debes"]["total"] == 0
    assert cuentas["tienes"]["total"] == 7_000


def test_los_vales_se_ven_aparte_de_lo_disponible(
    api: TestClient, ids: dict[str, int]
) -> None:
    vales = obtener_servicios().catalogos.crear_cuenta("Despensa", "Vales")
    for cuenta, saldo in ((ids["Cuenta principal"], 9_000), (vales, 700)):
        api.post(
            f"/api/cuentas/{cuenta}/saldo",
            json={"fecha": HOY.isoformat(), "saldo": saldo},
        )

    cifras = {c["clave"]: c for c in api.get("/api/inicio").json()["cifras"]}
    disponible = cifras["disponible"]
    assert disponible["monto"] == 9_000
    assert "aparte $700.00 en vales" in disponible["detalle"]
    assert disponible["desglose"][-1]["renglones"][0]["concepto"] == "Despensa"


# ── Fijos ────────────────────────────────────────────────


def test_el_proximo_cobro_nunca_es_pasado(api: TestClient) -> None:
    fijos = obtener_servicios().suscripciones
    hace_meses = HOY - timedelta(days=100)
    en_un_mes = HOY + timedelta(days=30)
    fijos.crear("Música", 75, proximo_cobro=hace_meses)
    fijos.crear("Seguro", 900, proximo_cobro=en_un_mes)
    fijos.crear("Sin fecha", 10)

    cobros = {
        g["servicio"]: g["proximo_cobro"]
        for g in api.get("/api/fijos").json()["gastos"]
    }
    assert HOY.isoformat() <= cobros["Música"] <= en_un_mes.isoformat()
    assert cobros["Seguro"] == en_un_mes.isoformat()
    assert cobros["Sin fecha"] is None


# ── Objetivos ────────────────────────────────────────────


def test_metas_y_deseos(api: TestClient) -> None:
    meta = api.post(
        "/api/metas", json={"objetivo": "Fondo", "monto_meta": 1_000}
    ).json()[0]
    abonada = api.post(f"/api/metas/{meta['id']}/abonos", json={"monto": 250}).json()
    assert abonada[0]["pct_avance"] == 0.25

    lista = api.post("/api/deseos", json={"nombre": "Audífonos", "costo": 900}).json()
    deseo_id = lista["deseos"][0]["id"]
    comprado = api.post(f"/api/deseos/{deseo_id}/comprado", json={}).json()
    assert comprado["deseos"] == []
    assert comprado["comprados"][0]["nombre"] == "Audífonos"

    assert api.delete("/api/deseos/999").status_code == 404
    assert api.post("/api/metas/999/abonos", json={"monto": 1}).status_code == 404


def test_planear_el_super_con_vales(api: TestClient) -> None:
    """De la lista al plan, con su fecha y su cuenta, y de vuelta a tacharla."""
    catalogos = CatalogosRepository()
    vales = catalogos.crear_cuenta("Vales despensa", "Vales")
    (lista,) = api.post(
        "/api/listas",
        json={
            "nombre": "Quincena",
            "articulos": [{"nombre": "Leche", "cantidad": 2, "precio": 30}],
        },
    ).json()
    assert lista["total"] == 60

    opciones = api.get("/api/plan/opciones").json()
    assert opciones["cuenta_del_super"] == vales
    assert [c["nombre"] for c in opciones["listas"]] == ["Quincena"]

    compra = {
        "concepto": "Quincena",
        "monto": 60,
        "fecha": HOY.isoformat(),
        "cuenta_id": vales,
        "lista_id": lista["id"],
    }
    antes = api.get("/api/plan").json()["meses"][0]
    mes = api.post(f"/api/plan/{MES}/gastos", json=compra).json()["meses"][0]
    (renglon,) = [r for r in mes["renglones"] if r["concepto"] == "Quincena"]
    assert renglon["accion"] == "registrar"
    assert renglon["registro"]["cuenta_id"] == vales
    assert renglon["opciones"] == []
    assert "Súper · con Vales despensa" in renglon["detalle"]
    assert mes["resumen"] == antes["resumen"]

    posponer = {"clave": renglon["clave"], "decision": "posponer"}
    assert api.put(f"/api/plan/{MES}/decision", json=posponer).status_code == 422
    pagado = {"clave": renglon["clave"], "decision": "pagado"}
    mes = api.put(f"/api/plan/{MES}/decision", json=pagado).json()["meses"][0]
    assert mes["hechos"] == 1

    (gasto,) = mes["gastos_planeados"]
    ruta = f"/api/plan/{MES}/gastos/{gasto['id']}"
    cambio = {"concepto": "Quincena", "monto": 75, "fecha": f"{HOY.year + 1}-01-15"}
    assert api.put(ruta, json=cambio).status_code == 200
    enero = api.get(f"/api/plan?anio={HOY.year + 1}").json()["meses"][0]
    assert enero["gastos_planeados"][0]["monto"] == 75

    assert api.put("/api/listas/999", json={"nombre": "X"}).status_code == 422
    assert api.delete(f"/api/listas/{lista['id']}").json() == []


def test_registrar_una_compra_del_plan(api: TestClient) -> None:
    """Marcarla crea el gasto una sola vez, aunque se reintente."""
    opciones = api.get("/api/plan/opciones").json()
    compra = {
        "concepto": "Silla",
        "monto": 900,
        "fecha": HOY.isoformat(),
        "cuenta_id": opciones["cuenta_de_siempre"],
    }
    mes = api.post(f"/api/plan/{MES}/gastos", json=compra).json()["meses"][0]
    (renglon,) = [r for r in mes["renglones"] if r["concepto"] == "Silla"]
    assert renglon["accion"] == "registrar"
    pedido = renglon["registro"]
    assert pedido["categoria_id"] is None

    ruta = f"/api/plan/{MES}/registro"
    hecha = {
        "clave": pedido["clave"],
        "monto": 850,
        "fecha": HOY.isoformat(),
        "cuenta_id": pedido["cuenta_id"],
        "categoria_id": int(
            CatalogosRepository()
            .listar_categorias()
            .query("nombre == 'Compras'")
            .iloc[0]["id"]
        ),
    }
    clave = {"Idempotency-Key": "compra-de-la-silla"}
    for _ in range(2):
        respuesta = api.post(ruta, json=hecha, headers=clave)
        assert respuesta.status_code == 201, respuesta.text
    assert api.post(ruta, json=hecha).status_code == 422

    mes = respuesta.json()["meses"][0]
    (renglon,) = [r for r in mes["renglones"] if r["concepto"] == "Silla"]
    assert (renglon["seccion"], renglon["accion"]) == ("hecho", "ninguna")
    assert renglon["monto"] == 850
    assert "registrado el" in renglon["detalle"]
    assert mes["gastos_planeados"] == []
    (movimiento,) = api.get("/api/movimientos?texto=Silla").json()["movimientos"]
    assert movimiento["monto"] == 850
    assert movimiento["etiquetas"] == "planeado"

    quitar = {"clave": renglon["clave"], "decision": None}
    assert api.put(f"/api/plan/{MES}/decision", json=quitar).status_code == 422


def test_registrar_un_gasto_fijo_del_plan(api: TestClient) -> None:
    """La renta se marca como una compra: abre su registro y queda tachada."""
    cargo = SuscripcionesService().crear(
        servicio="Renta",
        costo_por_cobro=3_000.0,
        proximo_cobro=HOY,
        clase="Gasto fijo",
    )
    mes = _mes_en_curso(api.get("/api/plan").json())
    clave = f"fijo:{cargo}:{HOY.isoformat()}"
    (renglon,) = [r for r in mes["renglones"] if r["clave"] == clave]
    assert renglon["accion"] == "registrar"
    assert renglon["registro"]["clave"] == clave
    assert "pagar" in renglon["opciones"]

    hecho = {
        "clave": renglon["clave"],
        "monto": 3_000,
        "fecha": HOY.isoformat(),
        "cuenta_id": api.get("/api/plan/opciones").json()["cuenta_de_siempre"],
        "categoria_id": 1,
    }
    ruta = f"/api/plan/{MES}/registro"
    respuesta = api.post(ruta, json=hecho)
    assert respuesta.status_code == 201, respuesta.text
    renglones = _mes_en_curso(respuesta.json())["renglones"]
    assert clave not in [r["clave"] for r in renglones]
    (renglon,) = [
        r for r in renglones if r["id"] == f"registrado:{cargo}:{HOY.isoformat()}"
    ]
    assert (renglon["seccion"], renglon["accion"]) == ("hecho", "ninguna")

    assert api.post(ruta, json=hecho).status_code == 422
    assert api.post(ruta, json=hecho | {"clave": "tarjeta:1"}).status_code == 422


def test_las_cosas_de_un_proyecto(api: TestClient) -> None:
    api.post("/api/proyectos", json={"nombre": "Mudanza", "presupuesto": 15_000})
    cosa = {"nombre": "Lámpara", "costo": 600, "proyecto": "Mudanza"}
    assert api.post("/api/deseos", json=cosa).json()["deseos"] == []

    (proyecto,) = api.get("/api/proyectos").json()
    assert proyecto["por_comprar"] == 600
    assert proyecto["cosas"][0]["nombre"] == "Lámpara"
    (opcion,) = api.get("/api/plan/opciones").json()["deseos"]
    assert opcion["proyecto"] == "Mudanza"

    comprado = api.post(f"/api/deseos/{opcion['id']}/comprado", json={})
    assert comprado.status_code == 200
    assert api.get("/api/proyectos").json()[0]["por_comprar"] == 0
