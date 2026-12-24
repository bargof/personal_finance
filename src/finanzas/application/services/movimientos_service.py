from __future__ import annotations

import logging
from datetime import date, datetime, time, timedelta

import pandas as pd

from finanzas.data.repositories.catalogos_repository import CatalogosRepository
from finanzas.data.repositories.movimientos_repository import MovimientosRepository
from finanzas.domain import captura
from finanzas.domain.entities import Movimiento
from finanzas.domain.enums import (
    EstadoMovimiento,
    Naturaleza,
    Necesidad,
    TipoCuenta,
    TipoMovimiento,
)

logger = logging.getLogger(__name__)

# ═══════════════════════════════════════════════════════════
# Movimientos: captura, edición y consulta.
#
# La regla que más se rompe al capturar es el signo: aquí el
# monto siempre entra positivo y el tipo define el efecto.
#
# La segunda que más se rompe es la de la tarjeta de crédito:
# comprar con ella no deja el gasto «por pagar», lo paga la
# tarjeta y lo que se debe es la tarjeta. Aquí se normaliza,
# para que ninguna pantalla tenga que acordarse.
# ═══════════════════════════════════════════════════════════

#: Medio de pago que se asume cuando no se indica, según la cuenta.
_MEDIO_POR_TIPO_DE_CUENTA: dict[str, str] = {
    TipoCuenta.EFECTIVO: "Efectivo",
    TipoCuenta.DEBITO: "Débito",
    TipoCuenta.AHORRO: "Débito",
    TipoCuenta.CREDITO: "Crédito",
}

#: Tope defensivo para un solo movimiento; atrapa ceros de más al teclear.
MONTO_MAXIMO = 100_000_000.0

#: Días alrededor de la fecha que siguen contando como la misma al buscar
#: si algo ya está registrado. Uno basta: el banco suele aplicar al día
#: siguiente, y abrirlo más convierte en sospechoso cualquier gasto que se
#: repite —el café de todos los días— sin serlo.
DIAS_PARECIDO = 1

#: Hasta cuántos días de distancia la fecha de pago se considera la misma
#: que la del gasto —el banco aplica al día siguiente o al lunes—, y por
#: tanto se corre con ella al corregir la fecha.
DIAS_PAGO_PEGADO = 3


class MovimientoInvalidoError(ValueError):
    """El movimiento no cumple las reglas mínimas de captura."""


class _SinEspecificar:
    """
    Centinela para distinguir «no me lo dijiste» de «me dijiste None».

    Importa en la fecha de pago: omitirla registra un gasto ya pagado,
    que es el caso común, mientras que pasar None a propósito registra un
    devengado. Sin el centinela, un llamador que olvidara el campo
    —el importador de Excel, la futura API— inventaría deudas en silencio.
    """


_SIN_FECHA_PAGO = _SinEspecificar()


