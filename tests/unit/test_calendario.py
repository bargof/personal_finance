from __future__ import annotations

from datetime import date

import pytest

from finanzas.domain.calendario import proximo_cobro

HOY = date(2026, 12, 23)


@pytest.mark.parametrize(
    ("referencia", "frecuencia", "esperado"),
    [
        (date(2026, 10, 6), "Mensual", date(2027, 1, 6)),
        (date(2026, 9, 30), "Mensual", date(2026, 12, 30)),
        (date(2026, 9, 8), "Anual", date(2027, 9, 8)),
        (date(2026, 10, 5), "Trimestral", date(2027, 1, 5)),
        (HOY, "Mensual", HOY),
        (date(2027, 3, 1), "Mensual", date(2027, 3, 1)),
    ],
)
def test_proximo_cobro(referencia: date, frecuencia: str, esperado: date) -> None:
    assert proximo_cobro(referencia, frecuencia, HOY) == esperado


def test_un_cargo_del_31_se_ajusta_al_mes_corto() -> None:
    cobro = proximo_cobro(date(2026, 12, 31), "Mensual", date(2027, 2, 10))
    assert cobro == date(2027, 2, 28)
