from __future__ import annotations

import re

import pytest

from finanzas.application.app import theme

# ═══════════════════════════════════════════════════════════
# Tema «Editor»
#
# El CSS se arma sustituyendo marcadores por los colores del
# tema activo. Si un marcador se queda sin sustituir, la regla
# sale con basura y el navegador la descarta sin avisar: no se
# rompe nada, sólo deja de verse. De ahí que valga fijarlo.
# ═══════════════════════════════════════════════════════════


@pytest.mark.parametrize("paleta", [theme.OSCURA, theme.CLARA])
def test_no_queda_ningun_marcador_sin_sustituir(paleta):
    """Cada marcador del CSS tiene su valor en la sustitución."""
    assert "@@" not in theme._hoja_de_estilos(paleta)


def test_los_marcadores_con_opacidad_llevan_dos_cifras():
    """
    «TINTA_12» no debe poder confundirse con «TINTA_1».

    Con opacidades de una cifra, sustituir «@@TINTA_1@@» dentro de
    «@@TINTA_12@@» dejaría basura; con dos cifras fijas no hay prefijo
    común.
    """
    usados = re.findall(r"@@[A-Z]+_(\d+)@@", theme._ESTILOS)

    assert usados, "el CSS no usa opacidades"
    assert all(len(cifras) == 2 for cifras in usados)


def test_el_editor_y_los_paneles_usan_su_color():
    """El fondo es el del editor y la barra, el de los paneles laterales."""
    hoja = theme._hoja_de_estilos(theme.OSCURA)

    assert theme.OSCURA.papel in hoja
    assert theme.OSCURA.hoja in hoja


def test_la_barra_no_se_abre_con_el_cursor():
    """
    Cerrada mide lo de un icono y no cambia al pasar el cursor.

    El nombre de cada icono lo da el globo del navegador; abrirla encima
    del contenido con el cursor tapaba la página cada vez que se pasaba
    por el borde.
    """
    hoja = theme._hoja_de_estilos(theme.OSCURA)

    assert f"max-width: {theme.RIEL} !important" in hoja
    assert '[data-testid="stSidebar"]:hover' not in hoja


def test_la_barra_se_extiende_con_el_boton_y_lo_recuerda():
    """
    Extendida, la barra crece por una clase del documento, no por el cursor.

    La clase la pone y la guarda el script de la barra, así que sobrevive a
    los reruns —Streamlit no toca la raíz— y a recargar la página.
    """
    hoja = theme._hoja_de_estilos(theme.OSCURA)

    assert "html.riel-abierto" in hoja
    assert f"max-width: {theme.RIEL_ABIERTO} !important" in hoja
    assert "localStorage" in theme._RIEL_JS
    assert "riel-abierto" in theme._RIEL_JS


def test_cada_icono_lleva_el_globo_del_navegador():
    """El nombre sale del atributo `title` y sólo de la etiqueta, sin el icono."""
    assert "setAttribute('title'" in theme._RIEL_JS
    assert "querySelector('p')" in theme._RIEL_JS


def test_la_barra_de_estado_dice_donde_estas():
    """Sección y página, sin repetir cuando son la misma."""
    from streamlit.testing.v1 import AppTest

    def pagina():
        import datetime as dt

        from finanzas.application.app.theme import barra_de_estado

        barra_de_estado("Registrar", "Importar", dt.date(2026, 12, 21))
        barra_de_estado("Inicio", "Inicio", dt.date(2026, 12, 21))

    prueba = AppTest.from_function(pagina).run()
    textos = [h.proto.body for h in prueba.get("html")]

    assert any("Registrar › Importar" in t and "21 dic 2026" in t for t in textos)
    assert any(">Inicio<" in t and "›" not in t for t in textos)


def test_el_color_se_traduce_a_rgba():
    """Las reglas finas necesitan opacidad, y un hexadecimal no la tiene."""
    assert theme._con_alfa("#8ad4bf", 45) == "rgba(138, 212, 191, 0.45)"
    assert theme._con_alfa("#8ad4bf", 100) == "rgba(138, 212, 191, 1.00)"


def test_cada_tema_trae_su_acento():
    """Las dos paletas definen el acento; ninguna hereda el de la otra."""
    assert theme.OSCURA.acento != theme.CLARA.acento
    for paleta in (theme.OSCURA, theme.CLARA):
        assert re.fullmatch(r"#[0-9a-f]{6}", paleta.acento)


def test_la_paleta_por_defecto_es_la_oscura():
    """
    Sin tema configurado, se asume el tablero de noche.

    Es lo que ocurre en las pruebas, y el tema arranca en oscuro:
    equivocarse hacia el claro daría un destello blanco.
    """
    assert theme.paleta() is theme.OSCURA


def test_la_paleta_sigue_al_tema_configurado(monkeypatch):
    """
    Manda `theme.base`, no la preferencia del navegador.

    `st.context.theme` dice «light» en un equipo en modo claro aunque
    Streamlit esté pintando el tema oscuro; con eso las tarjetas salían
    blancas sobre el fondo de noche.
    """
    monkeypatch.setattr(
        theme.st, "get_option", lambda clave: "light" if clave == "theme.base" else None
    )

    assert theme.paleta() is theme.CLARA


def _contraste(uno: str, otro: str) -> float:
    def luminancia(color: str) -> float:
        crudo = color.lstrip("#")
        canales = [int(crudo[i : i + 2], 16) / 255 for i in (0, 2, 4)]
        lineal = [
            canal / 12.92 if canal <= 0.03928 else ((canal + 0.055) / 1.055) ** 2.4
            for canal in canales
        ]
        return 0.2126 * lineal[0] + 0.7152 * lineal[1] + 0.0722 * lineal[2]

    claro, oscuro = sorted((luminancia(uno), luminancia(otro)), reverse=True)
    return (claro + 0.05) / (oscuro + 0.05)


@pytest.mark.parametrize("paleta", [theme.OSCURA, theme.CLARA])
def test_el_acento_contrasta_contra_su_papel(paleta):
    """
    El acento marca lo accionable y lo que pide atención: tiene que leerse.

    Se exige el mínimo de WCAG para componentes de interfaz (3:1), que es
    lo que aplica a un borde o al relleno de un botón.
    """
    assert _contraste(paleta.acento, paleta.papel) >= 3.0


@pytest.mark.parametrize("paleta", [theme.OSCURA, theme.CLARA])
def test_la_tinta_se_lee_sobre_el_papel(paleta):
    """El texto pide más: 7:1, el nivel AAA de WCAG para texto normal."""
    assert _contraste(paleta.tinta, paleta.papel) >= 7.0


def test_el_libro_escapa_los_nombres():
    """Un nombre de cuenta con «<» no rompe el HTML del libro."""
    html = theme.libro("Tienes", [theme.Renglon("A<b>", "$1")], "$1")

    assert "A&lt;b&gt;" in html
    assert "<b>" not in html


@pytest.mark.parametrize("paleta", [theme.OSCURA, theme.CLARA])
def test_la_hoja_no_lleva_etiquetas_dentro(paleta):
    """
    Un «<» dentro del <style> hace que `st.html` descarte la hoja entera.

    El sanitizador lo toma por marcado escondido y borra el elemento sin
    avisar: la app se queda con el tema de Streamlit pelón.
    """
    cuerpo = theme._hoja_de_estilos(paleta).strip()
    cuerpo = cuerpo.removeprefix("<style>").removesuffix("</style>")

    assert "<" not in cuerpo