class MovimientosService:
    """Casos de uso sobre los movimientos del usuario."""

    def __init__(
        self,
        repositorio: MovimientosRepository | None = None,
        catalogos: CatalogosRepository | None = None,
    ) -> None:
        self._repo = repositorio or MovimientosRepository()
        # Las reglas de captura dependen del tipo de cuenta, así que el
        # servicio necesita mirar el catálogo; apunta a la misma base.
        self._catalogos = catalogos or CatalogosRepository(self._repo.db_path)

    # ── Consulta ─────────────────────────────────────────

    def buscar(
        self,
        desde: date | None = None,
        hasta: date | None = None,
        tipos: list[str] | None = None,
        categorias: list[str] | None = None,
        cuentas: list[str] | None = None,
        estado: str | None = None,
        texto: str | None = None,
        limite: int | None = None,
        solo_por_pagar: bool = False,
        proyectos: list[str] | None = None,
        monto_min: float | None = None,
        monto_max: float | None = None,
    ) -> pd.DataFrame:
        """Devuelve los movimientos que cumplen los filtros dados."""
        return self._repo.listar(
            desde=desde,
            hasta=hasta,
            tipos=tipos,
            categorias=categorias,
            cuentas=cuentas,
            estado=estado,
            texto=texto,
            limite=limite,
            solo_por_pagar=solo_por_pagar,
            proyectos=proyectos,
            monto_min=monto_min,
            monto_max=monto_max,
        )

    def parecidos(
        self,
        fecha: date,
        monto: float,
        excluir: list[int] | None = None,
        dias: int = DIAS_PARECIDO,
    ) -> pd.DataFrame:
        """
        Devuelve lo registrado que podría ser el mismo movimiento.

        Es la deduplicación de la importación en pequeño, para quien
        captura a mano: misma cifra y una fecha a un día o menos. Sirve
        de aviso, no de veto —dos cafés iguales el mismo día son dos
        gastos—, así que no filtra por cuenta ni por folio: el duplicado
        que más cuesta ver es el que entró por otro banco, con su propio
        folio y en otra cuenta.
        """
        if monto <= 0:
            return pd.DataFrame()

        return self._repo.parecidos(fecha, monto, dias=dias, excluir=excluir)

    def proyectos(self) -> pd.DataFrame:
        """Devuelve el resumen de gasto e ingreso por proyecto."""
        return self._repo.proyectos()

    def nombres_de_proyecto(self) -> list[str]:
        """Devuelve los proyectos ya usados, para reutilizarlos al capturar."""
        return self._repo.nombres_de_proyecto()

    def empresas(self) -> list[str]:
        """Devuelve las empresas ya usadas, de la más frecuente a la menos."""
        return self._repo.empresas()

    def lugares(self) -> list[str]:
        """Devuelve los lugares ya usados, del más frecuente al menos."""
        return self._repo.lugares()

    def referencias_externas(self, referencias: list[str]) -> set[str]:
        """Devuelve cuáles de esos folios de banco ya están registrados."""
        return self._repo.referencias_externas(referencias)

    def por_pagar(self) -> pd.DataFrame:
        """Devuelve los adeudos generados, del más viejo al más reciente."""
        return self._repo.por_pagar()

    def flujo_por_cuenta(self, periodo: str | None = None) -> pd.DataFrame:
        """Devuelve entradas, salidas y flujo neto por cuenta."""
        return self._repo.flujo_por_cuenta(periodo)

    def total_por_pagar(self) -> float:
        """Devuelve el saldo total de lo gastado que aún no se paga."""
        return self._repo.total_por_pagar()

    def del_periodo(self, periodo: str) -> pd.DataFrame:
        """Devuelve los movimientos de un periodo YYYY-MM."""
        return self._repo.del_periodo(periodo)

    def resumen_mensual(self) -> pd.DataFrame:
        """Devuelve el agregado de ingresos, gastos y ahorro por periodo."""
        return self._repo.resumen_mensual()

    def periodos_disponibles(self) -> list[str]:
        """Devuelve los periodos con movimientos, del más reciente al más viejo."""
        return self._repo.periodos_disponibles()

    def obtener(self, movimiento_id: int) -> pd.Series | None:
        """Devuelve un movimiento por id, o None si no existe."""
        return self._repo.obtener(movimiento_id)

    # ── Escritura ────────────────────────────────────────

    def registrar(
        self,
        fecha: date,
        tipo: str,
        monto: float,
        categoria_id: int,
        cuenta_id: int,
        subcategoria_id: int | None = None,
        cuenta_destino_id: int | None = None,
        medio_pago_id: int | None = None,
        descripcion: str = "",
        necesidad: str = Necesidad.ESENCIAL,
        naturaleza: str = Naturaleza.VARIABLE,
        recurrente: bool = False,
        planeado: bool = True,
        proyecto: str = "",
        etiquetas: str = "",
        nota: str = "",
        estado: str = EstadoMovimiento.CONFIRMADO,
        fecha_pago: date | None | _SinEspecificar = _SIN_FECHA_PAGO,
        descripcion_banco: str = "",
        referencia_externa: str = "",
        empresa: str = "",
        lugar: str = "",
        hora: time | None = None,
        fecha_banco: date | None = None,
    ) -> int:
        """
        Registra un movimiento nuevo.

        Parameters
        ----------
        fecha_pago : date or None, optional
            Cuándo salió el dinero. Si se omite, se asume pagado el día
            del gasto. Pasar None explícitamente registra un devengado:
            el gasto pesa en el presupuesto de `fecha` pero no toca la
            caja hasta que se pague.

        Returns
        -------
        int
            Identificador del movimiento creado.

        Raises
        ------
        MovimientoInvalidoError
            Si el monto no es positivo o falta un dato obligatorio.
        """
        if isinstance(fecha_pago, _SinEspecificar):
            fecha_pago = fecha

        # Lo capturado a mano no trae fecha del banco. Se asume que el banco
        # lo aplica al día siguiente: así, cuando llegue el estado de cuenta,
        # la deduplicación lo reconoce a la primera y no como «posible».
        if fecha_banco is None and not descripcion_banco and not referencia_externa:
            fecha_banco = fecha + timedelta(days=1)

        movimiento = self._preparar(
            fecha=fecha,
            tipo=tipo,
            monto=monto,
            categoria_id=categoria_id,
            cuenta_id=cuenta_id,
            subcategoria_id=subcategoria_id,
            cuenta_destino_id=cuenta_destino_id,
            medio_pago_id=medio_pago_id,
            descripcion=descripcion,
            necesidad=necesidad,
            naturaleza=naturaleza,
            recurrente=recurrente,
            planeado=planeado,
            proyecto=proyecto,
            etiquetas=etiquetas,
            nota=nota,
            estado=estado,
            fecha_pago=fecha_pago,
            descripcion_banco=descripcion_banco,
            referencia_externa=referencia_externa,
            empresa=empresa,
            lugar=lugar,
            hora=hora,
            fecha_banco=fecha_banco,
        )

        movimiento_id = self._repo.crear(movimiento)
        logger.info(
            "Movimiento %s registrado: %s %s por %.2f",
            movimiento_id,
            movimiento.tipo,
            movimiento.descripcion or "sin descripción",
            movimiento.monto,
        )

        return movimiento_id

    def registrar_muchos(self, movimientos: list[Movimiento]) -> int:
        """Registra varios movimientos en una transacción, con las mismas reglas."""
        tipos = self._catalogos.tipos_de_cuentas()
        for movimiento in movimientos:
            _normalizar(movimiento, tipos)
            _validar(movimiento, tipos)

        return self._repo.crear_muchos(movimientos)

    def actualizar(self, movimiento_id: int, **campos: object) -> None:
        """
        Actualiza un movimiento existente.

        Recibe los mismos campos que `registrar`; los que no se pasen
        conservan su valor actual.
        """
        actual = self._repo.obtener(movimiento_id)
        if actual is None:
            raise MovimientoInvalidoError(f"No existe el movimiento {movimiento_id}.")

        datos: dict[str, object] = {
            "fecha": actual["fecha"].date(),
            "tipo": actual["tipo"],
            "monto": float(actual["monto"]),
            "categoria_id": int(actual["categoria_id"]),
            "cuenta_id": int(actual["cuenta_id"]),
            "subcategoria_id": _entero_o_nulo(actual["subcategoria_id"]),
            "cuenta_destino_id": _entero_o_nulo(actual["cuenta_destino_id"]),
            "medio_pago_id": _entero_o_nulo(actual["medio_pago_id"]),
            "descripcion": actual["descripcion"],
            "necesidad": actual["necesidad"],
            "naturaleza": actual["naturaleza"],
            "recurrente": bool(actual["recurrente"]),
            "planeado": bool(actual["planeado"]),
            "proyecto": actual["proyecto"],
            "etiquetas": actual["etiquetas"],
            "nota": actual["nota"],
            "estado": actual["estado"],
            "fecha_pago": _fecha_o_nulo(actual["fecha_pago"]),
            # Editar la descripción propia no debe borrar el original del
            # banco: son dos campos con dos propósitos.
            "descripcion_banco": actual["descripcion_banco"],
            "referencia_externa": actual["referencia_externa"],
            "empresa": actual["empresa"],
            "lugar": actual["lugar"],
            "hora": _hora_o_nulo(actual["hora"]),
            "fecha_banco": _fecha_o_nulo(actual["fecha_banco"]),
        }
        datos.update(campos)

        # Corregir la fecha arrastra la de pago y la del banco cuando iban
        # pegadas a ella. El saldo de la cuenta se calcula con la fecha de
        # pago: sin esto, mover un gasto del 3 al 23 lo cambiaba de día en
        # la lista pero lo dejaba restando el 3, y si había un saldo
        # verificado en medio el cambio no se veía en ningún total.
        fecha_vieja = actual["fecha"].date()
        fecha_nueva = _fecha_o_nulo(datos["fecha"])
        if fecha_nueva is not None and fecha_nueva != fecha_vieja:
            corrimiento = fecha_nueva - fecha_vieja
            pago_viejo = _fecha_o_nulo(actual["fecha_pago"])
            if (
                pago_viejo is not None
                and _fecha_o_nulo(datos["fecha_pago"]) == pago_viejo
                and abs((pago_viejo - fecha_vieja).days) <= DIAS_PAGO_PEGADO
            ):
                datos["fecha_pago"] = pago_viejo + corrimiento
            banco_viejo = _fecha_o_nulo(actual["fecha_banco"])
            capturado_a_mano = (
                not actual["descripcion_banco"] and not actual["referencia_externa"]
            )
            if (
                capturado_a_mano
                and banco_viejo is not None
                and _fecha_o_nulo(datos["fecha_banco"]) == banco_viejo
            ):
                datos["fecha_banco"] = banco_viejo + corrimiento

        # Cambiar de tipo o de cuenta cambia lo que tiene sentido llevar:
        # un gasto que pasa a traspaso pierde el «ya se pagó», y uno que
        # pasa a tarjeta queda pagado en el acto. Si quien llama no dijo
        # nada de la fecha de pago, se deja que la regla la decida.
        if "fecha_pago" not in campos and (
            campos.get("tipo", datos["tipo"]) != actual["tipo"]
            or campos.get("cuenta_id", datos["cuenta_id"]) != int(actual["cuenta_id"])
        ):
            datos["fecha_pago"] = datos["fecha_pago"] or datos["fecha"]

        self._repo.actualizar(movimiento_id, self._preparar(**datos))
        logger.info("Movimiento %s actualizado", movimiento_id)

    def duplicar(self, movimiento_id: int, nueva_fecha: date) -> int:
        """
        Copia un movimiento a otra fecha.

        Es el atajo para los gastos que se repiten cada mes sin cambiar.
        """
        actual = self._repo.obtener(movimiento_id)
        if actual is None:
            raise MovimientoInvalidoError(f"No existe el movimiento {movimiento_id}.")

        return self.registrar(
            fecha=nueva_fecha,
            tipo=actual["tipo"],
            monto=float(actual["monto"]),
            categoria_id=int(actual["categoria_id"]),
            cuenta_id=int(actual["cuenta_id"]),
            subcategoria_id=_entero_o_nulo(actual["subcategoria_id"]),
            cuenta_destino_id=_entero_o_nulo(actual["cuenta_destino_id"]),
            medio_pago_id=_entero_o_nulo(actual["medio_pago_id"]),
            descripcion=actual["descripcion"],
            necesidad=actual["necesidad"],
            naturaleza=actual["naturaleza"],
            recurrente=bool(actual["recurrente"]),
            planeado=bool(actual["planeado"]),
            proyecto=actual["proyecto"],
            etiquetas=actual["etiquetas"],
            nota=actual["nota"],
            estado=actual["estado"],
            empresa=actual["empresa"],
            lugar=actual["lugar"],
            # Lo pagado se copia pagado en su nueva fecha: el café de todos
            # los días sale de la cuenta el día que se toma. Antes la copia
            # nacía sin pagar y, desde débito, quedaba como adeudo que no
            # tocaba el saldo, así que no se veía en ningún total.
            fecha_pago=nueva_fecha if pd.notna(actual["fecha_pago"]) else None,
            # Y sin rastro del banco: la copia no salió de ningún estado
            # de cuenta, así que heredarlo la haría parecer importada.
        )

    def eliminar(self, movimiento_id: int) -> None:
        """Elimina un movimiento."""
        self._repo.eliminar(movimiento_id)
        logger.info("Movimiento %s eliminado", movimiento_id)

    def eliminar_muchos(self, movimiento_ids: list[int]) -> int:
        """Elimina varios movimientos y devuelve cuántos se borraron."""
        borrados = self._repo.eliminar_muchos(movimiento_ids)
        logger.info("%s movimientos eliminados", borrados)
        return borrados

    def confirmar(self, movimiento_id: int) -> None:
        """Marca como confirmado un movimiento pendiente."""
        self.actualizar(movimiento_id, estado=EstadoMovimiento.CONFIRMADO)

    def marcar_pagado(self, movimiento_id: int, fecha_pago: date | None = None) -> None:
        """
        Liquida un adeudo generado: fija la fecha en que salió el dinero.

        A partir de ese momento el movimiento pesa en la caja del periodo
        de pago, sin cambiar el periodo en que consumió presupuesto.
        """
        self._repo.marcar_pagado(movimiento_id, fecha_pago or date.today())
        logger.info("Movimiento %s marcado como pagado", movimiento_id)

    def marcar_por_pagar(self, movimiento_id: int) -> None:
        """
        Devuelve un gasto a devengado, si se marcó pagado por error.

        Raises
        ------
        MovimientoInvalidoError
            Si no es un gasto, o si se pagó con tarjeta de crédito: ahí
            el gasto ya está pagado y lo que se debe es la tarjeta.
        """
        actual = self._repo.obtener(movimiento_id)
        if actual is None:
            raise MovimientoInvalidoError(f"No existe el movimiento {movimiento_id}.")

        tipos = self._catalogos.tipos_de_cuentas()
        tipo_cuenta = tipos.get(int(actual["cuenta_id"]))
        if captura.pago_lo_decide_la_cuenta(actual["tipo"], tipo_cuenta):
            raise MovimientoInvalidoError(
                "Este movimiento no puede quedar pendiente de pago: sólo un "
                "gasto pagado desde efectivo, débito o ahorro puede deberse. "
                "Con tarjeta, lo que se debe es la tarjeta."
            )

        self._repo.marcar_pagado(movimiento_id, None)
        logger.info("Movimiento %s devuelto a por pagar", movimiento_id)

    # ── Reglas de captura ────────────────────────────────

    def _preparar(self, **datos: object) -> Movimiento:
        """
        Arma el movimiento, lo normaliza según su tipo y cuenta, y lo valida.

        Es el único camino de escritura: registrar y actualizar pasan por
        aquí, así que las reglas viven en un solo lugar.
        """
        tipos = self._catalogos.tipos_de_cuentas()
        movimiento = _construir(**datos)
        _normalizar(movimiento, tipos)
        _validar(movimiento, tipos)

        if movimiento.tipo == TipoMovimiento.GASTO and movimiento.medio_pago_id is None:
            movimiento.medio_pago_id = self._medio_por_defecto(
                tipos.get(movimiento.cuenta_id)
            )

        return movimiento

    def _medio_por_defecto(self, tipo_cuenta: str | None) -> int | None:
        """El medio de pago que la cuenta implica, si existe en el catálogo."""
        if tipo_cuenta is None:
            return None

        nombre = _MEDIO_POR_TIPO_DE_CUENTA.get(tipo_cuenta)
        if nombre is None:
            return None

        return self._catalogos.medio_pago_llamado(nombre)


