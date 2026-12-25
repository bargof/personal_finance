from __future__ import annotations

from datetime import date

from finanzas.data.database import connect

# ═══════════════════════════════════════════════════════════
# Plan de pagos: lo que el usuario decidió a mano sobre cada
# concepto del mes, y los ajustes sueltos de la vista.
# ═══════════════════════════════════════════════════════════


#: El deseo del que salió una compra planeada, por su clave en el plan.
_DESEO_DE_LA_CLAVE = (
    "SELECT deseo_id FROM plan_gastos "
    "WHERE deseo_id IS NOT NULL AND 'planeado:' || id = ?"
)


class PlanRepository:
    """Lectura y escritura del plan de pagos."""

    def __init__(self, db_path: str | None = None) -> None:
        self._db_path = db_path

    def ajustes(self, mes: date) -> dict[str, tuple[str, float | None]]:
        """Devuelve {clave: (decisión, monto)} de lo decidido a mano en el mes."""
        with connect(self._db_path) as conexion:
            filas = conexion.execute(
                "SELECT clave, decision, monto FROM plan_pagos WHERE mes = ?",
                (_mes(mes),),
            ).fetchall()

        return {fila["clave"]: (fila["decision"], fila["monto"]) for fila in filas}

    def claves_pagadas(self) -> set[str]:
        """
        Las claves que se marcaron como ya pagadas, en cualquier mes.

        También lo que se registró desde el plan —compras y cargos fijos— y
        las compras de un deseo que ya se compró, aunque se haya marcado en
        la lista de deseos y no en el plan.
        """
        with connect(self._db_path) as conexion:
            filas = conexion.execute(
                """
                SELECT clave FROM plan_pagos WHERE decision = 'pagado'
                UNION
                SELECT clave FROM plan_registros
                UNION
                SELECT 'planeado:' || id FROM plan_gastos
                 WHERE movimiento_id IS NOT NULL
                UNION
                SELECT 'planeado:' || g.id
                  FROM plan_gastos g JOIN deseos d ON d.id = g.deseo_id
                 WHERE d.comprado_en IS NOT NULL
                """
            ).fetchall()
        return {fila["clave"] for fila in filas}

    def bases(self, mes: date) -> dict[str, float]:
        """
        Lo que se debía de cada concepto al decidir pagar una parte en el mes.

        Sólo las decisiones que lo guardaron: las tomadas en el mes en curso.
        """
        with connect(self._db_path) as conexion:
            filas = conexion.execute(
                "SELECT clave, base FROM plan_pagos WHERE mes = ? AND base IS NOT NULL",
                (_mes(mes),),
            ).fetchall()

        return {fila["clave"]: float(fila["base"]) for fila in filas}

    def guardar_ajuste(
        self,
        mes: date,
        clave: str,
        decision: str,
        monto: float | None,
        base: float | None = None,
    ) -> None:
        """Crea o reemplaza la decisión sobre un concepto del mes."""
        with connect(self._db_path) as conexion:
            conexion.execute(
                """
                INSERT INTO plan_pagos (mes, clave, decision, monto, base)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(mes, clave) DO UPDATE SET
                    decision = excluded.decision,
                    monto = excluded.monto,
                    base = excluded.base
                """,
                (_mes(mes), clave, decision, monto, base),
            )
            if decision == "pagado":
                conexion.execute(
                    f"""
                    UPDATE deseos SET comprado_en = ?
                     WHERE comprado_en IS NULL AND id IN ({_DESEO_DE_LA_CLAVE})
                    """,
                    (date.today().isoformat(), clave),
                )

    def quitar_ajuste(self, mes: date, clave: str) -> None:
        """Devuelve un concepto a lo que sugiera el plan."""
        with connect(self._db_path) as conexion:
            conexion.execute(
                "DELETE FROM plan_pagos WHERE mes = ? AND clave = ?", (_mes(mes), clave)
            )

    def quitar_pagado(self, clave: str) -> None:
        """
        Quita la marca de pagado de un concepto, en el mes que la tenga.

        Un cargo marcado como pagado vale en todos los meses (ver
        `claves_pagadas`), así que desmarcarlo sólo en el mes que se ve lo
        dejaría marcado por el otro. Si era la compra de un deseo, el deseo
        vuelve a su lista.
        """
        with connect(self._db_path) as conexion:
            conexion.execute(
                "DELETE FROM plan_pagos WHERE clave = ? AND decision = 'pagado'",
                (clave,),
            )
            conexion.execute(
                f"""
                UPDATE deseos SET comprado_en = NULL
                 WHERE id IN ({_DESEO_DE_LA_CLAVE})
                """,
                (clave,),
            )

    def quitar_ajustes(self, mes: date) -> None:
        """Olvida todo lo decidido a mano en el mes."""
        with connect(self._db_path) as conexion:
            conexion.execute(
                """
                UPDATE deseos SET comprado_en = NULL
                 WHERE id IN (
                     SELECT g.deseo_id FROM plan_gastos g
                       JOIN plan_pagos p ON p.clave = 'planeado:' || g.id
                      WHERE p.mes = ? AND p.decision = 'pagado'
                        AND g.movimiento_id IS NULL
                 )
                """,
                (_mes(mes),),
            )
            conexion.execute("DELETE FROM plan_pagos WHERE mes = ?", (_mes(mes),))

    def retiros(self) -> dict[tuple[str, int], float]:
        """Todos los retiros simulados: {(«AAAA-MM», cuenta_id): monto}."""
        with connect(self._db_path) as conexion:
            filas = conexion.execute(
                "SELECT mes, cuenta_id, monto FROM plan_retiros"
            ).fetchall()
        return {(f["mes"], int(f["cuenta_id"])): float(f["monto"]) for f in filas}

    def guardar_retiro(self, mes: date, cuenta_id: int, monto: float) -> None:
        """Fija el retiro simulado de un mes; cero lo quita."""
        with connect(self._db_path) as conexion:
            if monto <= 0:
                conexion.execute(
                    "DELETE FROM plan_retiros WHERE mes = ? AND cuenta_id = ?",
                    (_mes(mes), cuenta_id),
                )
                return
            conexion.execute(
                """
                INSERT INTO plan_retiros (mes, cuenta_id, monto) VALUES (?, ?, ?)
                ON CONFLICT(mes, cuenta_id) DO UPDATE SET monto = excluded.monto
                """,
                (_mes(mes), cuenta_id, float(monto)),
            )

    def simulados(self) -> list[dict[str, object]]:
        """Los ingresos y aportaciones simulados, en el orden en que se dieron."""
        with connect(self._db_path) as conexion:
            filas = conexion.execute(
                "SELECT id, tipo, concepto, monto, dia, mes, cuenta_id "
                "FROM plan_simulados ORDER BY id"
            ).fetchall()
        return [dict(fila) for fila in filas]

    def crear_simulado(
        self,
        tipo: str,
        concepto: str,
        monto: float,
        dia: int,
        mes: date | None,
        cuenta_id: int | None,
    ) -> int:
        """Da de alta un ingreso o una aportación simulados."""
        with connect(self._db_path) as conexion:
            cursor = conexion.execute(
                """
                INSERT INTO plan_simulados (tipo, concepto, monto, dia, mes, cuenta_id)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (tipo, concepto, monto, dia, _mes(mes) if mes else None, cuenta_id),
            )
            return int(cursor.lastrowid)

    def eliminar_simulado(self, simulado_id: int) -> None:
        """Quita un ingreso o una aportación simulados."""
        with connect(self._db_path) as conexion:
            conexion.execute("DELETE FROM plan_simulados WHERE id = ?", (simulado_id,))

    def gastos(self) -> list[dict[str, object]]:
        """
        Los gastos planeados, por mes y por el día en que se piensan hacer.

        Cada uno trae la cuenta con que se va a pagar —y su ciclo, si es
        tarjeta— y de qué deseo, proyecto o lista salió.
        """
        with connect(self._db_path) as conexion:
            filas = conexion.execute(
                """
                SELECT g.id, g.mes, g.concepto, g.monto, g.fecha,
                       g.cuenta_id, c.nombre AS cuenta, c.tipo AS tipo_cuenta,
                       c.dia_corte, c.dia_pago,
                       g.deseo_id, COALESCE(d.proyecto, '') AS proyecto,
                       d.categoria_id,
                       g.lista_id, l.nombre AS lista, g.movimiento_id
                  FROM plan_gastos g
                  LEFT JOIN cuentas c ON c.id = g.cuenta_id
                  LEFT JOIN deseos d ON d.id = g.deseo_id
                  LEFT JOIN listas_super l ON l.id = g.lista_id
                 ORDER BY g.mes, COALESCE(g.fecha, ''), g.id
                """
            ).fetchall()
        return [dict(fila) for fila in filas]

    def crear_gasto(
        self,
        mes: date,
        concepto: str,
        monto: float,
        fecha: date | None = None,
        cuenta_id: int | None = None,
        deseo_id: int | None = None,
        lista_id: int | None = None,
    ) -> int:
        """Planea un gasto en un mes."""
        with connect(self._db_path) as conexion:
            cursor = conexion.execute(
                """
                INSERT INTO plan_gastos
                    (mes, concepto, monto, fecha, cuenta_id, deseo_id, lista_id)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    _mes(mes),
                    concepto,
                    monto,
                    fecha.isoformat() if fecha else None,
                    cuenta_id,
                    deseo_id,
                    lista_id,
                ),
            )
            return int(cursor.lastrowid)

    def actualizar_gasto(
        self,
        gasto_id: int,
        mes: date,
        concepto: str,
        monto: float,
        fecha: date | None,
        cuenta_id: int | None,
    ) -> bool:
        """Cambia un gasto planeado; False si ya no existe."""
        with connect(self._db_path) as conexion:
            cursor = conexion.execute(
                """
                UPDATE plan_gastos
                   SET mes = ?, concepto = ?, monto = ?, fecha = ?, cuenta_id = ?
                 WHERE id = ?
                """,
                (
                    _mes(mes),
                    concepto,
                    monto,
                    fecha.isoformat() if fecha else None,
                    cuenta_id,
                    gasto_id,
                ),
            )
            return cursor.rowcount > 0

    def enlazar_compra(
        self,
        gasto_id: int,
        movimiento_id: int,
        fecha: date,
        monto: float,
        cuenta_id: int,
    ) -> None:
        """
        Liga un gasto planeado al movimiento con que se registró.

        Queda como de verdad fue —qué día, cuánto y con qué—, lo que se
        había decidido sobre él deja de contar y, si era un deseo, sale de
        su lista.
        """
        with connect(self._db_path) as conexion:
            conexion.execute(
                """
                UPDATE plan_gastos
                   SET movimiento_id = ?, mes = ?, fecha = ?, monto = ?,
                       cuenta_id = ?
                 WHERE id = ?
                """,
                (
                    movimiento_id,
                    _mes(fecha),
                    fecha.isoformat(),
                    monto,
                    cuenta_id,
                    gasto_id,
                ),
            )
            conexion.execute(
                "DELETE FROM plan_pagos WHERE clave = ?", (f"planeado:{gasto_id}",)
            )
            conexion.execute(
                """
                UPDATE deseos SET comprado_en = ?
                 WHERE id = (SELECT deseo_id FROM plan_gastos WHERE id = ?)
                """,
                (fecha.isoformat(), gasto_id),
            )

    def cargos_registrados(self) -> dict[str, tuple[int, date]]:
        """Los cargos fijos registrados desde el plan: {clave: (id, fecha)}."""
        with connect(self._db_path) as conexion:
            filas = conexion.execute(
                """
                SELECT r.clave, m.id, m.fecha
                  FROM plan_registros r JOIN movimientos m ON m.id = r.movimiento_id
                """
            ).fetchall()
        return {
            f["clave"]: (int(f["id"]), date.fromisoformat(f["fecha"][:10]))
            for f in filas
        }

    def enlazar_cargo(self, clave: str, movimiento_id: int) -> None:
        """Liga un cargo fijo al movimiento con que se registró."""
        with connect(self._db_path) as conexion:
            conexion.execute(
                "INSERT OR REPLACE INTO plan_registros (clave, movimiento_id) "
                "VALUES (?, ?)",
                (clave, movimiento_id),
            )
            conexion.execute("DELETE FROM plan_pagos WHERE clave = ?", (clave,))

    def eliminar_gasto(self, gasto_id: int) -> None:
        """Quita un gasto planeado."""
        with connect(self._db_path) as conexion:
            conexion.execute("DELETE FROM plan_gastos WHERE id = ?", (gasto_id,))

    def valor(self, clave: str) -> str | None:
        """Lee un valor suelto de `configuracion`, o None si no está."""
        with connect(self._db_path) as conexion:
            fila = conexion.execute(
                "SELECT valor FROM configuracion WHERE clave = ?", (clave,)
            ).fetchone()
        return None if fila is None else fila["valor"]

    def guardar_valor(self, clave: str, valor: str, descripcion: str = "") -> None:
        """Guarda un valor suelto en `configuracion`."""
        with connect(self._db_path) as conexion:
            conexion.execute(
                """
                INSERT INTO configuracion (clave, valor, descripcion)
                VALUES (?, ?, ?)
                ON CONFLICT(clave) DO UPDATE SET valor = excluded.valor
                """,
                (clave, valor, descripcion),
            )


def _mes(mes: date) -> str:
    return f"{mes.year:04d}-{mes.month:02d}"
