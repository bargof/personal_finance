from __future__ import annotations

import calendar
import sqlite3
from dataclasses import dataclass, replace
from datetime import date, timedelta

import pandas as pd

from finanzas.analytics.aggregations import MESES_ES
from finanzas.application.services.patrimonio_service import PatrimonioService
from finanzas.data.repositories.ingresos_fijos_repository import (
    IngresosFijosRepository,
)
from finanzas.data.repositories.movimientos_repository import MovimientosRepository
from finanzas.data.repositories.plan_repository import PlanRepository
from finanzas.data.repositories.suscripciones_repository import SuscripcionesRepository
from finanzas.domain.calendario import cobro_en_mes, siguiente_dia
from finanzas.domain.enums import (
    EstadoIngreso,
    EstadoMovimiento,
    EstadoPago,
    TipoCuenta,
    TipoMovimiento,
)
from finanzas.domain.plan import (
    Ajuste,
    Decision,
    EntradaMes,
    MesDelPlan,
    Obligacion,
    faltante_de,
    proyectar,
)

# ═══════════════════════════════════════════════════════════
# Pagos del mes
#
# El balance dice cuánto se debe en total; esta vista dice qué
# hay que pagar ya y si alcanza. Junta tres fuentes que ya
# existen sin duplicar ninguna:
#
# - los cargos fijos del catálogo, con su fecha en el mes y si
#   ya se registró el movimiento que los paga;
# - lo exigible de cada deuda (la parcialidad, el pago de la
#   tarjeta), menos lo abonado desde que se declaró;
# - lo gastado que aún no sale de ninguna cuenta.
#
# Un cargo fijo registrado pero sin pagar ya es un gasto por
# pagar: se cuenta ahí y no otra vez como cargo fijo.
# ═══════════════════════════════════════════════════════════

#: Días alrededor de la fecha de un cargo en que se busca el movimiento
#: que lo paga. La renta del 1 pagada el 28 del mes anterior sigue
#: siendo la renta de este mes.
VENTANA_DIAS = 10

#: Los cargos fijos del mes siguiente que vencen hasta este día se pagan
#: con el dinero del mes anterior: la renta del 1 se paga al cerrar el mes,
#: y es ahí cuando hay que tenerlo. Es el valor por defecto; el usuario lo
#: cambia en la vista.
ANTICIPACION_DIAS = 1

#: Cuánto puede variar el monto de un cargo fijo de un mes a otro: el
#: recibo de luz no cuesta lo mismo cada vez, y una suscripción sube.
TOLERANCIA_MONTO = 0.20

#: El retiro del fondo de ahorro se pide antes de este día del mes y
#: llega el día `DIA_ABONO_RETIRO` de ese mismo mes.
DIA_LIMITE_RETIRO = 22
DIA_ABONO_RETIRO = 30

#: En diciembre el fondo de ahorro entrega lo que no se retiró en el año,
#: el día 7, junto con la aportación de ese mes.
MES_LIQUIDACION_FONDO = 12
DIA_LIQUIDACION_FONDO = 7

#: Los dos tipos de lo que sólo existe en la simulación.
SIMULADO_INGRESO = "ingreso"
SIMULADO_APORTACION = "aportacion"

#: Clave en `configuracion` de la anticipación que fijó el usuario.
CLAVE_ANTICIPACION = "pagos_anticipacion_dias"

#: Cómo cuenta el plan un mes que ya pasó: con lo registrado de verdad
#: —arranca en el mes en curso, desde lo que hay hoy— o con lo que se
#: había planeado para él, y lo que sigue hereda esa simulación.
PASADOS_REGISTROS = "registros"
PASADOS_PLAN = "plan"
CLAVE_PASADOS = "plan_meses_pasados"

#: Cómo se nombra cada fuente en la lista de pagos.
GASTO_SIN_PAGAR = "Gasto sin pagar"
GASTO_PLANEADO = "Gasto planeado"
LISTA_DEL_SUPER = "Súper"
DESEO = "Deseo"
COMPRA_CON_TARJETA = "Compra planeada con tarjeta"
DEUDA_EXIGIBLE = "Deuda exigible"
SALDO_TARJETA = "Saldo de tarjeta"

#: Días alrededor del día de un ingreso fijo en que se busca el
#: movimiento que lo trae: la nómina del 15 que cae el 14 es la del 15.
VENTANA_INGRESO_DIAS = 7

#: Qué papel juega cada ingreso registrado en el ingreso del mes.
COMO_FIJO = "Ingreso fijo"
COMO_OTRO = "Otro ingreso"
COMO_PENDIENTE = "Por recibir"
COMO_RESTRINGIDA = "No cuenta: cuenta restringida"
COMO_VALES = "No cuenta: son vales"


@dataclass(slots=True)
class ResumenPagos:
    """Las cifras de arriba de la vista: qué entra, qué hay y qué se debe."""

    #: Lo que ya entró y lo que falta, que juntos son el ingreso del mes.
    recibido: float = 0.0
    por_recibir: float = 0.0
    disponible: float = 0.0
    fijos_total: float = 0.0
    fijos_pagados: float = 0.0
    fijos_pendientes: float = 0.0
    exigible: float = 0.0
    #: Lo que deben las tarjetas aparte de lo exigible: lo comprado después
    #: del corte, o todo el saldo si la tarjeta no tiene ciclo.
    saldo_tarjetas: float = 0.0
    sin_pagar: float = 0.0

    @property
    def ingresos(self) -> float:
        """El ingreso del mes: lo recibido más lo que falta por recibir."""
        return round(self.recibido + self.por_recibir, 2)

    @property
    def por_pagar(self) -> float:
        """Todo lo que hay que pagar: cada peso contado una sola vez."""
        return round(
            self.fijos_pendientes
            + self.exigible
            + self.saldo_tarjetas
            + self.sin_pagar,
            2,
        )

    @property
    def queda(self) -> float:
        """Lo disponible hoy menos lo que hay que pagar."""
        return round(self.disponible - self.por_pagar, 2)


@dataclass(slots=True)
class VistaDelPlan:
    """El plan que enseña la vista, y el día desde el que se armó."""

    #: Los meses encadenados: cada uno empieza con lo que dejó el anterior.
    meses: list[MesDelPlan]
    #: El día desde el que se armó: hoy, o el día 1 del mes anterior si se
    #: ve con lo planeado. Lo que pasó después no cuenta.
    desde: date
    #: Si arranca de lo que hay hoy en las cuentas o de lo planeado.
    con_lo_registrado: bool = True