# ═══════════════════════════════════════════════════════════
# Construcción y validación
# ═══════════════════════════════════════════════════════════


def _construir(**datos: object) -> Movimiento:
    """Arma un `Movimiento` desde datos sueltos y lo valida."""
    movimiento = Movimiento(
        fecha=datos["fecha"],  # type: ignore[arg-type]
        tipo=TipoMovimiento(datos["tipo"]),
        monto=float(datos["monto"]),  # type: ignore[arg-type]
        categoria_id=int(datos["categoria_id"]),  # type: ignore[arg-type]
        cuenta_id=int(datos["cuenta_id"]),  # type: ignore[arg-type]
        subcategoria_id=_entero_o_nulo(datos.get("subcategoria_id")),
        cuenta_destino_id=_entero_o_nulo(datos.get("cuenta_destino_id")),
        medio_pago_id=_entero_o_nulo(datos.get("medio_pago_id")),
        descripcion=str(datos.get("descripcion") or ""),
        necesidad=Necesidad(datos.get("necesidad") or Necesidad.ESENCIAL),
        naturaleza=Naturaleza(datos.get("naturaleza") or Naturaleza.VARIABLE),
        recurrente=bool(datos.get("recurrente", False)),
        planeado=bool(datos.get("planeado", True)),
        proyecto=str(datos.get("proyecto") or ""),
        etiquetas=str(datos.get("etiquetas") or ""),
        nota=str(datos.get("nota") or ""),
        estado=EstadoMovimiento(datos.get("estado") or EstadoMovimiento.CONFIRMADO),
        fecha_pago=_fecha_o_nulo(datos.get("fecha_pago")),
        descripcion_banco=str(datos.get("descripcion_banco") or ""),
        referencia_externa=str(datos.get("referencia_externa") or ""),
        empresa=str(datos.get("empresa") or ""),
        lugar=str(datos.get("lugar") or ""),
        hora=_hora_o_nulo(datos.get("hora")),
        fecha_banco=_fecha_o_nulo(datos.get("fecha_banco")),
    )

    return movimiento


