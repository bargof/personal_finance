from __future__ import annotations

from datetime import date

import pandas as pd

from finanzas.data.database import connect
from finanzas.domain.entities import Deseo

# ═══════════════════════════════════════════════════════════
# Lista de deseos
#
# Lo que se quiere comprar y todavía no. Nada de esto toca el
# gasto: un deseo no es un movimiento hasta que se compra.
# ═══════════════════════════════════════════════════════════

_CAMPOS = (
    "nombre",
    "costo",
    "categoria_id",
    "prioridad",
    "enlace",
    "notas",
    "comprado_en",
    "proyecto",
)


class DeseosRepository:
    """Acceso a la lista de deseos y a los saldos con que se comparan."""

    def __init__(self, db_path: str | None = None) -> None:
        self._db_path = db_path

    def listar(
        self, incluir_comprados: bool = False, proyecto: str | None = ""
    ) -> pd.DataFrame:
        """
        Devuelve los deseos, por prioridad y luego por costo.

        Por defecto sólo los sueltos, que son la lista de deseos. Con
        `proyecto`, las cosas por comprar de ese proyecto; con None, todos.
        """
        condiciones, parametros = [], []
        if not incluir_comprados:
            condiciones.append("comprado = 0")
        if proyecto is not None:
            condiciones.append("proyecto = ?")
            parametros.append(proyecto.strip())
        filtro = f"WHERE {' AND '.join(condiciones)}" if condiciones else ""
        with connect(self._db_path) as conexion:
            df = pd.read_sql_query(
                f"""
                SELECT * FROM v_deseos {filtro}
                 ORDER BY CASE prioridad
                              WHEN 'Alta' THEN 0
                              WHEN 'Media' THEN 1
                              ELSE 2
                          END, costo
                """,
                conexion,
                params=parametros,
            )

        if df.empty:
            return df

        for columna in ("comprado_en", "planeado_para"):
            df[columna] = pd.to_datetime(df[columna], errors="coerce")
        df["comprado"] = df["comprado"].astype(bool)

        return df

    def saldos_por_cuenta(self) -> pd.DataFrame:
        """
        Devuelve el saldo disponible hoy en cada cuenta de activo.

        Se deduce de los movimientos, igual que en Patrimonio: una tarjeta
        no entra porque su saldo es deuda, y una cuenta con saldo en
        contra tampoco, porque no hay con qué comprar.
        """
        from finanzas.data.repositories.patrimonio_repository import (
            PatrimonioRepository,
        )

        saldos = PatrimonioRepository(self._db_path).saldos_a(date.today())
        if saldos.empty:
            return saldos

        disponibles = saldos[(saldos["lado"] == "Activo") & (saldos["saldo"] > 0)]
        return disponibles.sort_values("saldo", ascending=False).reset_index(drop=True)

    def crear(self, deseo: Deseo) -> int:
        """Agrega un deseo a la lista y devuelve su id."""
        columnas = ", ".join(_CAMPOS)
        marcadores = ", ".join("?" for _ in _CAMPOS)

        with connect(self._db_path) as conexion:
            cursor = conexion.execute(
                f"INSERT INTO deseos ({columnas}) VALUES ({marcadores})",
                _a_valores(deseo),
            )
            return int(cursor.lastrowid)

    def actualizar(self, deseo_id: int, deseo: Deseo) -> None:
        """Reemplaza los datos de un deseo."""
        asignaciones = ", ".join(f"{campo} = ?" for campo in _CAMPOS)

        with connect(self._db_path) as conexion:
            conexion.execute(
                f"UPDATE deseos SET {asignaciones} WHERE id = ?",
                [*_a_valores(deseo), deseo_id],
            )

    def marcar_comprado(self, deseo_id: int, cuando: date | None = None) -> None:
        """
        Saca un deseo de la lista sin borrarlo.

        Conservarlo permite ver después qué se quiso y qué se terminó
        comprando, que es la mitad de para qué sirve la lista.
        """
        with connect(self._db_path) as conexion:
            conexion.execute(
                "UPDATE deseos SET comprado_en = ? WHERE id = ?",
                ((cuando or date.today()).isoformat(), deseo_id),
            )

    def devolver_a_la_lista(self, deseo_id: int) -> None:
        """
        Deshace la compra de un deseo.

        Si se había tachado desde el plan, ahí también vuelve a pendiente:
        las dos listas hablan de la misma compra.
        """
        with connect(self._db_path) as conexion:
            conexion.execute(
                "UPDATE deseos SET comprado_en = NULL WHERE id = ?", (deseo_id,)
            )
            conexion.execute(
                """
                DELETE FROM plan_pagos
                 WHERE decision = 'pagado'
                   AND clave IN (SELECT 'planeado:' || id FROM plan_gastos
                                  WHERE deseo_id = ?)
                """,
                (deseo_id,),
            )

    def eliminar(self, deseo_id: int) -> None:
        """Borra un deseo de la lista."""
        with connect(self._db_path) as conexion:
            conexion.execute("DELETE FROM deseos WHERE id = ?", (deseo_id,))


def _a_valores(deseo: Deseo) -> list[object]:
    """Aplana un deseo al orden de columnas de `_CAMPOS`."""
    return [
        deseo.nombre.strip(),
        float(deseo.costo),
        deseo.categoria_id,
        str(deseo.prioridad),
        deseo.enlace.strip(),
        deseo.notas.strip(),
        deseo.comprado_en.isoformat() if deseo.comprado_en else None,
        deseo.proyecto.strip(),
    ]