class PagosService:
    """Casos de uso de la vista de pagos del mes."""

    def __init__(
        self,
        movimientos: MovimientosRepository | None = None,
        suscripciones: SuscripcionesRepository | None = None,
        patrimonio: PatrimonioService | None = None,
        ingresos_fijos: IngresosFijosRepository | None = None,
        plan: PlanRepository | None = None,
    ) -> None:
        self._movimientos = movimientos or MovimientosRepository()
        self._suscripciones = suscripciones or SuscripcionesRepository()
        self._patrimonio = patrimonio or PatrimonioService()
        self._ingresos_fijos = ingresos_fijos or IngresosFijosRepository()
        self._plan = plan or PlanRepository()

    # ── Cargos fijos ─────────────────────────────────────

    def calendario(
        self, mes: date, hoy: date | None = None, en_plan: bool = False
    ) -> pd.DataFrame:
        """
        Devuelve los cargos fijos que tocan en el mes, con su estado.

        Cada cargo busca el movimiento que lo paga cerca de su fecha: un
        gasto confirmado de su categoría (o que lo nombre) por un monto
        parecido. Cada movimiento paga un solo cargo; el que se registró
        desde el plan paga el suyo y ningún otro.

        Sin movimiento, un cargo que se cobra a una tarjeta de crédito
        cuenta como pagado si el saldo de la tarjeta se verificó en su
        fecha o después: ya viene en ese saldo, que se pide como «Resto
        del saldo». Pedirlo también aparte lo contaría dos veces. Un
        cargo de una cuenta de débito no: su saldo no dice qué se pagó.

        Lo que vence en los primeros días del mes siguiente —hasta el día
        de anticipación, el 1 por defecto: la renta— se paga con el dinero
        de este mes, así que va aquí, marcado «adelantado». También en un
        mes que ya pasó: ahí sigue, pendiente mientras no se registre el
        pago y pagado cuando se registre.

        Parameters
        ----------
        mes : date
            Cualquier día del mes a mostrar.
        en_plan : bool
            Si es un mes que el plan proyecta. Entonces lo de sus primeros
            días no va, porque ya se pidió el mes anterior.

        Returns
        -------
        pandas.DataFrame
            Una fila por cargo que toca en el mes, ordenada por fecha. Los
            cargos sin próximo cobro van al final, con fecha vacía.
        """
        hoy = hoy or date.today()
        columnas = [
            "id",
            "servicio",
            "clase",
            "categoria",
            "cuenta",
            "monto",
            "fecha",
            "estado",
            "movimiento_id",
            "pagado_el",
            "en_sin_pagar",
            "adelantado",
            "posponible",
            "posponer_hasta",
        ]
        cargos = self._suscripciones.listar(solo_activas=True)
        if cargos.empty:
            return pd.DataFrame(columns=columnas)

        inicio, fin = _limites_del_mes(mes)
        dias = self.anticipacion_dias()
        siguiente = fin + timedelta(days=1)
        # Hasta qué día del mes siguiente se paga con el dinero de este.
        horizonte = _dia_del_mes(siguiente, dias) if dias > 0 else fin
        # Lo registrado después de hoy todavía no pasa: no paga nada. Así
        # el plan visto desde un día anterior no da por pagado lo que se
        # pagó después, con dinero que ese día aún estaba en la cuenta.
        gastos = self._movimientos.listar(
            desde=inicio - timedelta(days=VENTANA_DIAS),
            hasta=min(max(fin, horizonte) + timedelta(days=VENTANA_DIAS), hoy),
            tipos=[str(TipoMovimiento.GASTO)],
            estado=str(EstadoMovimiento.CONFIRMADO),
        )

        filas = []
        for cargo in cargos.itertuples():
            base = {
                "id": int(cargo.id),
                "servicio": cargo.servicio,
                "clase": cargo.clase,
                "categoria": cargo.categoria,
                "cuenta": cargo.cuenta,
                "monto": float(cargo.costo_por_cobro),
                "cuenta_id": _entero_o_nulo(cargo.cuenta_id),
                "categoria_id": cargo.categoria_id,
                "subcategoria_id": cargo.subcategoria_id,
                "posponible": bool(cargo.posponible),
                "posponer_hasta": (
                    cargo.posponer_hasta if pd.notna(cargo.posponer_hasta) else None
                ),
            }
            if pd.isna(cargo.proximo_cobro):
                filas.append(base | {"fecha": None, "adelantado": False})
                continue

            referencia = cargo.proximo_cobro.date()
            del_mes = cobro_en_mes(
                referencia, cargo.frecuencia, inicio.year, inicio.month
            )
            # En el plan, lo de los primeros días ya se pidió el mes anterior.
            if del_mes is not None and not (en_plan and del_mes.day <= dias):
                filas.append(base | {"fecha": del_mes, "adelantado": False})

            proximo = cobro_en_mes(
                referencia, cargo.frecuencia, siguiente.year, siguiente.month
            )
            if proximo is not None and proximo <= horizonte:
                filas.append(base | {"fecha": proximo, "adelantado": True})

        # Los de fecha más temprana escogen primero: si dos cargos podrían
        # quedarse con el mismo movimiento, se lo lleva el que vencía antes.
        filas.sort(key=lambda f: (f["fecha"] is None, f["fecha"] or fin, f["servicio"]))
        enlazados = {
            clave: movimiento_id
            for clave, (movimiento_id, _) in self._plan.cargos_registrados().items()
        }
        usados: set[int] = set(enlazados.values())
        tarjetas: dict[int, date] | None = None
        for fila in filas:
            pago = None
            enlazado = enlazados.get(f"fijo:{fila['id']}:{fila['fecha']}")
            if enlazado is not None:
                # Si no está entre los gastos de estos días, se pagó con
                # mucha anticipación: lo dice `claves_pagadas`.
                suyo = gastos[gastos["id"] == enlazado]
                pago = None if suyo.empty else suyo.iloc[0]
            elif fila["fecha"] is not None:
                pago = _buscar_pago(fila, gastos, usados)
            if pago is None and fila["fecha"] is not None and fila["fecha"] <= hoy:
                if tarjetas is None:
                    tarjetas = self._tarjetas_verificadas(hoy)
                verificada = tarjetas.get(fila["cuenta_id"])
                if verificada is not None and verificada >= fila["fecha"]:
                    fila |= {
                        "estado": str(EstadoPago.PAGADO),
                        "movimiento_id": None,
                        "pagado_el": fila["fecha"],
                        "en_sin_pagar": False,
                    }
                    continue
            if pago is None:
                fila |= {
                    "estado": str(EstadoPago.segun_fecha(fila["fecha"], hoy))
                    if fila["fecha"]
                    else "Sin fecha",
                    "movimiento_id": None,
                    "pagado_el": None,
                    "en_sin_pagar": False,
                }
                continue

            usados.add(int(pago["id"]))
            pagado = (
                pd.notna(pago["fecha_pago"])
                and pd.Timestamp(pago["fecha_pago"]).date() <= hoy
            )
            fila |= {
                "estado": str(
                    EstadoPago.PAGADO
                    if pagado
                    else EstadoPago.segun_fecha(fila["fecha"], hoy)
                ),
                "movimiento_id": int(pago["id"]),
                "pagado_el": pago["fecha_pago"].date() if pagado else None,
                # Registrado pero sin pagar: ya está entre los gastos por
                # pagar, y ahí se cuenta.
                "en_sin_pagar": not pagado,
            }

        return pd.DataFrame(filas, columns=columnas)

    def _tarjetas_verificadas(self, hoy: date) -> dict[int, date]:
        """La fecha del último saldo verificado de cada tarjeta, hasta `hoy`."""
        saldos = self._patrimonio.saldos(hoy)
        if saldos.empty:
            return {}
        return {
            int(cuenta.cuenta_id): cuenta.ancla_fecha.date()
            for cuenta in saldos.itertuples()
            if TipoCuenta(cuenta.tipo) == TipoCuenta.CREDITO
            and pd.notna(cuenta.ancla_fecha)
            and cuenta.ancla_fecha.date() <= hoy
        }

    # ── Lo que hay que pagar ─────────────────────────────

    def por_pagar(
        self, mes: date, hoy: date | None = None, detalle: bool = False
    ) -> pd.DataFrame:
        """
        Junta en una lista todo lo que hay que pagar, lo vencido primero.

        Parameters
        ----------
        detalle : bool
            Si es True, deja además las columnas con que el plan de pagos
            identifica cada concepto (`clave`, `cuenta_id`, `posponible`).

        Returns
        -------
        pandas.DataFrame
            `concepto`, `origen`, `cuenta`, `monto`, `fecha_limite`,
            `estado`: los cargos fijos del mes aún sin movimiento, lo
            exigible de cada deuda y los gastos registrados sin pagar.
        """
        hoy = hoy or date.today()
        filas = []

        filas.extend(_cargos_pendientes(self.calendario(mes, hoy)))

        exigibles = self._patrimonio.exigibles(hoy)
        if not exigibles.empty:
            for deuda in exigibles[exigibles["pendiente"] > 0].itertuples():
                filas.append(
                    {
                        "concepto": f"Pago de {deuda.cuenta}"
                        + (f" ({deuda.nota})" if deuda.nota else ""),
                        "origen": DEUDA_EXIGIBLE,
                        "cuenta": deuda.cuenta,
                        "monto": float(deuda.pendiente),
                        "fecha_limite": deuda.fecha_limite,
                        "estado": deuda.estado,
                        "clave": f"exigible:{deuda.cuenta_id}",
                        "cuenta_id": int(deuda.cuenta_id),
                        "posponible": None,
                        "tope": None,
                    }
                )
            for saldo in _saldos_de_tarjeta(exigibles):
                filas.append(
                    {
                        "concepto": f"Resto del saldo de {saldo['cuenta']}",
                        "origen": SALDO_TARJETA,
                        "cuenta": saldo["cuenta"],
                        "monto": saldo["monto"],
                        "fecha_limite": saldo["fecha_limite"],
                        "estado": str(EstadoPago.POR_PAGAR),
                        "clave": f"tarjeta:{saldo['cuenta_id']}",
                        "cuenta_id": saldo["cuenta_id"],
                        "posponible": None,
                        "tope": None,
                    }
                )

        sin_pagar = self._sin_pagar(hoy)
        if not sin_pagar.empty:
            for gasto in sin_pagar.itertuples():
                filas.append(
                    {
                        "concepto": gasto.descripcion or gasto.categoria,
                        "origen": GASTO_SIN_PAGAR,
                        "cuenta": gasto.cuenta,
                        "monto": float(gasto.monto),
                        "fecha_limite": None,
                        "estado": str(EstadoPago.POR_PAGAR),
                        "clave": f"sinpagar:{gasto.id}",
                        "cuenta_id": None,
                        "posponible": True,
                        "tope": None,
                    }
                )

        publicas = ["concepto", "origen", "cuenta", "monto", "fecha_limite", "estado"]
        internas = ["clave", "cuenta_id", "posponible", "tope"]
        df = pd.DataFrame(filas, columns=[*publicas, *internas])
        if not detalle:
            df = df[publicas]
        if df.empty:
            return df

        urgencia = {
            str(EstadoPago.VENCIDO): 0,
            str(EstadoPago.VENCE_HOY): 1,
            str(EstadoPago.POR_PAGAR): 2,
        }
        df["_orden"] = df["estado"].map(urgencia).fillna(3)
        df["_fecha"] = pd.to_datetime(df["fecha_limite"], errors="coerce")
        return (
            df.sort_values(["_orden", "_fecha"], na_position="last")
            .drop(columns=["_orden", "_fecha"])
            .reset_index(drop=True)
        )

    def _sin_pagar(self, hoy: date) -> pd.DataFrame:
        """Lo gastado hasta `hoy` que sigue sin pagarse."""
        sin_pagar = self._movimientos.por_pagar()
        if sin_pagar.empty:
            return sin_pagar
        return sin_pagar[pd.to_datetime(sin_pagar["fecha"]).dt.date <= hoy]

    # ── Ingresos ─────────────────────────────────────────
    #
    # El ingreso del mes arranca de los ingresos fijos —la nómina—, que
    # están aunque todavía no se registren; cuando llega el movimiento que
    # trae uno, manda su monto real. Lo demás que se registre se suma
    # encima, salvo lo que entra a una cuenta restringida o de vales, que
    # no se puede usar para pagar.

    def ingresos_fijos(self, solo_activos: bool = False) -> pd.DataFrame:
        """Devuelve el catálogo de ingresos fijos."""
        return self._ingresos_fijos.listar(solo_activos=solo_activos)

    def crear_ingreso_fijo(
        self,
        concepto: str,
        monto: float,
        dia: int,
        categoria_id: int | None = None,
        cuenta_id: int | None = None,
        texto: str = "",
    ) -> int:
        """
        Da de alta un ingreso fijo, como una quincena de la nómina.

        `texto` reconoce el movimiento que lo trae por su descripción o su
        concepto del banco —«NOMINA»—; sin él, se reconoce por categoría y
        cuenta.
        """
        return self._ingresos_fijos.crear(
            **_validar_ingreso_fijo(
                concepto, monto, dia, categoria_id, cuenta_id, texto, activo=True
            )
        )

    def actualizar_ingreso_fijo(self, ingreso_id: int, **campos: object) -> None:
        """Cambia los campos indicados de un ingreso fijo."""
        actual = self._ingresos_fijos.listar()
        fila = actual[actual["id"] == ingreso_id]
        if fila.empty:
            raise ValueError(f"No existe el ingreso fijo {ingreso_id}.")

        datos = {
            "concepto": fila.iloc[0]["concepto"],
            "monto": float(fila.iloc[0]["monto"]),
            "dia": int(fila.iloc[0]["dia"]),
            "categoria_id": _entero_o_nulo(fila.iloc[0]["categoria_id"]),
            "cuenta_id": _entero_o_nulo(fila.iloc[0]["cuenta_id"]),
            "texto": fila.iloc[0]["texto"],
            "activo": bool(fila.iloc[0]["activo"]),
        }
        for campo in campos:
            if campo not in datos:
                raise ValueError(f"El ingreso fijo no tiene el campo «{campo}».")
        datos.update(campos)

        self._ingresos_fijos.actualizar(ingreso_id, **_validar_ingreso_fijo(**datos))

    def eliminar_ingreso_fijo(self, ingreso_id: int) -> None:
        """Elimina un ingreso fijo."""
        self._ingresos_fijos.eliminar(ingreso_id)

    def ingresos_fijos_del_mes(
        self, mes: date, hoy: date | None = None
    ) -> pd.DataFrame:
        """
        Devuelve cada ingreso fijo del mes: cuánto se espera y si ya llegó.

        Returns
        -------
        pandas.DataFrame
            `concepto`, `fecha`, `esperado`, `recibido` (el monto real, si
            ya llegó), `monto` (el que cuenta: el real o, si no, el
            esperado), `estado` y `movimiento_id`.
        """
        return self._ingresos_del_mes(mes, hoy or date.today())[0]

    def ingresos(self, mes: date, hoy: date | None = None) -> pd.DataFrame:
        """
        Devuelve los ingresos registrados en el mes y qué papel juega cada uno.

        La columna `cuenta_como` lo dice: trae un ingreso fijo, es otro
        ingreso que se suma, falta por recibir, o no cuenta porque entró a
        una cuenta restringida o de vales.
        """
        return self._ingresos_del_mes(mes, hoy or date.today())[1]

    def historial_ingreso_fijo(
        self, ingreso_id: int, meses: int = 6, hoy: date | None = None
    ) -> pd.DataFrame:
        """
        Devuelve lo que trajo un ingreso fijo en los meses anteriores.

        Sirve para ver si el monto esperado sigue siendo el real: una fila
        por mes cerrado en que llegó, con lo que llegó.
        """
        hoy = hoy or date.today()
        filas = []
        for atras in range(1, meses + 1):
            indice = hoy.year * 12 + hoy.month - 1 - atras
            mes = date(indice // 12, indice % 12 + 1, 1)
            fijos = self._ingresos_del_mes(mes, hoy)[0]
            fila = fijos[
                (fijos["id"] == ingreso_id)
                & (fijos["estado"] == str(EstadoIngreso.RECIBIDO))
            ]
            if not fila.empty:
                filas.append(
                    {
                        "fecha": fila.iloc[0]["fecha"],
                        "recibido": float(fila.iloc[0]["recibido"]),
                    }
                )

        return pd.DataFrame(filas, columns=["fecha", "recibido"])

    def _ingresos_del_mes(
        self, mes: date, hoy: date
    ) -> tuple[pd.DataFrame, pd.DataFrame]:
        """Empareja los ingresos fijos del mes con lo registrado."""
        inicio, fin = _limites_del_mes(mes)
        columnas_registrados = [
            "id",
            "fecha",
            "descripcion",
            "categoria",
            "cuenta",
            "monto",
            "estado",
            "cuenta_como",
            "ingreso_fijo",
        ]
        columnas_fijos = [
            "id",
            "concepto",
            "fecha",
            "esperado",
            "recibido",
            "monto",
            "estado",
            "cuenta",
            "movimiento_id",
        ]

        registrados = self._movimientos.listar(
            desde=inicio, hasta=fin, tipos=[str(TipoMovimiento.INGRESO)]
        )
        if registrados.empty:
            registrados = pd.DataFrame(
                columns=[*columnas_registrados, "cuenta_id", "descripcion_banco"]
            )
        registrados = registrados.sort_values("fecha", ascending=False).reset_index(
            drop=True
        )
        restringidas = self._patrimonio.cuentas_restringidas()
        en_vales = registrados["cuenta_id"].isin(self._patrimonio.cuentas_de_vales())
        registrados["aparte"] = registrados["cuenta_id"].isin(restringidas) | en_vales
        # Lo confirmado con fecha después de hoy todavía no llega: visto
        # desde un día anterior, la nómina de ese mes estaba por recibir.
        registrados["llego"] = (
            registrados["estado"] == str(EstadoMovimiento.CONFIRMADO)
        ) & (pd.to_datetime(registrados["fecha"]).dt.date <= hoy)
        registrados["cuenta_como"] = COMO_OTRO
        registrados.loc[~registrados["llego"], "cuenta_como"] = COMO_PENDIENTE
        registrados.loc[registrados["aparte"], "cuenta_como"] = COMO_RESTRINGIDA
        registrados.loc[en_vales, "cuenta_como"] = COMO_VALES
        registrados["ingreso_fijo"] = ""

        filas = []
        for fijo in self._ingresos_fijos.listar(solo_activos=True).itertuples():
            ultimo = calendar.monthrange(inicio.year, inicio.month)[1]
            filas.append(
                {
                    "id": int(fijo.id),
                    "concepto": fijo.concepto,
                    "fecha": date(
                        inicio.year, inicio.month, min(int(fijo.dia), ultimo)
                    ),
                    "esperado": float(fijo.monto),
                    "cuenta": fijo.cuenta,
                    "_fijo": fijo,
                }
            )
        filas.sort(key=lambda f: (f["fecha"], f["concepto"]))

        # Primero contra lo confirmado; lo que quede sin llegar, contra lo
        # registrado como pendiente, para no contar dos veces la nómina que
        # alguien ya apuntó como proyección.
        # Cada vez, primero cerca de su día; lo que no aparezca ahí, en
        # cualquier día del mes: cuando depositan antes (en diciembre, la
        # segunda quincena llega a media quincena) ya entró y no se espera
        # otra vez. Cerca de su día va primero para que una quincena no se
        # lleve la de la otra.
        usados: set[int] = set()
        for llego, ventana in (
            (True, VENTANA_INGRESO_DIAS),
            (True, None),
            (False, VENTANA_INGRESO_DIAS),
            (False, None),
        ):
            for fila in filas:
                if "movimiento_id" in fila:
                    continue
                elegibles = registrados[
                    ~registrados["aparte"]
                    & ~registrados.index.isin(usados)
                    & (registrados["llego"] == llego)
                ]
                indice = _buscar_ingreso(
                    fila["_fijo"], fila["fecha"], elegibles, ventana
                )
                if indice is None:
                    continue
                usados.add(indice)
                movimiento = registrados.loc[indice]
                registrados.loc[indice, "cuenta_como"] = COMO_FIJO
                registrados.loc[indice, "ingreso_fijo"] = fila["concepto"]
                fila |= {
                    "movimiento_id": int(movimiento["id"]),
                    "recibido": float(movimiento["monto"]) if llego else None,
                    "monto": float(movimiento["monto"]),
                    "estado": str(
                        EstadoIngreso.RECIBIDO
                        if llego
                        else _estado_ingreso(fila["fecha"], hoy)
                    ),
                }

        for fila in filas:
            fila.pop("_fijo")
            if "movimiento_id" not in fila:
                fila |= {
                    "movimiento_id": None,
                    "recibido": None,
                    "monto": fila["esperado"],
                    "estado": str(_estado_ingreso(fila["fecha"], hoy)),
                }

        return (
            pd.DataFrame(filas, columns=columnas_fijos),
            registrados[columnas_registrados],
        )

    # ── Las cifras de arriba ─────────────────────────────

    def resumen(self, mes: date, hoy: date | None = None) -> ResumenPagos:
        """
        Devuelve lo que entra en el mes, lo que hay hoy y lo que se debe.

        El ingreso del mes son los ingresos fijos —con su monto real si ya
        llegaron, el esperado si no— más lo demás que se registre. Lo que
        entra a una cuenta restringida o de vales no cuenta.
        """
        hoy = hoy or date.today()
        resumen = ResumenPagos(disponible=self._patrimonio.activos_liquidos(hoy))

        fijos, registrados = self._ingresos_del_mes(mes, hoy)
        llego = fijos["estado"] == str(EstadoIngreso.RECIBIDO)
        resumen.recibido = round(
            float(fijos.loc[llego, "monto"].sum())
            + float(
                registrados.loc[registrados["cuenta_como"] == COMO_OTRO, "monto"].sum()
            ),
            2,
        )
        resumen.por_recibir = round(
            float(fijos.loc[~llego, "monto"].sum())
            + float(
                registrados.loc[
                    registrados["cuenta_como"] == COMO_PENDIENTE, "monto"
                ].sum()
            ),
            2,
        )

        calendario = self.calendario(mes, hoy)
        if not calendario.empty:
            pagado = calendario["estado"] == str(EstadoPago.PAGADO)
            en_sin_pagar = calendario["en_sin_pagar"].astype(bool)
            resumen.fijos_total = round(float(calendario["monto"].sum()), 2)
            resumen.fijos_pagados = round(
                float(calendario.loc[pagado, "monto"].sum()), 2
            )
            resumen.fijos_pendientes = round(
                float(calendario.loc[~pagado & ~en_sin_pagar, "monto"].sum()), 2
            )

        exigibles = self._patrimonio.exigibles(hoy)
        if not exigibles.empty:
            resumen.exigible = round(float(exigibles["pendiente"].sum()), 2)
            resumen.saldo_tarjetas = round(
                sum(saldo["monto"] for saldo in _saldos_de_tarjeta(exigibles)), 2
            )

        resumen.sin_pagar = round(float(self._sin_pagar(hoy)["monto"].sum()), 2)

        return resumen

    # ── Plan de pagos ────────────────────────────────────
    #
    # Cuando no alcanza para todo: qué pagar ahora y qué dejar para
    # después, y cómo quedan los meses que vienen con esa decisión. Las
    # obligaciones del primer mes son exactamente las de «Por pagar»; las
    # de los siguientes, los gastos fijos, las parcialidades y los gastos
    # planeados. El gasto del día a día —lo que se carga a las tarjetas— no
    # se supone: aparece cuando el mes llega y se verifica el saldo.

    def anticipacion_dias(self) -> int:
        """Hasta qué día del mes siguiente se paga con el dinero de este."""
        valor = self._plan.valor(CLAVE_ANTICIPACION)
        try:
            return int(valor) if valor is not None else ANTICIPACION_DIAS
        except ValueError:
            return ANTICIPACION_DIAS

    def fijar_anticipacion(self, dias: int) -> None:
        """
        Fija hasta qué día del mes siguiente se paga con el dinero de este.

        Con 1, la renta del día 1; con 0, cada cargo en su propio mes.
        """
        if not 0 <= int(dias) <= 31:
            raise ValueError("La anticipación va de 0 a 31 días.")
        self._plan.guardar_valor(
            CLAVE_ANTICIPACION,
            str(int(dias)),
            "Hasta qué día del mes siguiente se paga con el dinero de este.",
        )

    def meses_pasados(self) -> str:
        """Cómo cuenta el plan un mes que ya pasó: «registros» o «plan»."""
        valor = self._plan.valor(CLAVE_PASADOS)
        if valor in (PASADOS_REGISTROS, PASADOS_PLAN):
            return valor
        return PASADOS_REGISTROS

    def fijar_meses_pasados(self, modo: str) -> None:
        """
        Fija cómo cuenta el plan un mes que ya pasó.

        Con «registros», un mes pasado no se simula: el plan arranca en el
        mes en curso con lo que de verdad hay y se debe. Con «plan», arranca
        en el mes pasado con lo que se había decidido para él.
        """
        if modo not in (PASADOS_REGISTROS, PASADOS_PLAN):
            raise ValueError("Un mes pasado se cuenta con los registros o con el plan.")
        self._plan.guardar_valor(
            CLAVE_PASADOS,
            modo,
            "Cómo cuenta el plan un mes que ya pasó: registros o plan.",
        )

    def inicio_del_plan(self, mes: date, hoy: date | None = None) -> date:
        """
        El mes en que arranca el plan que se pide desde `mes`.

        Un mes que ya pasó, contado con los registros, no se simula: el
        plan arranca en el mes en curso.
        """
        hoy = hoy or date.today()
        inicio = date(mes.year, mes.month, 1)
        actual = date(hoy.year, hoy.month, 1)
        if inicio < actual and self.meses_pasados() == PASADOS_REGISTROS:
            return actual
        return inicio

    # ── Retiros simulados del fondo de ahorro ────────────
    #
    # Un ingreso que sólo existe en el plan: sacar dinero de una cuenta
    # restringida para ver cómo se va pagando todo mes a mes. Se pide
    # antes del día 22 y entra el 30, el mismo día que la aportación del
    # mes, que por eso ya cuenta para retirar; entre todos los meses no
    # pueden pasar de lo que hay en el fondo.

    def fondos(self, hoy: date | None = None) -> pd.DataFrame:
        """Las cuentas restringidas de las que se puede simular un retiro."""
        hoy = hoy or date.today()
        saldos = self._patrimonio.saldos(hoy)
        if saldos.empty:
            return pd.DataFrame(columns=["cuenta_id", "cuenta", "saldo"])
        fondos = saldos[saldos["restringida"]]
        return fondos.assign(saldo=fondos["saldo_visto"].clip(lower=0).round(2))[
            ["cuenta_id", "cuenta", "saldo"]
        ].reset_index(drop=True)

    def retiro_simulado(self, mes: date, cuenta_id: int) -> float:
        """Lo que se simula retirar de un fondo en un mes."""
        return self._plan.retiros().get((f"{mes:%Y-%m}", int(cuenta_id)), 0.0)

    def retirado_del_fondo(
        self, mes: date, cuenta_id: int, hoy: date | None = None
    ) -> float:
        """Lo que ya se retiró de verdad de un fondo en el mes, hasta hoy."""
        return self._retirado_de_verdad(mes, cuenta_id, hoy or date.today())

    def pagos_a_deudas(self, mes: date, hoy: date | None = None) -> pd.DataFrame:
        """
        Los traspasos confirmados del mes a una tarjeta o un préstamo.

        Lo que ya se le pagó a una deuda deja de estar en el plan —bajó lo
        que se debe—, así que esto es lo único que dice que se pagó. Sólo
        hasta `hoy`: lo de un mes que no ha llegado todavía no ocurre.

        Returns
        -------
        pandas.DataFrame
            `id`, `fecha`, `cuenta` (de dónde salió), `cuenta_destino`
            (a qué deuda) y `monto`, por fecha.
        """
        hoy = hoy or date.today()
        columnas = ["id", "fecha", "cuenta", "cuenta_destino", "monto"]
        inicio, fin = _limites_del_mes(mes)
        hasta = min(fin, hoy)
        if hasta < inicio:
            return pd.DataFrame(columns=columnas)
        traspasos = self._movimientos.listar(
            desde=inicio,
            hasta=hasta,
            tipos=[str(TipoMovimiento.TRANSFERENCIA)],
            estado=str(EstadoMovimiento.CONFIRMADO),
        )
        if traspasos.empty:
            return pd.DataFrame(columns=columnas)
        a_deuda = traspasos["cuenta_destino_tipo"].map(
            lambda tipo: (
                isinstance(tipo, str) and bool(tipo) and TipoCuenta(tipo).es_pasivo
            )
        )
        pagos = traspasos[a_deuda.astype(bool)].copy()
        pagos["fecha"] = pd.to_datetime(pagos["fecha"]).dt.date
        return pagos[columnas].sort_values("fecha").reset_index(drop=True)

    def _retirado_de_verdad(self, mes: date, cuenta_id: int, hoy: date) -> float:
        """
        Lo que de verdad salió de un fondo en el mes, hasta `hoy`.

        Cuando el retiro simulado se hace y se registra, el dinero ya está en
        la otra cuenta y el fondo ya bajó: seguir contando el simulado lo
        sumaría dos veces. Lo registrado se descuenta del simulado.
        """
        inicio, fin = _limites_del_mes(mes)
        hasta = min(fin, hoy)
        if hasta < inicio:
            return 0.0
        reales = self._movimientos.listar(
            desde=inicio, hasta=hasta, estado=str(EstadoMovimiento.CONFIRMADO)
        )
        if reales.empty:
            return 0.0
        salidas = reales[
            (reales["cuenta_id"] == int(cuenta_id))
            & (reales["tipo"] != str(TipoMovimiento.INGRESO))
        ]
        return round(float(salidas["monto"].sum()), 2)

    def _retiro_pendiente(
        self, mes: date, cuenta_id: int, simulado: float, hoy: date
    ) -> float:
        """El retiro simulado del mes menos lo que ya se retiró de verdad."""
        if not simulado:
            return 0.0
        if date(mes.year, mes.month, 1) != date(hoy.year, hoy.month, 1):
            return float(simulado)
        return round(
            max(float(simulado) - self._retirado_de_verdad(mes, cuenta_id, hoy), 0.0),
            2,
        )

    def puede_pedirse_retiro(self, mes: date, hoy: date | None = None) -> bool:
        """
        Si el retiro de ese mes todavía se puede pedir.

        Sólo antes del día 22 del propio mes; un mes que ya pasó, no.
        """
        hoy = hoy or date.today()
        inicio = date(mes.year, mes.month, 1)
        actual = date(hoy.year, hoy.month, 1)
        if inicio < actual:
            return False
        return inicio > actual or hoy.day < DIA_LIMITE_RETIRO

    def fijar_retiro(
        self, mes: date, cuenta_id: int, monto: float, hoy: date | None = None
    ) -> None:
        """
        Simula retirar `monto` de un fondo en un mes; cero lo quita.

        Raises
        ------
        ValueError
            Si la cuenta no es un fondo, el monto es negativo, ya no se
            puede pedir ese mes o, con los demás meses, pasa del saldo.
        """
        hoy = hoy or date.today()
        monto = round(float(monto), 2)
        fondos = self.fondos(hoy).set_index("cuenta_id")
        if int(cuenta_id) not in fondos.index:
            raise ValueError(
                "Sólo se simulan retiros de una cuenta restringida, como el "
                "fondo de ahorro."
            )
        if monto < 0:
            raise ValueError("El retiro va en positivo.")
        if monto > 0 and not self.puede_pedirse_retiro(mes, hoy):
            raise ValueError(
                f"El retiro de ese mes ya no se puede pedir: es antes del día "
                f"{DIA_LIMITE_RETIRO}."
            )

        inicio = date(mes.year, mes.month, 1)
        retiros = {
            m: valor
            for (m, cuenta), valor in self._plan.retiros().items()
            if cuenta == int(cuenta_id)
        }
        retiros[f"{inicio:%Y-%m}"] = monto
        ultimo = max(
            [inicio]
            + [date(int(m[:4]), int(m[5:]), 1) for m, valor in retiros.items() if valor]
        )
        for fila in self._proyeccion_fondo(int(cuenta_id), ultimo, hoy, retiros):
            if fila["retira"] > fila["al_pedir"] + 0.005:
                raise ValueError(
                    f"En {_nombre_de_mes(fila['mes'])} el fondo tendría "
                    f"{fila['al_pedir']:,.2f} y se retirarían {fila['retira']:,.2f}."
                )

        self._plan.guardar_retiro(inicio, int(cuenta_id), monto)

    def fondo_restante(
        self, hasta: date | None = None, hoy: date | None = None
    ) -> float:
        """
        Lo que habría en los fondos al cerrar `hasta`, según la simulación.

        El saldo de hoy, más las aportaciones simuladas, menos los retiros
        simulados y, en diciembre, menos la liquidación del año, de este
        mes a `hasta` (diciembre, si no se dice).
        """
        hoy = hoy or date.today()
        hasta = hasta or date(hoy.year, 12, 1)
        total = 0.0
        for fondo in self.fondos(hoy).itertuples():
            proyeccion = self._proyeccion_fondo(int(fondo.cuenta_id), hasta, hoy)
            total += proyeccion[-1]["final"] if proyeccion else float(fondo.saldo)
        return round(total, 2)

    def liquidaciones_del_mes(
        self, mes: date, hoy: date | None = None
    ) -> list[tuple[str, float]]:
        """
        Lo que un fondo paga en su liquidación, si cae en ese mes.

        En diciembre el fondo de ahorro entrega lo que no se retiró en el
        año: su saldo con las aportaciones y retiros simulados. Entra como
        ingreso el día de liquidación y el fondo queda en cero.
        """
        hoy = hoy or date.today()
        inicio = date(mes.year, mes.month, 1)
        nombres = self._patrimonio.nombres_de_cuentas()
        resultado = []
        for fondo in self.fondos(hoy).itertuples():
            proyeccion = self._proyeccion_fondo(int(fondo.cuenta_id), inicio, hoy)
            if proyeccion and proyeccion[-1]["mes"] == inicio:
                liquida = proyeccion[-1]["liquida"]
                if liquida > 0:
                    resultado.append(
                        (nombres.get(int(fondo.cuenta_id), "fondo"), round(liquida, 2))
                    )
        return resultado

    def _proyeccion_fondo(
        self,
        cuenta_id: int,
        hasta: date,
        hoy: date,
        retiros: dict[str, float] | None = None,
    ) -> list[dict[str, object]]:
        """
        El fondo mes a mes, del mes en curso a `hasta`, según la simulación.

        Cada mes: cuánto se puede retirar —lo que había más la aportación
        del mes, que entra el 30 junto con el retiro—, lo que se retira, lo
        que se aporta, lo que se liquida en diciembre y con cuánto cierra.
        Es la única cuenta del fondo: el tope de los retiros, lo que queda y
        la liquidación salen de aquí.
        """
        if retiros is None:
            retiros = {
                m: valor
                for (m, cuenta), valor in self._plan.retiros().items()
                if cuenta == cuenta_id
            }
        fondos = self.fondos(hoy).set_index("cuenta_id")
        hay = (
            float(fondos.loc[cuenta_id, "saldo"]) if cuenta_id in fondos.index else 0.0
        )
        fin = date(hasta.year, hasta.month, 1)
        cada = date(hoy.year, hoy.month, 1)
        filas: list[dict[str, object]] = []
        while cada <= fin:
            retira = self._retiro_pendiente(
                cada, cuenta_id, float(retiros.get(f"{cada:%Y-%m}", 0.0)), hoy
            )
            aporta = self._aportado(cada, cuenta_id, hoy)
            al_pedir = hay + aporta
            hay = hay - retira + aporta
            liquida = 0.0
            if (
                cada.month == MES_LIQUIDACION_FONDO
                and _dia_del_mes(cada, DIA_LIQUIDACION_FONDO) > hoy
            ):
                liquida, hay = max(hay, 0.0), 0.0
            filas.append(
                {
                    "mes": cada,
                    "al_pedir": round(al_pedir, 2),
                    "retira": retira,
                    "aporta": aporta,
                    "liquida": round(liquida, 2),
                    "final": round(hay, 2),
                }
            )
            cada = _desplazar_mes(cada, 1)
        return filas

    # ── Ingresos y aportaciones simulados ────────────────
    #
    # Lo que el plan supone que pasará y aún no pasa: el aguinaldo, la
    # aportación de cada mes al fondo de ahorro. Viven en su propia tabla
    # y nunca se registran como movimientos. En el mes en curso sólo
    # cuentan los que caen después de hoy: lo de antes ya pasó —o no— y
    # está registrado, o no, de verdad.

    def simulados(self) -> pd.DataFrame:
        """Los ingresos y aportaciones simulados, con el nombre del fondo."""
        nombres = self._patrimonio.nombres_de_cuentas()
        filas = [
            fila
            | {
                "mes": (
                    date(int(fila["mes"][:4]), int(fila["mes"][5:]), 1)
                    if fila["mes"]
                    else None
                ),
                "cuenta": nombres.get(fila["cuenta_id"], "")
                if fila["cuenta_id"]
                else "",
            }
            for fila in self._plan.simulados()
        ]
        return pd.DataFrame(
            filas,
            columns=[
                "id",
                "tipo",
                "concepto",
                "monto",
                "dia",
                "mes",
                "cuenta_id",
                "cuenta",
            ],
        )

    def crear_simulado(
        self,
        tipo: str,
        concepto: str,
        monto: float,
        dia: int,
        mes: date | None = None,
        cuenta_id: int | None = None,
    ) -> int:
        """
        Da de alta un ingreso o una aportación simulados.

        Sin `mes`, se repite cada mes. Una aportación va a un fondo —una
        cuenta restringida—; un ingreso, a lo que hay para pagar.

        Raises
        ------
        ValueError
            Si el tipo no existe, falta el concepto, el monto no es
            positivo, el día no va del 1 al 31 o la aportación no es a una
            cuenta restringida.
        """
        if tipo not in (SIMULADO_INGRESO, SIMULADO_APORTACION):
            raise ValueError("Un simulado es un ingreso o una aportación.")
        concepto = (concepto or "").strip()
        if not concepto:
            raise ValueError("Ponle un concepto.")
        if float(monto) <= 0:
            raise ValueError("El monto va en positivo.")
        if not 1 <= int(dia) <= 31:
            raise ValueError("El día va del 1 al 31.")
        if tipo == SIMULADO_APORTACION:
            if cuenta_id is None or int(cuenta_id) not in (
                self._patrimonio.cuentas_restringidas()
            ):
                raise ValueError(
                    "Una aportación va a una cuenta restringida, como el fondo "
                    "de ahorro."
                )
        else:
            cuenta_id = None

        return self._plan.crear_simulado(
            tipo,
            concepto,
            round(float(monto), 2),
            int(dia),
            date(mes.year, mes.month, 1) if mes else None,
            int(cuenta_id) if cuenta_id is not None else None,
        )

    def eliminar_simulado(self, simulado_id: int) -> None:
        """Quita un ingreso o una aportación simulados."""
        self._plan.eliminar_simulado(simulado_id)

    def simulados_del_mes(
        self, mes: date, tipo: str, hoy: date | None = None
    ) -> list[dict[str, object]]:
        """
        Los simulados de un tipo que caen en un mes, con su fecha.

        En el mes en curso, sólo los que caen después de hoy.
        """
        hoy = hoy or date.today()
        inicio = date(mes.year, mes.month, 1)
        resultado = []
        for fila in self.simulados().itertuples():
            if fila.tipo != tipo or (fila.mes is not None and fila.mes != inicio):
                continue
            dia = int(fila.dia)
            if tipo == SIMULADO_APORTACION and inicio.month == MES_LIQUIDACION_FONDO:
                # La aportación de diciembre llega con la liquidación.
                dia = min(dia, DIA_LIQUIDACION_FONDO)
            fecha = _dia_del_mes(inicio, dia)
            if fecha <= hoy:
                continue
            resultado.append(
                {
                    "concepto": fila.concepto,
                    "monto": float(fila.monto),
                    "fecha": fecha,
                    "cuenta_id": fila.cuenta_id,
                    "cuenta": fila.cuenta,
                }
            )
        if not resultado:
            return resultado
        return self._sin_lo_ya_registrado(inicio, tipo, resultado, hoy)

    def _sin_lo_ya_registrado(
        self,
        mes: date,
        tipo: str,
        simulados: list[dict[str, object]],
        hoy: date,
    ) -> list[dict[str, object]]:
        """
        Quita lo simulado que ya llegó de verdad y está registrado.

        El aguinaldo que se adelanta, la aportación que cae el 28 y no el
        30: en cuanto el movimiento real se registra, el dinero ya está en
        las cuentas —o en el fondo—, y seguir contando el simulado lo
        sumaría dos veces. Un real lo «cumple» si cae a una semana o menos
        de su fecha y por un monto parecido, o si su descripción lo nombra.
        Cada movimiento cumple un solo simulado.
        """
        inicio, fin = _limites_del_mes(mes)
        hasta = min(fin, hoy)
        if hasta < inicio:
            return simulados
        reales = self._movimientos.listar(
            desde=inicio, hasta=hasta, estado=str(EstadoMovimiento.CONFIRMADO)
        )
        if reales.empty:
            return simulados

        restringidas = self._patrimonio.cuentas_restringidas()
        if tipo == SIMULADO_INGRESO:
            # Sólo lo que no trae ya un ingreso fijo: la nómina no cumple
            # el aguinaldo.
            otros = self._ingresos_del_mes(mes, hoy)[1]
            ids = set(otros.loc[otros["cuenta_como"] == COMO_OTRO, "id"])
            reales = reales[reales["id"].isin(ids)]
        else:
            reales = reales[
                (
                    (reales["tipo"] == str(TipoMovimiento.INGRESO))
                    & reales["cuenta_id"].isin(restringidas)
                )
                | reales["cuenta_destino_id"].isin(restringidas)
            ]
        if reales.empty:
            return simulados

        fechas = pd.to_datetime(reales["fecha"])
        usados: set[int] = set()

        def cumplidor(simulado: dict[str, object], ventana: int | None) -> int | None:
            """El movimiento que cumple un simulado, buscado a `ventana` días."""
            objetivo = pd.Timestamp(simulado["fecha"])
            cerca = reales[~reales["id"].isin(usados)]
            if ventana is not None:
                cerca = cerca[(fechas - objetivo).dt.days.abs() <= ventana]
            if tipo == SIMULADO_APORTACION and simulado["cuenta_id"] is not None:
                fondo = int(simulado["cuenta_id"])
                cerca = cerca[
                    (cerca["cuenta_id"] == fondo)
                    | (cerca["cuenta_destino_id"] == fondo)
                ]
            monto = float(simulado["monto"])
            nombre = str(simulado["concepto"]).strip().lower()
            parecido = (cerca["monto"] - monto).abs() <= max(
                monto * TOLERANCIA_MONTO, 1.0
            )
            lo_nombra = (
                cerca["descripcion"]
                .fillna("")
                .str.lower()
                .str.contains(nombre, regex=False)
                if nombre
                else pd.Series(False, index=cerca.index)
            )
            cumple = cerca[parecido | lo_nombra]
            if cumple.empty:
                return None
            distancia = (pd.to_datetime(cumple["fecha"]) - objetivo).abs()
            return int(cumple.loc[distancia.idxmin(), "id"])

        # Primero cerca de su día; lo que no, en cualquier día del mes:
        # cuando depositan antes (en diciembre la aportación llega a
        # principios de mes) ya pasó y no se simula otra vez.
        pendientes = list(simulados)
        for ventana in (VENTANA_INGRESO_DIAS, None):
            quedan = []
            for simulado in pendientes:
                encontrado = cumplidor(simulado, ventana)
                if encontrado is None:
                    quedan.append(simulado)
                else:
                    usados.add(encontrado)
            pendientes = quedan
        return pendientes

    def _ingreso_simulado(self, mes: date, hoy: date) -> float:
        """Lo que se simula que entra en un mes, para pagar."""
        return sum(
            i["monto"] for i in self.simulados_del_mes(mes, SIMULADO_INGRESO, hoy)
        )

    def _aportado(self, mes: date, cuenta_id: int, hoy: date) -> float:
        """Lo que se simula aportar a un fondo en un mes."""
        return sum(
            a["monto"]
            for a in self.simulados_del_mes(mes, SIMULADO_APORTACION, hoy)
            if a["cuenta_id"] is not None and int(a["cuenta_id"]) == cuenta_id
        )

    # ── Gastos planeados ─────────────────────────────────
    #
    # Un gasto que todavía no pasa, con sólo descripción y monto, para ver
    # cómo quedaría el plan si se hace: entra a su mes como algo que toca
    # pagar. No se pospone solo —la idea es ver qué pasa si se gasta—,
    # pero se puede pagar una parte. Se registra hasta que se compra, y
    # queda ligado a su movimiento.
    #
    # Con qué cuenta se va a pagar decide qué dinero usa: el efectivo del
    # mes, si es líquida; los vales, que van aparte de lo disponible; o el
    # efectivo del mes en que se paga la tarjeta, si es de crédito.

    def gastos_planeados(self, mes: date | None = None) -> pd.DataFrame:
        """
        Los gastos planeados, todos o sólo los de un mes.

        `origen` dice de dónde salió cada uno —un deseo, un proyecto, una
        lista del súper— y `se_paga`, qué día sale el dinero: el de la
        compra o, con una tarjeta que tiene ciclo, su fecha de pago.
        """
        filas = []
        for fila in self._plan.gastos():
            inicio = date(int(fila["mes"][:4]), int(fila["mes"][5:]), 1)
            fecha = date.fromisoformat(fila["fecha"]) if fila["fecha"] else None
            filas.append(
                fila
                | {
                    "mes": inicio,
                    "fecha": fecha,
                    "origen": _origen_de_compra(fila),
                    "se_paga": _cuando_se_paga(fila, fecha or inicio),
                }
            )
        columnas = [
            "id",
            "mes",
            "concepto",
            "monto",
            "fecha",
            "cuenta_id",
            "cuenta",
            "tipo_cuenta",
            "origen",
            "se_paga",
            "deseo_id",
            "lista_id",
            "lista",
            "proyecto",
            "categoria_id",
            "movimiento_id",
        ]
        enteras = [
            "cuenta_id",
            "deseo_id",
            "lista_id",
            "categoria_id",
            "movimiento_id",
        ]
        gastos = pd.DataFrame(filas, columns=columnas).astype(
            dict.fromkeys(enteras, "Int64")
        )
        if mes is not None:
            gastos = gastos[gastos["mes"] == date(mes.year, mes.month, 1)]
        return gastos.reset_index(drop=True)

    def planear_gasto(
        self,
        mes: date,
        concepto: str,
        monto: float,
        fecha: date | None = None,
        cuenta_id: int | None = None,
        deseo_id: int | None = None,
        lista_id: int | None = None,
    ) -> int:
        """
        Planea un gasto en un mes, sólo para el plan.

        Parameters
        ----------
        fecha : date, optional
            El día que se piensa comprar. Manda sobre `mes`: el gasto va al
            mes de su fecha.
        cuenta_id : int, optional
            Con qué se va a pagar. Sin cuenta, sale del efectivo del mes.
        deseo_id, lista_id : int, optional
            De qué deseo —suelto o de un proyecto— o lista del súper salió.

        Raises
        ------
        ValueError
            Si falta la descripción, el monto no es positivo o con esa
            cuenta no se puede pagar una compra.
        """
        concepto, monto = self._validar_compra(concepto, monto, cuenta_id)
        try:
            return self._plan.crear_gasto(
                fecha or mes, concepto, monto, fecha, cuenta_id, deseo_id, lista_id
            )
        except sqlite3.IntegrityError as error:
            raise ValueError("Eso ya no existe. Actualiza la lista.") from error

    def registrados(self) -> dict[str, date]:
        """Las compras y los cargos registrados desde el plan: {clave: qué día}."""
        gastos = self.gastos_planeados()
        hechas = gastos[gastos["movimiento_id"].notna()]
        return {f"planeado:{g.id}": g.fecha for g in hechas.itertuples()} | {
            clave: fecha
            for clave, (_, fecha) in self._plan.cargos_registrados().items()
        }

    def cargo_registrado(self, clave: str) -> bool:
        """Si un cargo fijo ya tiene un movimiento, enlazado o reconocido."""
        if clave in self._plan.cargos_registrados():
            return True
        _, cargo_id, texto = clave.split(":")
        fecha = date.fromisoformat(texto) if texto != "None" else None
        calendario = self.calendario(fecha or date.today())
        if calendario.empty:
            return False
        suyo = (calendario["id"] == int(cargo_id)) & (calendario["fecha"] == fecha)
        return bool(calendario.loc[suyo, "movimiento_id"].notna().any())

    def enlazar_cargo(self, clave: str, movimiento_id: int) -> None:
        """Da por pagado un cargo fijo con el movimiento que lo registró."""
        self._plan.enlazar_cargo(clave, int(movimiento_id))

    def cambiar_gasto_planeado(
        self,
        gasto_id: int,
        mes: date,
        concepto: str,
        monto: float,
        fecha: date | None = None,
        cuenta_id: int | None = None,
    ) -> None:
        """
        Cambia qué, cuánto, cuándo o con qué se va a comprar algo planeado.

        Raises
        ------
        ValueError
            Por lo mismo que `planear_gasto`, o si ya no está en el plan.
        """
        concepto, monto = self._validar_compra(concepto, monto, cuenta_id)
        if not self._plan.actualizar_gasto(
            int(gasto_id), fecha or mes, concepto, monto, fecha, cuenta_id
        ):
            raise ValueError("Ese gasto ya no está en el plan.")

    def _validar_compra(
        self, concepto: str, monto: float, cuenta_id: int | None
    ) -> tuple[str, float]:
        """Normaliza una compra planeada y revisa que se pueda pagar así."""
        concepto = (concepto or "").strip()
        if not concepto:
            raise ValueError("Ponle una descripción al gasto.")
        if float(monto) <= 0:
            raise ValueError("El monto va en positivo.")
        if cuenta_id is not None:
            cuentas = self.cuentas_para_comprar()
            if int(cuenta_id) not in set(cuentas["cuenta_id"].astype(int)):
                raise ValueError("Con esa cuenta no se puede pagar una compra.")
        return concepto, round(float(monto), 2)

    def cuentas_para_comprar(self, hoy: date | None = None) -> pd.DataFrame:
        """
        Las cuentas con que se puede pagar una compra, con su saldo de hoy.

        Lo líquido, los vales y las tarjetas. Un fondo restringido no: hay
        que retirarlo primero, y eso se simula aparte.
        """
        columnas = ["cuenta_id", "cuenta", "tipo", "saldo"]
        saldos = self._patrimonio.saldos(hoy or date.today())
        if saldos.empty:
            return pd.DataFrame(columns=columnas)
        sirve = saldos["tipo"].map(
            lambda t: (
                TipoCuenta(t).es_liquida
                or t in (str(TipoCuenta.VALES), str(TipoCuenta.CREDITO))
            )
        )
        elegidas = saldos[sirve & ~saldos["restringida"].astype(bool)]
        return elegidas.assign(saldo=elegidas["saldo"].round(2))[columnas].reset_index(
            drop=True
        )

    def _vales_tras_compras(self, hoy: date) -> dict[int, float]:
        """
        Lo que quedaría en los vales después de cada compra planeada con ellos.

        Van en orden de fecha contra lo que hay hoy: lo que depositen
        después no se sabe, así que no se supone.
        """
        gastos = self.gastos_planeados()
        pagadas = self._plan.claves_pagadas()
        actual = date(hoy.year, hoy.month, 1)
        saldos = self.cuentas_para_comprar(hoy).set_index("cuenta_id")["saldo"]
        quedan: dict[int, float] = {}
        resultado: dict[int, float] = {}
        for gasto in gastos.itertuples():
            if (
                gasto.tipo_cuenta != str(TipoCuenta.VALES)
                or gasto.mes < actual
                or f"planeado:{gasto.id}" in pagadas
            ):
                continue
            cuenta = int(gasto.cuenta_id)
            antes = quedan.get(cuenta, float(saldos.get(cuenta, 0.0)))
            quedan[cuenta] = round(antes - float(gasto.monto), 2)
            resultado[int(gasto.id)] = quedan[cuenta]
        return resultado

    def enlazar_compra(
        self,
        gasto_id: int,
        movimiento_id: int,
        fecha: date,
        monto: float,
        cuenta_id: int,
    ) -> None:
        """Da por hecha una compra planeada con el movimiento que la registró."""
        self._plan.enlazar_compra(
            int(gasto_id),
            int(movimiento_id),
            fecha,
            round(float(monto), 2),
            int(cuenta_id),
        )

    def quitar_gasto_planeado(self, gasto_id: int) -> None:
        """Quita un gasto planeado."""
        self._plan.eliminar_gasto(int(gasto_id))

    def _obligaciones_planeadas(
        self, mes: date, desde: date, hoy: date, reglas: pd.DataFrame
    ) -> list[Obligacion]:
        """
        Los gastos planeados de un mes, como algo que toca pagar.

        Lo que se compra con vales, o con una tarjeta que se paga otro mes,
        está en su mes sin usar su efectivo. Lo de la tarjeta se pide en el
        mes en que toca pagarla, mientras la compra no se tache: después ya
        es parte de lo que la tarjeta debe. `desde` es el primer mes del
        plan: lo que se planeó antes y no se hizo no se cobra.
        """
        obligaciones = []
        gastos = self.gastos_planeados()
        pagadas = self._plan.claves_pagadas()
        vales = self._vales_tras_compras(hoy)
        for gasto in gastos.itertuples():
            clave = f"planeado:{gasto.id}"
            con_tarjeta = gasto.tipo_cuenta == str(TipoCuenta.CREDITO)
            mes_de_pago = date(gasto.se_paga.year, gasto.se_paga.month, 1)
            otro_mes = con_tarjeta and mes_de_pago != gasto.mes
            regla = (
                reglas.loc[int(gasto.cuenta_id)]
                if con_tarjeta and int(gasto.cuenta_id) in reglas.index
                else None
            )

            if gasto.mes == mes:
                aparte = ""
                if gasto.tipo_cuenta == str(TipoCuenta.VALES):
                    queda = vales.get(int(gasto.id), 0.0)
                    aparte = "Sale de tus vales" + (
                        f": te quedarían ${queda:,.2f}"
                        if queda >= 0
                        else f": con lo que tienen hoy faltan ${-queda:,.2f}"
                    )
                elif otro_mes:
                    aparte = f"Lo pagas con la tarjeta el {gasto.se_paga:%d/%m/%Y}"
                obligacion = Obligacion(
                    clave=clave,
                    concepto=gasto.concepto,
                    origen=gasto.origen
                    + (f" · con {gasto.cuenta}" if gasto.cuenta else ""),
                    monto=float(gasto.monto),
                    vence=gasto.fecha,
                    aparte=aparte,
                )
                if regla is not None and not aparte:
                    obligacion = _con_reglas_de_deuda(obligacion, regla)
                obligaciones.append(obligacion)

            if (
                otro_mes
                and mes_de_pago == mes
                and gasto.mes >= desde
                and clave not in pagadas
            ):
                cargo = Obligacion(
                    clave=f"cargo:{int(gasto.cuenta_id)}:{gasto.id}",
                    concepto=f"{gasto.concepto} (con {gasto.cuenta})",
                    origen=COMPRA_CON_TARJETA,
                    monto=float(gasto.monto),
                    vence=gasto.se_paga,
                )
                obligaciones.append(
                    cargo if regla is None else _con_reglas_de_deuda(cargo, regla)
                )
        return obligaciones

    def acciones_del_plan(
        self, plan: list[MesDelPlan], hoy: date | None = None
    ) -> pd.DataFrame:
        """
        Lo que se decidió para armar el plan, mes por mes.

        Los retiros simulados del fondo, lo que se decidió a mano —pagar,
        pagar una parte, posponer— y los faltantes que quedaron como deuda
        nueva. Lo que sigue la sugerencia no aparece: no es una acción.
        """
        hoy = hoy or date.today()
        actual = date(hoy.year, hoy.month, 1)
        filas: list[dict[str, object]] = []
        for indice, mes in enumerate(plan):
            siguiente = plan[indice + 1].mes if indice + 1 < len(plan) else None
            para = f" en {_nombre_de_mes(siguiente)}" if siguiente else " después"

            for tipo, accion in (
                (SIMULADO_INGRESO, "Ingreso simulado"),
                (SIMULADO_APORTACION, "Aportación simulada al fondo"),
            ):
                for simulado in self.simulados_del_mes(mes.mes, tipo, hoy):
                    filas.append(
                        {
                            "mes": mes.mes,
                            "accion": accion,
                            "concepto": simulado["concepto"],
                            "monto": simulado["monto"],
                            "detalle": f"El {simulado['fecha']:%d/%m}"
                            + (
                                f", a {simulado['cuenta']}"
                                if simulado["cuenta"]
                                else ""
                            ),
                        }
                    )
            for gasto in self.gastos_planeados(mes.mes).itertuples():
                filas.append(
                    {
                        "mes": mes.mes,
                        "accion": "Gasto planeado",
                        "concepto": gasto.concepto,
                        "monto": float(gasto.monto),
                        "detalle": " · ".join(
                            p
                            for p in (
                                "Sólo en el plan",
                                f"el {gasto.fecha:%d/%m}" if gasto.fecha else "",
                                f"con {gasto.cuenta}" if gasto.cuenta else "",
                            )
                            if p
                        ),
                    }
                )
            liquidacion = _dia_del_mes(mes.mes, DIA_LIQUIDACION_FONDO)
            for cuenta, monto in self.liquidaciones_del_mes(mes.mes, hoy):
                filas.append(
                    {
                        "mes": mes.mes,
                        "accion": "Liquidación del fondo (simulado)",
                        "concepto": cuenta,
                        "monto": monto,
                        "detalle": f"Lo que no retiraste; entra el {liquidacion:%d/%m}",
                    }
                )
            abono = _dia_del_mes(mes.mes, DIA_ABONO_RETIRO)
            # Un retiro de un mes que ya pasó no entra: si se hizo, ya está
            # en las cuentas.
            retiros = self._retiros_del_mes(mes.mes, hoy) if mes.mes >= actual else []
            for cuenta, monto in retiros:
                filas.append(
                    {
                        "mes": mes.mes,
                        "accion": "Retirar del fondo (simulado)",
                        "concepto": cuenta,
                        "monto": monto,
                        "detalle": f"Entra el {abono:%d/%m}",
                    }
                )
            decididas = self._decisiones_del_plan(mes.mes, mes.mes == actual)
            for r in mes.resoluciones:
                if not r.manual or r.obligacion.clave not in decididas:
                    continue
                decision, monto_decidido = decididas[r.obligacion.clave]
                # La acción es lo que se decidió, no lo que resultó: pagar
                # una parte sin dinero sigue siendo pagar una parte.
                if decision == Decision.PAGADO:
                    accion, monto = "Ya pagado", r.obligacion.monto
                    detalle = "No sale de lo que tienes"
                elif decision == Decision.POSPONER:
                    accion, monto, detalle = "Posponer", r.pospuesto, f"Se paga{para}"
                elif decision == Decision.PARCIAL:
                    accion = "Pagar una parte"
                    monto = float(monto_decidido or 0.0)
                    resto = round(r.obligacion.monto - monto, 2)
                    detalle = f"El resto ({resto:,.2f}) se paga{para}" if resto else ""
                else:
                    accion, monto, detalle = "Pagar", r.obligacion.monto, ""
                if r.falta > 0:
                    detalle = (detalle + " · " if detalle else "") + (
                        f"no alcanzan {r.falta:,.2f}, van a la deuda nueva"
                    )
                filas.append(
                    {
                        "mes": mes.mes,
                        "accion": accion,
                        "concepto": r.obligacion.concepto,
                        "monto": monto,
                        "detalle": detalle,
                    }
                )
            if mes.falta > 0:
                deuda = faltante_de(mes)
                filas.append(
                    {
                        "mes": mes.mes,
                        "accion": "Queda como deuda nueva",
                        "concepto": deuda.concepto,
                        "monto": mes.falta,
                        "detalle": f"Lo que no alcanzó; se paga{para}",
                    }
                )

        return pd.DataFrame(
            filas, columns=["mes", "accion", "concepto", "monto", "detalle"]
        )

    def entradas_planeadas(
        self, mes: date, hoy: date | None = None
    ) -> list[tuple[str, float]]:
        """
        Lo que el plan supone que entra en un mes futuro, renglón por renglón.

        Son los mismos rubros con que el plan arma ese mes: cada ingreso
        fijo por lo esperado, los ingresos simulados, los retiros del
        fondo y su liquidación en diciembre. Suman lo que el plan dice que
        entra.
        """
        hoy = hoy or date.today()
        inicio = date(mes.year, mes.month, 1)
        filas: list[tuple[str, float]] = [
            (str(fijo.concepto), float(fijo.monto))
            for fijo in self._ingresos_fijos.listar(solo_activos=True).itertuples()
        ]
        filas += [
            (f"{s['concepto']} (simulado)", float(s["monto"]))
            for s in self.simulados_del_mes(inicio, SIMULADO_INGRESO, hoy)
        ]
        filas += [
            (f"Retiro de {cuenta} (simulado)", monto)
            for cuenta, monto in self._retiros_del_mes(inicio, hoy)
        ]
        filas += [
            (f"Liquidación de {cuenta} (simulado)", monto)
            for cuenta, monto in self.liquidaciones_del_mes(inicio, hoy)
        ]
        return [(c, round(m, 2)) for c, m in filas if m]

    def _retiros_del_mes(
        self, mes: date, hoy: date | None = None
    ) -> list[tuple[str, float]]:
        """
        Los retiros simulados de un mes, como (cuenta, monto).

        En el mes en curso, menos lo que ya se retiró de verdad: eso ya
        está en lo disponible.
        """
        hoy = hoy or date.today()
        clave_mes = f"{mes:%Y-%m}"
        nombres = self._patrimonio.nombres_de_cuentas()
        resultado = []
        for (mes_retiro, cuenta), monto in self._plan.retiros().items():
            if mes_retiro != clave_mes:
                continue
            pendiente = self._retiro_pendiente(mes, cuenta, monto, hoy)
            if pendiente > 0:
                resultado.append((nombres.get(cuenta, "fondo"), pendiente))
        return resultado

    def decidir(
        self,
        mes: date,
        clave: str,
        decision: str | None,
        monto: float | None = None,
        base: float | None = None,
    ) -> None:
        """
        Guarda qué hacer con un concepto del mes; None vuelve a la sugerencia.

        Parameters
        ----------
        base : float, optional
            Lo que se debe hoy del concepto, al decidir pagar una parte en
            el mes en curso. Si después la deuda baja —se pagó y se verificó
            el saldo—, lo que bajó cuenta para esa parte y no se pide otra
            vez.

        Raises
        ------
        ValueError
            Si la decisión no existe, un pago parcial no dice cuánto o se
            marca como pagada una deuda: eso lo dice su saldo.
        """
        if decision is None:
            self._plan.quitar_ajuste(mes, clave)
            return

        decision = Decision(decision)
        if decision == Decision.PARCIAL and (monto is None or float(monto) < 0):
            raise ValueError("Di cuánto vas a pagar de ese concepto.")
        if decision == Decision.PAGADO and es_de_deuda(clave):
            raise ValueError(
                "Lo que debes de una tarjeta o un préstamo sale de su saldo: si ya "
                "lo pagaste, verifica el saldo de esa cuenta en Saldos y deudas y lo "
                "que falta por pagar baja solo."
            )
        parcial = decision == Decision.PARCIAL
        self._plan.guardar_ajuste(
            mes,
            clave,
            str(decision),
            float(monto) if parcial else None,
            round(float(base), 2) if parcial and base is not None else None,
        )

    def decisiones(self, mes: date) -> dict[str, tuple[str, float | None]]:
        """Lo decidido a mano en el mes: {clave: (decisión, monto)}."""
        return self._plan.ajustes(date(mes.year, mes.month, 1))

    def desmarcar_pagado(self, mes: date, clave: str) -> None:
        """
        Vuelve a dejar por pagar lo que se había marcado como pagado.

        Quita la marca de cualquier mes —la de un cargo de una sola vez vale
        en todos— y lo decidido para ese concepto en este mes, para que
        regrese a la sugerencia.

        Raises
        ------
        ValueError
            Si ya se registró desde el plan: lo dice su movimiento.
        """
        if clave in self.registrados():
            raise ValueError(
                "Eso ya está registrado. Si no fue así, borra su movimiento y "
                "vuelve a quedar pendiente."
            )
        self._plan.quitar_pagado(clave)
        self._plan.quitar_ajuste(mes, clave)

    def olvidar_decisiones(self, mes: date) -> None:
        """Vuelve todo el mes a lo que sugiera el plan."""
        self._plan.quitar_ajustes(mes)

    def plan(
        self,
        mes: date,
        hoy: date | None = None,
        con_lo_registrado: bool = False,
        hasta: date | None = None,
    ) -> list[MesDelPlan]:
        """
        Arma el plan de pagos del mes y lo proyecta hasta la fecha tope.

        El primer mes parte de lo disponible hoy más lo que falta por
        recibir, y sus obligaciones son las de «Por pagar».

        Un ingreso fijo cuya fecha ya pasó, sin registrar, no se suma si el
        saldo de su cuenta se verificó en o después de esa fecha: lo
        disponible ya lo trae. Si el saldo verificado es de antes, se suma,
        porque lo disponible todavía no lo tiene (ver `_fijos_por_sumar`).

        `con_lo_registrado` trae además al primer mes lo que quedó del mes
        anterior sin registro de pago —sus gastos fijos, lo exigible que
        venció en él—, marcado para preguntar si ya se pagó. Si `mes` ya
        pasó y los meses pasados se cuentan con los registros, el plan
        arranca en el mes en curso (ver `inicio_del_plan`). Los siguientes
        suman los ingresos fijos y restan los gastos fijos y las
        parcialidades de los préstamos: sólo lo registrado o configurado,
        sin suponer cuánto se gastará además. Cada mes suma, encima, los
        gastos que se hayan planeado en él. Llega hasta la fecha
        tope más lejana de las deudas, o hasta diciembre si es antes, con
        al menos tres meses y a lo más doce. Con `hasta`, llega justo a ese
        mes —el diciembre del año que se planea—, sin importar los topes.
        """
        hoy = hoy or date.today()
        inicio = self.inicio_del_plan(mes, hoy)
        reglas = self._patrimonio.reglas_de_deudas().set_index("cuenta_id")

        pendientes = self.por_pagar(inicio, hoy, detalle=True)
        primeras = [_obligacion(fila, reglas) for fila in pendientes.to_dict("records")]

        topes = [o.tope for o in primeras if o.tope] + [
            t for t in reglas["posponer_hasta"] if pd.notna(t) and t
        ]
        # Hasta diciembre, que es con lo que se termina el año; más lejos
        # si una deuda se puede posponer más allá, y al menos tres meses.
        ultimo = max(
            [
                date(inicio.year, 12, 1),
                _desplazar_mes(inicio, 2),
                *(date(t.year, t.month, 1) for t in topes),
            ]
        )
        ultimo = min(ultimo, _desplazar_mes(inicio, 11))
        if hasta is not None:
            ultimo = max(date(hasta.year, hasta.month, 1), inicio)

        vistas = {o.clave for o in primeras}
        fijos_activos = self._ingresos_fijos.listar(solo_activos=True)
        ingreso_fijo = (
            float(fijos_activos["monto"].sum()) if not fijos_activos.empty else 0.0
        )
        if con_lo_registrado:
            anteriores = self._pendientes_del_anterior(inicio, hoy, reglas, primeras)
            claves = {o.clave for o in anteriores}
            primeras = [
                *anteriores,
                *(o for o in primeras if o.clave not in claves),
            ]
            vistas = {o.clave for o in primeras}
        resumen = self.resumen(inicio, hoy)
        entra = (
            self._por_llegar(inicio, hoy)
            + sum(monto for _, monto in self._retiros_del_mes(inicio, hoy))
            + self._ingreso_simulado(inicio, hoy)
            + sum(monto for _, monto in self.liquidaciones_del_mes(inicio, hoy))
        )
        entradas = [
            EntradaMes(
                inicio,
                entra,
                (
                    *primeras,
                    *self._obligaciones_planeadas(inicio, inicio, hoy, reglas),
                ),
            )
        ]

        # Lo que falta de cada préstamo después de lo que ya se pide este
        # mes: las parcialidades futuras no deben pasarse de ahí.
        exigibles = self._patrimonio.exigibles(hoy).set_index("cuenta_id")
        restante_prestamo = {
            int(cuenta_id): max(
                float(exigibles.loc[cuenta_id, "deuda"])
                - float(exigibles.loc[cuenta_id, "pendiente"]),
                0.0,
            )
            for cuenta_id in exigibles.index
        }

        siguiente = _desplazar_mes(inicio, 1)
        while siguiente <= ultimo:
            obligaciones: list[Obligacion] = []
            calendario = self.calendario(siguiente, hoy, en_plan=True)
            if not calendario.empty:
                for cargo in calendario.itertuples():
                    clave = f"fijo:{cargo.id}:{cargo.fecha}"
                    if (
                        clave in vistas
                        or cargo.estado == str(EstadoPago.PAGADO)
                        or bool(cargo.en_sin_pagar)
                    ):
                        continue
                    vistas.add(clave)
                    obligaciones.append(
                        Obligacion(
                            clave=clave,
                            concepto=cargo.servicio,
                            origen=cargo.clase,
                            monto=float(cargo.monto),
                            vence=cargo.fecha,
                            posponible=bool(cargo.posponible),
                            tope=(
                                cargo.posponer_hasta
                                if pd.notna(cargo.posponer_hasta)
                                else None
                            ),
                            parcial=False,
                        )
                    )

            for cuenta_id, regla in reglas.iterrows():
                if pd.isna(regla["pago_mensual"]) or pd.isna(regla["dia_pago"]):
                    continue
                vence = _dia_del_mes(siguiente, int(regla["dia_pago"]))
                # La que ya cuenta en lo exigible de hoy no se pide otra vez.
                ya_pedida = (
                    exigibles.loc[cuenta_id, "fecha_limite"]
                    if cuenta_id in exigibles.index
                    else None
                )
                if ya_pedida is not None and pd.notna(ya_pedida) and vence <= ya_pedida:
                    continue
                parcialidad = min(
                    float(regla["pago_mensual"]), restante_prestamo.get(cuenta_id, 0.0)
                )
                if parcialidad <= 0:
                    continue
                restante_prestamo[cuenta_id] -= parcialidad
                obligaciones.append(
                    _con_reglas_de_deuda(
                        Obligacion(
                            clave=f"parcialidad:{cuenta_id}:{siguiente:%Y-%m}",
                            concepto=f"Parcialidad de {regla['cuenta']}",
                            origen=DEUDA_EXIGIBLE,
                            monto=round(parcialidad, 2),
                            vence=vence,
                        ),
                        regla,
                    )
                )

            obligaciones.extend(
                self._obligaciones_planeadas(siguiente, inicio, hoy, reglas)
            )
            retiros = (
                sum(monto for _, monto in self._retiros_del_mes(siguiente, hoy))
                + self._ingreso_simulado(siguiente, hoy)
                + sum(monto for _, monto in self.liquidaciones_del_mes(siguiente, hoy))
            )
            entradas.append(
                EntradaMes(siguiente, ingreso_fijo + retiros, tuple(obligaciones))
            )
            siguiente = _desplazar_mes(siguiente, 1)

        ajustes = {
            entrada.mes: {
                clave: Ajuste(Decision(decision), monto)
                for clave, (decision, monto) in self._decisiones_del_plan(
                    entrada.mes, entrada.mes == inicio
                ).items()
            }
            for entrada in entradas
        }
        if con_lo_registrado:
            ajustes[inicio] = self._con_lo_abonado(inicio, ajustes[inicio], primeras)
        return proyectar(resumen.disponible, entradas, ajustes)

    def _con_lo_abonado(
        self, mes: date, ajustes: dict[str, Ajuste], obligaciones: list[Obligacion]
    ) -> dict[str, Ajuste]:
        """
        Descuenta de cada «pagar una parte» lo que la deuda bajó desde entonces.

        Al decidir pagar una parte de una tarjeta o de lo exigible en el mes
        en curso se guarda cuánto se debía. Si hoy se debe menos, la
        diferencia se pagó —se registró o se verificó el saldo— y cuenta
        para esa parte: no se pide otra vez.
        """
        bases = self._plan.bases(mes)
        montos = {o.clave: o.monto for o in obligaciones}
        resultado = dict(ajustes)
        for clave, ajuste in ajustes.items():
            if (
                ajuste.decision != Decision.PARCIAL
                or clave not in bases
                or clave not in montos
                or not es_de_deuda(clave)
            ):
                continue
            abonado = round(bases[clave] - montos[clave], 2)
            if abonado > 0:
                resultado[clave] = replace(ajuste, abonado=abonado)
        return resultado

    def _pendientes_del_anterior(
        self,
        mes: date,
        hoy: date,
        reglas: pd.DataFrame,
        de_hoy: list[Obligacion],
    ) -> list[Obligacion]:
        """
        Lo que quedó del mes anterior a `mes` sin registro de pago.

        Sus gastos fijos —con la renta del día 1 que se pagaba con el
        dinero de ese mes— y lo exigible de hoy que ya había vencido en
        él. Van marcados para preguntar si ya se pagaron.
        """
        anterior = _desplazar_mes(mes, -1)
        fin = _limites_del_mes(anterior)[1]
        cargos = [
            _obligacion(fila, reglas)
            for fila in _cargos_pendientes(self.calendario(anterior, hoy))
        ]
        vencidas = [
            o
            for o in de_hoy
            if o.clave.startswith("exigible:")
            and o.vence is not None
            and o.vence <= fin
        ]
        return [replace(o, del_mes_anterior=True) for o in (*cargos, *vencidas)]

    def _por_llegar(self, mes: date, hoy: date) -> float:
        """
        Lo que falta por recibir en el mes y no está en lo disponible.

        Un ingreso fijo cuya fecha ya pasó y no se registró sólo se da por
        recibido si el saldo de su cuenta se verificó ese día o después: ese
        saldo ya lo trae. Si el último saldo verificado es de antes, lo
        disponible todavía no lo tiene y se suma aquí. Lo registrado como
        pendiente también cuenta.
        """
        fijos, registrados = self._ingresos_del_mes(mes, hoy)
        return round(
            float(fijos.loc[self._fijos_por_sumar(fijos, hoy), "monto"].sum())
            + float(
                registrados.loc[
                    registrados["cuenta_como"] == COMO_PENDIENTE, "monto"
                ].sum()
            ),
            2,
        )

    def _fijos_por_sumar(self, fijos: pd.DataFrame, hoy: date) -> pd.Series:
        """
        Qué ingresos fijos del mes faltan en lo disponible de `hoy`.

        Los que todavía no llegan, y los atrasados —su fecha ya pasó sin
        registro— cuya cuenta no tiene un saldo verificado en o después de
        esa fecha. Sin cuenta en el ingreso fijo, basta con que alguna
        cuenta líquida se haya verificado desde entonces.
        """
        por_recibir = fijos["estado"] == str(EstadoIngreso.POR_RECIBIR)
        atrasados = fijos["estado"] == str(EstadoIngreso.ATRASADO)
        if not atrasados.any():
            return por_recibir

        saldos = self._patrimonio.saldos(hoy)
        liquidas = saldos[
            saldos["tipo"].map(lambda t: TipoCuenta(t).es_liquida)
            & ~saldos["restringida"].astype(bool)
        ]
        verificada: dict[int, date] = {}
        for cuenta in liquidas.itertuples():
            if pd.notna(cuenta.ancla_fecha) and cuenta.ancla_fecha.date() <= hoy:
                verificada[int(cuenta.cuenta_id)] = cuenta.ancla_fecha.date()
        cuenta_de = {
            int(f.id): _entero_o_nulo(f.cuenta_id)
            for f in self._ingresos_fijos.listar().itertuples()
        }

        def falta(fila) -> bool:
            cuenta_id = cuenta_de.get(int(fila["id"]))
            if cuenta_id is not None:
                desde = verificada.get(cuenta_id)
            else:
                desde = max(verificada.values(), default=None)
            return desde is None or desde < fila["fecha"]

        return por_recibir | (atrasados & fijos.apply(falta, axis=1).astype(bool))

    def vista_del_plan(
        self, hoy: date | None = None, anio: int | None = None
    ) -> VistaDelPlan:
        """
        El plan que se enseña: hasta diciembre de `anio`, o hasta la fecha
        tope si no se da.

        Con lo planeado, arranca en el mes anterior como se planeó, desde
        su día 1 y con todo lo que se esperaba recibir, y lo que sigue
        hereda esa simulación. Con lo registrado, arranca en el mes en curso
        con lo que hay hoy en las cuentas más lo que falta por llegar, y
        trae lo que quedó del mes anterior sin registro de pago para
        preguntar si ya se pagó.
        """
        hoy = hoy or date.today()
        actual = date(hoy.year, hoy.month, 1)
        hasta = date(anio, 12, 1) if anio is not None else None
        if self.meses_pasados() == PASADOS_PLAN:
            anterior = _desplazar_mes(actual, -1)
            return VistaDelPlan(
                meses=self.plan(anterior, anterior, hasta=hasta),
                desde=anterior,
                con_lo_registrado=False,
            )
        return VistaDelPlan(
            meses=self.plan(actual, hoy, con_lo_registrado=True, hasta=hasta),
            desde=hoy,
            con_lo_registrado=True,
        )

    def _decisiones_del_plan(
        self, mes: date, es_el_primero: bool
    ) -> dict[str, tuple[str, float | None]]:
        """
        Lo decidido para un mes, tal como lo aplica el plan.

        Lo marcado como pagado en otro mes, si es un cargo de una sola vez,
        también vale aquí. Cuando un mes llega a ser el primero del plan, su
        parcialidad deja
        de ir aparte y se vuelve parte de lo exigible de la deuda. Lo que
        se había decidido para ella vale entonces para lo exigible, si no
        hay una decisión propia para eso.
        """
        guardadas = self._plan.ajustes(date(mes.year, mes.month, 1))
        # Lo que se marcó como pagado lo está en cualquier mes: un cargo
        # fijo de una fecha, un gasto sin pagar, una parcialidad. Lo
        # exigible y el saldo de una tarjeta, no: su clave vuelve cada mes.
        for clave in self._plan.claves_pagadas():
            if clave.startswith(("fijo:", "sinpagar:", "planeado:", "parcialidad:")):
                guardadas.setdefault(clave, (str(Decision.PAGADO), None))
            # Una compra hecha ya no se paga por partes ni se pospone.
            if clave.startswith("planeado:"):
                guardadas[clave] = (str(Decision.PAGADO), None)
        if es_el_primero:
            sufijo = f":{mes:%Y-%m}"
            for clave, valor in list(guardadas.items()):
                # «Pagado» no pasa: la parcialidad es sólo una parte de lo
                # exigible, y marcarlo todo pagado escondería el resto.
                if (
                    clave.startswith("parcialidad:")
                    and clave.endswith(sufijo)
                    and valor[0] != str(Decision.PAGADO)
                ):
                    guardadas.setdefault(f"exigible:{clave.split(':')[1]}", valor)
        return guardadas

    def flujo_del_plan(
        self, plan: list[MesDelPlan], hoy: date | None = None
    ) -> pd.DataFrame:
        """
        Pone el plan en el calendario: qué día entra y qué día sale cuánto.

        Cada pago va el día en que vence (o hoy, si ya venció o no tiene
        fecha; o al empezar su mes, en uno futuro). Los ingresos fijos
        entran su día; en el mes en curso, sólo los que faltan por llegar.
        El saldo empieza en lo disponible hoy y acumula día con día: si
        baja de cero a mitad
        de mes, es que ese día no alcanza aunque el mes cierre bien.

        Returns
        -------
        pandas.DataFrame
            `fecha`, `concepto`, `origen`, `entra`, `sale` y `saldo`,
            ordenado por fecha, con lo que entra antes de lo que sale en
            un mismo día.
        """
        hoy = hoy or date.today()
        columnas = ["fecha", "concepto", "origen", "entra", "sale", "saldo"]
        if not plan:
            return pd.DataFrame(columns=columnas)

        eventos: list[dict[str, object]] = []

        # Lo que entra empieza en el mes de hoy: en uno que ya pasó, lo que
        # llegó ya está en las cuentas.
        actual = date(hoy.year, hoy.month, 1)
        fijos, registrados = self._ingresos_del_mes(actual, hoy)
        # Uno cuya fecha ya pasó sólo está en las cuentas si se verificó su
        # saldo después; si no, entra hoy.
        por_sumar = self._fijos_por_sumar(fijos, hoy)
        for fila in fijos[por_sumar].itertuples():
            eventos.append(
                _entrada(max(fila.fecha, hoy), fila.concepto, float(fila.monto))
            )
        for fila in registrados[
            registrados["cuenta_como"] == COMO_PENDIENTE
        ].itertuples():
            eventos.append(
                _entrada(
                    max(pd.Timestamp(fila.fecha).date(), hoy),
                    fila.descripcion or "Ingreso por recibir",
                    float(fila.monto),
                )
            )

        for mes in plan:
            if mes.mes < actual:
                continue
            for simulado in self.simulados_del_mes(mes.mes, SIMULADO_INGRESO, hoy):
                eventos.append(
                    _entrada(
                        simulado["fecha"],
                        f"{simulado['concepto']} (simulado)",
                        simulado["monto"],
                    )
                )
            for cuenta, monto in self.liquidaciones_del_mes(mes.mes, hoy):
                eventos.append(
                    _entrada(
                        _dia_del_mes(mes.mes, DIA_LIQUIDACION_FONDO),
                        f"Liquidación de {cuenta} (simulado)",
                        monto,
                    )
                )
            for cuenta, monto in self._retiros_del_mes(mes.mes, hoy):
                eventos.append(
                    _entrada(
                        max(_dia_del_mes(mes.mes, DIA_ABONO_RETIRO), hoy),
                        f"Retiro de {cuenta} (simulado)",
                        monto,
                    )
                )

        catalogo = self._ingresos_fijos.listar(solo_activos=True)
        for mes in plan:
            if mes.mes <= actual:
                continue
            for fijo in catalogo.itertuples():
                eventos.append(
                    _entrada(
                        _dia_del_mes(mes.mes, int(fijo.dia)),
                        fijo.concepto,
                        float(fijo.monto),
                    )
                )

        for mes in plan:
            desde = max(mes.mes, hoy)
            for resolucion in mes.resoluciones:
                if resolucion.pagado <= 0:
                    continue
                obligacion = resolucion.obligacion
                cuando = (
                    obligacion.vence
                    if obligacion.vence is not None and obligacion.vence >= desde
                    else desde
                )
                eventos.append(
                    {
                        "fecha": cuando,
                        "concepto": obligacion.concepto,
                        "origen": obligacion.origen,
                        "entra": 0.0,
                        "sale": resolucion.pagado,
                    }
                )

        df = pd.DataFrame(eventos, columns=columnas[:-1])
        if df.empty:
            return pd.DataFrame(columns=columnas)
        df[["entra", "sale"]] = df[["entra", "sale"]].astype(float)
        df["_orden"] = (df["sale"] > 0).astype(int)
        df = df.sort_values(["fecha", "_orden"], kind="stable").drop(columns="_orden")
        df["saldo"] = (
            plan[0].efectivo_inicial + (df["entra"] - df["sale"]).cumsum()
        ).round(2)
        return df.reset_index(drop=True)[columnas]

    def cierre_del_plan(self, plan: list[MesDelPlan]) -> dict[str, float]:
        """
        Con cuánto se termina el último mes del plan.

        `efectivo` es lo que queda en la mano; `deudas`, lo que se dejó sin
        pagar y seguiría debiéndose —pospuesto o que no alcanzó—; `neto`,
        la diferencia: con cuánto terminas de verdad. `intereses` suma lo
        que lo pospuesto generó a lo largo del plan.
        """
        if not plan:
            return {"efectivo": 0.0, "deudas": 0.0, "neto": 0.0, "intereses": 0.0}

        ultimo = plan[-1]
        deudas = round(ultimo.pospuesto + ultimo.falta, 2)
        return {
            "efectivo": ultimo.queda,
            "deudas": deudas,
            "neto": round(ultimo.queda - deudas, 2),
            "intereses": round(sum(m.intereses for m in plan), 2),
        }


#: Las claves de lo que se debe a una tarjeta o un préstamo. Su monto sale
#: del saldo de la cuenta, así que lo que ya se pagó lo dice ese saldo.
CLAVES_DE_DEUDA = ("exigible:", "tarjeta:", "parcialidad:", "cargo:")


def es_de_deuda(clave: str) -> bool:
    """
    Si un concepto del plan es lo que se debe a una tarjeta o un préstamo.

    No se marca «Pagado»: su monto se recalcula del saldo cada vez, y
    marcarlo escondería también lo que se cargue después. Lo pagado se ve
    al verificar el saldo de la cuenta (o al registrar el pago).
    """
    return clave.startswith(CLAVES_DE_DEUDA)


def es_compra_planeada(clave: str) -> bool:
    """Si es un gasto que se planeó a mano: su fecha es la de la compra."""
    return clave.startswith("planeado:")


def se_registra(clave: str) -> bool:
    """Si marcarlo abre su registro: una compra planeada o un cargo fijo."""
    return clave.startswith(("planeado:", "fijo:"))


def _origen_de_compra(fila: dict[str, object]) -> str:
    """De dónde salió un gasto planeado, dicho para la lista."""
    if fila["lista_id"] is not None:
        return LISTA_DEL_SUPER
    if fila["deseo_id"] is not None:
        return str(fila["proyecto"]) or DESEO
    return GASTO_PLANEADO


def _cuando_se_paga(fila: dict[str, object], compra: date) -> date:
    """
    Qué día sale el dinero de una compra.

    Con una tarjeta que tiene ciclo, en la fecha de pago del corte en que
    cae la compra; la del día del corte todavía entra en él. Sin ciclo no
    se sabe, y se cuenta el día de la compra, como lo demás de esa tarjeta.
    """
    if (
        fila["tipo_cuenta"] != str(TipoCuenta.CREDITO)
        or fila["dia_corte"] is None
        or fila["dia_pago"] is None
    ):
        return compra
    corte = siguiente_dia(int(fila["dia_corte"]), compra - timedelta(days=1))
    return siguiente_dia(int(fila["dia_pago"]), corte)


def _cargos_pendientes(calendario: pd.DataFrame) -> list[dict[str, object]]:
    """Los cargos fijos del calendario sin pagar, como filas de «Por pagar»."""
    if calendario.empty:
        return []
    pendientes = calendario[
        (calendario["estado"] != str(EstadoPago.PAGADO))
        & ~calendario["en_sin_pagar"].astype(bool)
    ]
    return [
        {
            "concepto": cargo.servicio,
            "origen": cargo.clase,
            "cuenta": cargo.cuenta,
            "monto": float(cargo.monto),
            "fecha_limite": cargo.fecha,
            "estado": cargo.estado,
            "clave": f"fijo:{cargo.id}:{cargo.fecha}",
            "cuenta_id": None,
            "posponible": bool(cargo.posponible),
            "tope": cargo.posponer_hasta,
        }
        for cargo in pendientes.itertuples()
    ]


def _saldos_de_tarjeta(exigibles: pd.DataFrame) -> list[dict[str, object]]:
    """
    Lo que debe cada tarjeta aparte de lo que ya es exigible.

    Lo exigible es lo del corte; el resto —lo comprado después— también se
    debe y se paga en el ciclo siguiente. Sin ciclo ni exigible, es todo
    el saldo. Juntos suman la deuda de la tarjeta, sin contar nada dos
    veces.
    """
    saldos = []
    tarjetas = exigibles[exigibles["tipo"] == str(TipoCuenta.CREDITO)]
    for tarjeta in tarjetas.itertuples():
        resto = round(float(tarjeta.deuda) - float(tarjeta.pendiente), 2)
        if resto < 0.005:
            continue

        limite = None
        if (
            pd.notna(tarjeta.dia_corte)
            and pd.notna(tarjeta.dia_pago)
            and tarjeta.corte is not None
        ):
            siguiente_corte = siguiente_dia(int(tarjeta.dia_corte), tarjeta.corte)
            limite = siguiente_dia(int(tarjeta.dia_pago), siguiente_corte)
        saldos.append(
            {
                "cuenta": tarjeta.cuenta,
                "cuenta_id": int(tarjeta.cuenta_id),
                "monto": resto,
                "fecha_limite": limite,
            }
        )

    return saldos


def _nombre_de_mes(mes: date) -> str:
    return f"{MESES_ES[mes.month - 1]} {mes.year}"


def _desplazar_mes(mes: date, meses: int) -> date:
    """El primer día del mes que queda `meses` antes o después de `mes`."""
    indice = mes.year * 12 + mes.month - 1 + meses
    return date(indice // 12, indice % 12 + 1, 1)


def _dia_del_mes(mes: date, dia: int) -> date:
    return date(
        mes.year, mes.month, min(dia, calendar.monthrange(mes.year, mes.month)[1])
    )


def _entrada(fecha: date, concepto: str, monto: float) -> dict[str, object]:
    return {
        "fecha": fecha,
        "concepto": concepto,
        "origen": "Ingreso",
        "entra": round(monto, 2),
        "sale": 0.0,
    }


def _con_reglas_de_deuda(obligacion: Obligacion, regla: pd.Series) -> Obligacion:
    """
    Le pone a una obligación de deuda sus reglas de posponer.

    Una tarjeta siempre se puede posponer —a su costo— y genera intereses
    aunque no se haya capturado su tasa. Un préstamo, sólo si tiene tasa
    o fecha tope; si no, se paga.
    """
    tasa = float(regla["tasa_anual"]) if pd.notna(regla["tasa_anual"]) else 0.0
    tope = regla["posponer_hasta"] if pd.notna(regla["posponer_hasta"]) else None
    es_tarjeta = regla["tipo"] == str(TipoCuenta.CREDITO)
    return replace(
        obligacion,
        posponible=es_tarjeta or tasa > 0 or tope is not None,
        tope=tope,
        tasa_anual=tasa,
        genera_interes=es_tarjeta,
        parcial=True,
    )


def _obligacion(fila: dict, reglas: pd.DataFrame) -> Obligacion:
    """
    Convierte una fila de «Por pagar» en una obligación del plan.

    Lo vencido va como atrasado —obligatorio— sólo si no se puede
    posponer: una deuda que puede esperar hasta diciembre sigue pudiendo
    aunque ya haya pasado su fecha límite de este mes.
    """
    base = Obligacion(
        clave=str(fila["clave"]),
        concepto=str(fila["concepto"]),
        origen=str(fila["origen"]),
        monto=float(fila["monto"]),
        vence=fila["fecha_limite"] if pd.notna(fila["fecha_limite"]) else None,
    )
    cuenta_id = fila.get("cuenta_id")
    if cuenta_id is not None and pd.notna(cuenta_id) and int(cuenta_id) in reglas.index:
        obligacion = _con_reglas_de_deuda(base, reglas.loc[int(cuenta_id)])
    else:
        es_fijo = str(fila["clave"]).startswith("fijo:")
        tope = fila.get("tope")
        obligacion = replace(
            base,
            posponible=bool(fila["posponible"]),
            tope=tope if tope is not None and pd.notna(tope) else None,
            parcial=not es_fijo,
        )

    vencida = fila["estado"] == str(EstadoPago.VENCIDO)
    return replace(obligacion, atrasada=vencida and not obligacion.posponible)


def _estado_ingreso(fecha: date, hoy: date) -> EstadoIngreso:
    """Un ingreso fijo que no ha llegado: por recibir, o atrasado si ya pasó."""
    return EstadoIngreso.ATRASADO if fecha < hoy else EstadoIngreso.POR_RECIBIR


def _buscar_ingreso(
    fijo,
    fecha: date,
    registrados: pd.DataFrame,
    ventana: int | None = VENTANA_INGRESO_DIAS,
) -> int | None:
    """
    Busca, entre lo registrado, el movimiento que trae un ingreso fijo.

    Con `texto`, lo reconoce porque su descripción o su concepto del
    banco lo contienen; sin él, por su categoría. Si el ingreso fijo
    tiene cuenta, además tiene que haber entrado ahí. El monto no se
    exige: una nómina cambia de una quincena a otra. De los que cumplen,
    el más cercano a su día. `ventana` son los días alrededor de su día
    en que se busca; None, cualquiera de los registrados.
    """
    if registrados.empty:
        return None

    objetivo = pd.Timestamp(fecha)
    fechas = pd.to_datetime(registrados["fecha"])
    cerca = (
        registrados
        if ventana is None
        else registrados[(fechas - objetivo).dt.days.abs() <= ventana]
    )
    if pd.notna(fijo.cuenta_id):
        cerca = cerca[cerca["cuenta_id"] == int(fijo.cuenta_id)]

    texto = str(fijo.texto or "").strip().lower()
    if texto:
        cerca = cerca[
            cerca["descripcion"].fillna("").str.lower().str.contains(texto, regex=False)
            | cerca["descripcion_banco"]
            .fillna("")
            .str.lower()
            .str.contains(texto, regex=False)
        ]
    elif pd.notna(fijo.categoria_id):
        cerca = cerca[cerca["categoria_id"] == int(fijo.categoria_id)]
    else:
        return None

    if cerca.empty:
        return None
    return (pd.to_datetime(cerca["fecha"]) - objetivo).abs().idxmin()


def _validar_ingreso_fijo(
    concepto: str,
    monto: float,
    dia: int,
    categoria_id: int | None,
    cuenta_id: int | None,
    texto: str,
    activo: bool,
) -> dict[str, object]:
    """Valida y normaliza los campos de un ingreso fijo."""
    concepto = (concepto or "").strip()
    if not concepto:
        raise ValueError("El ingreso fijo necesita un concepto.")
    if float(monto) < 0:
        raise ValueError("El monto de un ingreso fijo va en positivo.")
    if not 1 <= int(dia) <= 31:
        raise ValueError("El día va del 1 al 31.")

    return {
        "concepto": concepto,
        "monto": float(monto),
        "dia": int(dia),
        "categoria_id": categoria_id,
        "cuenta_id": cuenta_id,
        "texto": (texto or "").strip(),
        "activo": int(bool(activo)),
    }


def _entero_o_nulo(valor: object) -> int | None:
    """Convierte a int cuidando los nulos que llegan desde pandas."""
    if valor is None or pd.isna(valor):
        return None
    return int(valor)


def _limites_del_mes(mes: date) -> tuple[date, date]:
    """El primer y el último día del mes de `mes`."""
    ultimo = calendar.monthrange(mes.year, mes.month)[1]
    return date(mes.year, mes.month, 1), date(mes.year, mes.month, ultimo)


def _buscar_pago(
    cargo: dict, gastos: pd.DataFrame, usados: set[int]
) -> pd.Series | None:
    """
    Busca el gasto que paga un cargo fijo, el más cercano a su fecha.

    Se reconoce por su categoría (y subcategoría, si el cargo la tiene) o
    porque su descripción lo nombra, y por un monto parecido.
    """
    if gastos.empty:
        return None

    fecha = pd.Timestamp(cargo["fecha"])
    cerca = gastos[
        ((pd.to_datetime(gastos["fecha"]) - fecha).dt.days.abs() <= VENTANA_DIAS)
        & ~gastos["id"].isin(usados)
        & (
            (gastos["monto"] - cargo["monto"]).abs()
            <= max(cargo["monto"] * TOLERANCIA_MONTO, 1.0)
        )
    ]
    if cerca.empty:
        return None

    nombre = str(cargo["servicio"]).strip().lower()
    lo_nombra = cerca["descripcion"].fillna("").str.lower().str.contains(
        nombre, regex=False
    ) | cerca["descripcion_banco"].fillna("").str.lower().str.contains(
        nombre, regex=False
    )

    misma_categoria = pd.Series(False, index=cerca.index)
    if pd.notna(cargo["categoria_id"]):
        misma_categoria = cerca["categoria_id"] == int(cargo["categoria_id"])
        if pd.notna(cargo["subcategoria_id"]):
            misma_categoria &= cerca["subcategoria_id"] == int(cargo["subcategoria_id"])

    candidatos = cerca[lo_nombra | misma_categoria]
    if candidatos.empty:
        return None

    distancia = (candidatos["fecha"] - fecha).abs()
    return candidatos.loc[distancia.idxmin()]