def _normalizar(movimiento: Movimiento, tipos: dict[int, str]) -> None:
    """
    Deja el movimiento como su tipo y su cuenta mandan.

    - Sólo un gasto lleva necesidad, naturaleza, recurrente, planeado,
      empresa, lugar, hora y medio de pago; en lo demás vuelven a su valor
      neutro para que ningún reporte los cuente.
    - Un ingreso, un ahorro o un traspaso ocurren o no ocurren: quedan
      pagados en su fecha.
    - Un gasto con tarjeta de crédito lo paga la tarjeta en el acto.
    """
    if movimiento.tipo != TipoMovimiento.GASTO:
        movimiento.necesidad = Necesidad.ESENCIAL
        movimiento.naturaleza = Naturaleza.VARIABLE
        movimiento.recurrente = False
        movimiento.planeado = True
        movimiento.medio_pago_id = None
        movimiento.empresa = ""
        movimiento.lugar = ""
        movimiento.hora = None

    if not captura.con_destino(movimiento.tipo):
        movimiento.cuenta_destino_id = None

    tipo_cuenta = tipos.get(movimiento.cuenta_id)
    if captura.pago_lo_decide_la_cuenta(movimiento.tipo, tipo_cuenta):
        movimiento.fecha_pago = movimiento.fecha_pago or movimiento.fecha
        if movimiento.tipo != TipoMovimiento.GASTO:
            movimiento.fecha_pago = movimiento.fecha


