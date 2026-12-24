from __future__ import annotations

from finanzas.application.app import main

# ═══════════════════════════════════════════════════════════
# La barra de actividad
#
# Agrupa las doce páginas en siete entradas. Lo que importa
# fijar es que ninguna página se quede fuera —sin entrada no
# hay cómo llegar a ella— y que ninguna aparezca dos veces.
# ═══════════════════════════════════════════════════════════


def _archivos() -> list[str]:
    return [archivo for s in main.SECCIONES for archivo, _, _ in s.paginas]


def test_cada_pagina_tiene_su_entrada_y_solo_una():
    """
    Todas las páginas del directorio se alcanzan, una vez cada una.

    Las que van dentro de otra no tienen entrada propia: se llega a ellas
    por la página que las trae.
    """
    en_disco = {p.name for p in main.PAGINAS_DIR.glob("*.py")} | {"streamlit_app.py"}

    assert sorted([*_archivos(), *main.INCRUSTADAS]) == sorted(en_disco)
    assert not set(_archivos()) & main.INCRUSTADAS


def test_registrar_junta_la_captura_y_explorar_va_aparte():
    """
    Capturar a mano e importar son la misma tarea y van en una pestaña.

    Explorar y corregir lo registrado es otra, y tiene la suya.
    """
    registrar = next(s for s in main.SECCIONES if s.titulo == "Registrar")

    assert [t for _, t, _ in registrar.paginas] == ["Registrar", "Explorar"]
    assert "importar.py" in main.INCRUSTADAS


def test_el_plan_es_lo_primero_de_pagos():
    """Al entrar a Pagos se ve el plan; lo que se configura va en la otra."""
    pagos = next(s for s in main.SECCIONES if s.titulo == "Pagos")

    assert [t for _, t, _ in pagos.paginas] == ["El plan", "Fijos y deudas"]
    assert "suscripciones.py" in main.INCRUSTADAS


def test_los_ajustes_van_al_pie_y_son_los_unicos():
    """Sólo los ajustes se separan del resto, al pie de la barra."""
    assert [s.titulo for s in main.SECCIONES if s.abajo] == ["Ajustes"]


def test_la_barra_es_corta():
    """Siete entradas como mucho: si crece, algo se debe agrupar."""
    assert len(main.SECCIONES) <= 7
    assert len({s.icono for s in main.SECCIONES}) == len(main.SECCIONES)
