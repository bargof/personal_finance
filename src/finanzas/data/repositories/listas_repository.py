from __future__ import annotations

from typing import Any

from finanzas.data.database import connect

# ═══════════════════════════════════════════════════════════
# Listas del súper
#
# Plantillas con sus artículos. Se guardan enteras: quien edita
# una lista la tiene completa a la vista, y reemplazar todos sus
# artículos en una transacción evita que quede a medias.
# ═══════════════════════════════════════════════════════════

Articulo = tuple[str, float, float]


class ListasRepository:
    """Acceso a las listas del súper y a sus artículos."""

    def __init__(self, db_path: str | None = None) -> None:
        self._db_path = db_path

    def listar(self) -> list[dict[str, Any]]:
        """Las listas por nombre, cada una con sus artículos en orden."""
        with connect(self._db_path) as conexion:
            listas = {
                int(fila["id"]): dict(fila) | {"articulos": []}
                for fila in conexion.execute(
                    "SELECT id, nombre FROM listas_super ORDER BY nombre"
                )
            }
            for fila in conexion.execute(
                """
                SELECT id, lista_id, nombre, cantidad, precio
                  FROM lista_super_articulos ORDER BY lista_id, orden, id
                """
            ):
                articulo = dict(fila)
                listas[articulo.pop("lista_id")]["articulos"].append(articulo)
        return list(listas.values())

    def guardar(
        self, nombre: str, articulos: list[Articulo], lista_id: int | None = None
    ) -> int | None:
        """Crea o reemplaza una lista; None si la que se cambia ya no existe."""
        with connect(self._db_path) as conexion:
            if lista_id is None:
                cursor = conexion.execute(
                    "INSERT INTO listas_super (nombre) VALUES (?)", (nombre,)
                )
                lista_id = int(cursor.lastrowid)
            else:
                cursor = conexion.execute(
                    "UPDATE listas_super SET nombre = ? WHERE id = ?",
                    (nombre, lista_id),
                )
                if not cursor.rowcount:
                    return None
                conexion.execute(
                    "DELETE FROM lista_super_articulos WHERE lista_id = ?", (lista_id,)
                )
            conexion.executemany(
                """
                INSERT INTO lista_super_articulos
                    (lista_id, nombre, cantidad, precio, orden)
                VALUES (?, ?, ?, ?, ?)
                """,
                [(lista_id, *articulo, i) for i, articulo in enumerate(articulos)],
            )
            return lista_id

    def eliminar(self, lista_id: int) -> None:
        """Borra una lista; lo que ya se planeó con ella se queda en el plan."""
        with connect(self._db_path) as conexion:
            conexion.execute("DELETE FROM listas_super WHERE id = ?", (lista_id,))