def _validar(movimiento: Movimiento, tipos: dict[int, str]) -> None:
    """
    Comprueba las reglas de un movimiento ya normalizado.

    Raises
    ------
    MovimientoInvalidoError
        Con un mensaje dirigido al usuario, no al desarrollador.
    """
    if movimiento.monto <= 0:
        raise MovimientoInvalidoError(
            "El monto debe ser mayor que cero. Captúralo siempre en positivo: "
            "el tipo de movimiento define si suma o resta."
        )

    if movimiento.monto > MONTO_MAXIMO:
        raise MovimientoInvalidoError(
            f"El monto supera el máximo permitido ({MONTO_MAXIMO:,.0f}). "
            "Revisa si sobra algún cero."
        )

    if not movimiento.categoria_id:
        raise MovimientoInvalidoError("Selecciona una categoría.")

    if not movimiento.cuenta_id:
        raise MovimientoInvalidoError("Selecciona una cuenta.")

    if movimiento.cuenta_id not in tipos:
        raise MovimientoInvalidoError("La cuenta elegida no existe.")

    if not captura.con_destino(movimiento.tipo):
        return

    # Lo que mueve dinero entre cuentas propias necesita las dos: sin
    # destino, el libro de una cuenta pierde dinero que no se fue a
    # ningún lado.
    if movimiento.cuenta_destino_id is None:
        if movimiento.tipo == TipoMovimiento.TRANSFERENCIA:
            raise MovimientoInvalidoError(
                "Un traspaso necesita cuenta de destino. Si el dinero fue a "
                "alguien más, no es un traspaso: regístralo como gasto."
            )
        raise MovimientoInvalidoError(
            "Elige la cuenta de ahorro o inversión a la que entra el dinero. "
            "Si no existe, da de alta un apartado en Catálogos."
        )

    if movimiento.cuenta_destino_id == movimiento.cuenta_id:
        raise MovimientoInvalidoError(
            "El origen y el destino no pueden ser la misma cuenta."
        )

    tipo_destino = tipos.get(movimiento.cuenta_destino_id)
    if tipo_destino is None:
        raise MovimientoInvalidoError("La cuenta de destino no existe.")

    if (
        movimiento.tipo in (TipoMovimiento.AHORRO, TipoMovimiento.INVERSION)
        and not TipoCuenta(tipo_destino).guarda_ahorro
    ):
        raise MovimientoInvalidoError(
            "El destino de un ahorro o una inversión tiene que ser una cuenta "
            "de tipo Ahorro o Inversión. Si sólo mueves dinero entre cuentas, "
            "usa Transferencia."
        )


def _hora_o_nulo(valor: object) -> time | None:
    """Convierte «HH:MM» a `time`, cuidando nulos y valores ya convertidos."""
    if valor is None or (isinstance(valor, float) and pd.isna(valor)):
        return None
    if isinstance(valor, time):
        return valor
    texto = str(valor).strip()
    if not texto or texto == "None":
        return None
    try:
        return time.fromisoformat(texto)
    except ValueError:
        return None


def _fecha_o_nulo(valor: object) -> date | None:
    """Convierte a `date` cuidando los NaT que llegan desde pandas."""
    if valor is None or pd.isna(valor):
        return None
    # `pd.Timestamp` hereda de `datetime`, que hereda de `date`: sin
    # descartarlo primero se colaría con hora y se guardaría «…T00:00:00».
    if isinstance(valor, date) and not isinstance(valor, datetime):
        return valor
    return pd.Timestamp(valor).date()


def _entero_o_nulo(valor: object) -> int | None:
    """Convierte a int cuidando los nulos que llegan desde pandas."""
    if valor is None or pd.isna(valor):
        return None
    return int(valor)
