from __future__ import annotations

import html
import json
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date

import streamlit as st
import streamlit.components.v1 as components

# ═══════════════════════════════════════════════════════════
# Tema de la aplicación: «Editor»
#
# El modo oscuro de un editor de código: grises neutros, una
# barra de actividad de iconos a la izquierda que se abre al
# pasar el cursor, pestañas arriba del contenido y una barra de
# estado al pie. Un solo color de acento —el azul— para lo que
# se puede tocar y para dónde estás; los demás colores son de
# estado y sólo aparecen cuando dicen algo.
#
# El color de la interfaz vive en `.streamlit/config.toml`; aquí
# está lo que Streamlit no resuelve solo: los colores que el
# código pasa a los gráficos —que no heredan el tema— y la
# estructura de la barra, las pestañas y los paneles.
# ═══════════════════════════════════════════════════════════


@dataclass(frozen=True, slots=True)
class Paleta:
    """Colores que el código necesita nombrar, por tema."""

    #: Acento: lo accionable y dónde estás. `acento_luz` es su versión
    #: para texto y enlaces, que necesita más luz que un relleno.
    acento: str
    acento_luz: str

    #: Series categóricas, en orden fijo: el color sigue a la serie,
    #: nunca a su tamaño ni a su posición en el ranking.
    serie_1: str
    serie_2: str
    serie_3: str

    #: Trazo de los ejes y de la retícula de los gráficos.
    eje: str
    reticula: str
    texto_tenue: str

    #: Colores de estado; nunca se reutilizan como color de serie.
    exito: str
    atencion: str
    error: str
    neutro: str
    ajuste: str

    #: El editor (fondo), los paneles laterales, el texto y las líneas.
    papel: str
    hoja: str
    tinta: str
    regla: str


OSCURA = Paleta(
    acento="#0078d4",
    acento_luz="#4daafc",
    serie_1="#3794ff",
    serie_2="#d18616",
    serie_3="#4ec9b0",
    eje="#3c3c3c",
    reticula="#2b2b2b",
    texto_tenue="#9d9d9d",
    exito="#89d185",
    atencion="#cca700",
    error="#f85149",
    neutro="#858585",
    ajuste="#3794ff",
    papel="#1f1f1f",
    hoja="#181818",
    tinta="#d4d4d4",
    regla="#2b2b2b",
)

CLARA = Paleta(
    acento="#005fb8",
    acento_luz="#005fb8",
    serie_1="#005fb8",
    serie_2="#b5650a",
    serie_3="#0f7b6c",
    eje="#d4d4d4",
    reticula="#ececec",
    texto_tenue="#6e6e6e",
    exito="#388a34",
    atencion="#b58900",
    error="#cd3131",
    neutro="#8a8a8a",
    ajuste="#005fb8",
    papel="#ffffff",
    hoja="#f8f8f8",
    tinta="#3b3b3b",
    regla="#e5e5e5",
)


def paleta() -> Paleta:
    """
    Devuelve la paleta del tema configurado.

    Sigue a `theme.base` de `config.toml` y no a `st.context.theme`, que
    reporta la preferencia del sistema del navegador y no el tema que
    Streamlit está pintando: en un equipo en modo claro diría «light»
    sobre la app oscura. Sin configuración, la oscura.
    """
    try:
        base = st.get_option("theme.base")
    except Exception:
        return OSCURA

    return CLARA if base == "light" else OSCURA


# ═══════════════════════════════════════════════════════════
# Estilos
#
# Los colores se sustituyen desde la paleta en vez de leerse de
# variables CSS, para no depender de qué nombres publique
# Streamlit por dentro, que cambian entre versiones. Los
# marcadores son `@@NOMBRE@@`, y `@@NOMBRE_NN@@` con la opacidad
# en dos cifras; no llaves, que chocarían con las del CSS.
#
# Ojo: nada de «<» dentro del <style>. El sanitizador de `st.html`
# lo toma por marcado escondido y descarta la hoja entera, sin avisar.
#
# Las claves de los contenedores (`st-key-…`) las pone `main.py`:
# `riel…` para cada entrada de la barra, `pestana…` para cada pestaña.
# ═══════════════════════════════════════════════════════════

#: Ancho de la barra de actividad cerrada —sólo iconos— y extendida.
RIEL = "56px"
RIEL_ABIERTO = "220px"

_ESTILOS = """
<style>
/* ═══════════════════════════════════════════════════════════
   El editor
   ═══════════════════════════════════════════════════════════ */

.stApp, [data-testid="stAppViewContainer"], [data-testid="stMain"] {
    background: @@PAPEL@@ !important;
}
header[data-testid="stHeader"] {
    background: transparent;
    height: 2.4rem;
}
.stMainBlockContainer {
    padding: 1.6rem 2rem 4.5rem;
    max-width: none;
}
/* Lo que no se ve —el script del viewport y la barra de estado, que es
   fija— sale del flujo: si no, cada uno deja el hueco de un renglón. */
[data-testid="stElementContainer"]:has(> iframe.stIFrame),
[data-testid="stElementContainer"]:has(.estado) {
    position: absolute !important;
}
/* Con pestañas, el contenido arranca pegado a ellas, como un editor. */
.stMainBlockContainer:has(.st-key-pestanas) {
    padding-top: 0;
}
::selection { background: @@ACENTO_45@@; }
.stApp {
    font-variant-numeric: tabular-nums;
    font-feature-settings: "tnum" 1;
}
* { scrollbar-width: thin; scrollbar-color: @@TINTA_22@@ transparent; }

/* ═══════════════════════════════════════════════════════════
   Pestañas de página: los archivos abiertos
   ═══════════════════════════════════════════════════════════ */

.st-key-pestanas {
    margin: 0 -2rem 0.6rem;
    width: calc(100% + 4rem) !important;
    max-width: none !important;
    padding: 0;
    background: @@HOJA@@;
    border-bottom: 1px solid @@REGLA@@;
    min-height: 35px;
    overflow-x: auto;
    flex-wrap: nowrap !important;
}
[class*="st-key-pestana_"] {
    border-right: 1px solid @@REGLA@@;
    flex: 0 0 auto;
}
[class*="st-key-pestana_"] a {
    height: 35px;
    padding: 0 14px 0 12px !important;
    margin: 0 !important;
    border-radius: 0 !important;
    background: transparent !important;
    gap: 6px;
    white-space: nowrap;
}
[class*="st-key-pestana_"] a p,
[class*="st-key-pestana_"] a span {
    font-size: 13px !important;
    color: @@TINTA_60@@ !important;
}
[class*="st-key-pestana_"] a:hover p,
[class*="st-key-pestana_"] a:hover span {
    color: @@TINTA@@ !important;
}
[class*="st-key-pestana_activa"] {
    background: @@PAPEL@@;
    box-shadow: inset 0 1px 0 @@ACENTO@@;
    margin-bottom: -1px;
    border-bottom: 1px solid @@PAPEL@@;
}
[class*="st-key-pestana_activa"] a p,
[class*="st-key-pestana_activa"] a span {
    color: @@TINTA@@ !important;
}
[class*="st-key-pestana_activa"] a span[data-testid="stIconMaterial"] {
    color: @@ACENTO_LUZ@@ !important;
}

/* ═══════════════════════════════════════════════════════════
   Titulares
   ═══════════════════════════════════════════════════════════ */

.stMainBlockContainer h1 {
    font-size: 1.65rem;
    font-weight: 600;
    letter-spacing: -0.01em;
}
.stMainBlockContainer [data-testid="stCaptionContainer"] {
    max-width: 80ch;
}

/* La cabecera de cada página: la ruta en gris, el titular y una línea. */
.libreta-cabecera {
    padding-bottom: 0.2rem;
    margin-bottom: 0.4rem;
}
.libreta-antetitulo {
    font-size: 12px;
    color: @@TINTA_55@@;
    margin-bottom: 0.25rem;
}
.libreta-titulo {
    font-size: 1.65rem;
    font-weight: 600;
    letter-spacing: -0.01em;
    line-height: 1.2;
    color: @@TINTA@@;
}
.libreta-bajada {
    margin-top: 0.3rem;
    font-size: 13px;
    color: @@TINTA_60@@;
    max-width: 80ch;
}

/* El rótulo de sección, como los encabezados de un panel lateral:
   versalitas pequeñas en gris y una línea fina. */
.libreta-rotulo {
    display: flex;
    align-items: center;
    gap: 0.6rem;
    margin: 1.6rem 0 0.6rem;
    font-size: 11px;
    font-weight: 700;
    letter-spacing: 0.06em;
    text-transform: uppercase;
    color: @@TINTA_60@@;
}
.libreta-rotulo::after {
    content: "";
    flex: 1;
    height: 1px;
    background: @@REGLA@@;
}

/* ═══════════════════════════════════════════════════════════
   Paneles
   ═══════════════════════════════════════════════════════════ */

/* Planos: canto fino y nada de sombra. La clase `hoja` la pone el
   script a los contenedores con borde. */
.hoja,
[data-testid="stMetric"],
[data-testid="stExpander"] > details {
    background: transparent !important;
    border: 1px solid @@REGLA@@ !important;
    border-radius: 6px;
    box-shadow: none;
}
.hoja .hoja { border-color: transparent !important; }
[data-testid="stExpander"] summary:hover { background: @@TINTA_04@@; }

[data-testid="stMetric"] {
    padding: 0.75rem 0.9rem 0.7rem;
    transition: border-color 100ms ease;
}
[data-testid="stMetric"]:hover { border-color: @@TINTA_22@@ !important; }
.hoja [data-testid="stMetric"] {
    border: none !important;
    padding: 0.1rem 0.1rem 0.2rem;
}
[data-testid="stMetricLabel"] {
    font-size: 11px;
    font-weight: 600;
    letter-spacing: 0.05em;
    text-transform: uppercase;
    color: @@TINTA_60@@;
}
[data-testid="stMetricValue"] {
    font-weight: 600;
    letter-spacing: -0.01em;
}
[data-testid="stMetricDelta"] { font-size: 12px; }

/* ═══════════════════════════════════════════════════════════
   Libro de cuentas: una lista como la del explorador
   ═══════════════════════════════════════════════════════════ */

.libro {
    border: 1px solid @@REGLA@@;
    border-radius: 6px;
    padding: 0.4rem 0 0.5rem;
}
.libro-titulo {
    display: flex;
    justify-content: space-between;
    align-items: baseline;
    font-size: 11px;
    font-weight: 700;
    letter-spacing: 0.06em;
    text-transform: uppercase;
    color: @@TINTA_60@@;
    padding: 0.35rem 0.9rem 0.45rem;
    border-bottom: 1px solid @@REGLA@@;
    margin-bottom: 0.25rem;
}
.libro-fila {
    display: flex;
    align-items: baseline;
    gap: 0.6rem;
    padding: 0.4rem 0.9rem;
    font-size: 14px;
}
.libro-fila:hover { background: @@TINTA_06@@; }
.libro-nombre { white-space: nowrap; color: @@TINTA@@; }
.libro-pista {
    font-size: 12px;
    color: @@TINTA_45@@;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
    flex: 1;
    min-width: 0;
}
.libro-mov {
    font-size: 12px;
    color: @@TINTA_45@@;
    white-space: nowrap;
}
.libro-monto {
    font-weight: 600;
    white-space: nowrap;
    min-width: 6.5rem;
    text-align: right;
    color: @@TINTA@@;
}
.libro-fila.alerta .libro-monto,
.libro-fila.alerta .libro-pista { color: @@ERROR@@; }
.libro-total {
    display: flex;
    justify-content: space-between;
    align-items: baseline;
    margin: 0.3rem 0.9rem 0;
    padding-top: 0.55rem;
    border-top: 1px solid @@REGLA@@;
    font-size: 11px;
    font-weight: 700;
    letter-spacing: 0.06em;
    text-transform: uppercase;
    color: @@TINTA_60@@;
}
.libro-total span:last-child {
    font-size: 1.15rem;
    font-weight: 600;
    letter-spacing: 0;
    text-transform: none;
    color: @@TINTA@@;
}
.libro-vacio {
    padding: 0.6rem 0.9rem;
    font-size: 13px;
    color: @@TINTA_45@@;
}

/* ═══════════════════════════════════════════════════════════
   La lista del plan: casillas que se van tachando
   ═══════════════════════════════════════════════════════════ */

.st-key-plan_lista [data-testid="stVerticalBlock"] { gap: 0.15rem; }
[class*="st-key-plan_pendiente_"],
[class*="st-key-plan_hecho_"] {
    padding: 0.35rem 0.4rem 0.25rem;
    border-radius: 4px;
    border-bottom: 1px solid @@REGLA@@;
}
[class*="st-key-plan_pendiente_"]:hover { background: @@TINTA_04@@; }
[class*="st-key-plan_pendiente_"] [data-testid="stCheckbox"] p {
    font-size: 14px;
    color: @@TINTA@@;
}
[class*="st-key-plan_hecho_"] [data-testid="stCheckbox"] p,
[class*="st-key-plan_hecho_"] .plan-monto {
    color: @@TINTA_45@@;
}
[class*="st-key-plan_hecho_"] .plan-monto { text-decoration: line-through; }
[class*="st-key-plan_"] [data-testid="stCaptionContainer"] {
    margin: -0.35rem 0 0 1.75rem;
    font-size: 12px;
}
/* Streamlit le resta 14px abajo a todo markdown: el monto se iría al fondo. */
[class*="st-key-plan_"] [data-testid="stMarkdownContainer"]:has(> .plan-monto) {
    margin-bottom: 0;
}
.plan-monto {
    text-align: right;
    font-weight: 600;
    white-space: nowrap;
    color: @@TINTA@@;
}
[class*="st-key-plan_"] [data-testid="stPopover"] button {
    background: transparent;
    border-color: transparent;
}

/* ═══════════════════════════════════════════════════════════
   Pestañas dentro de la página: las del panel inferior
   ═══════════════════════════════════════════════════════════ */

.stTabs [data-baseweb="tab-list"] {
    gap: 1.4rem;
    border-bottom: 1px solid @@REGLA@@;
}
.stTabs [data-baseweb="tab"] {
    padding: 0.5rem 0;
    font-size: 13px;
    color: @@TINTA_60@@;
}
.stTabs [data-baseweb="tab"]:hover,
.stTabs [data-baseweb="tab"][aria-selected="true"] {
    color: @@TINTA@@;
}
.stTabs [data-baseweb="tab-highlight"] {
    height: 1px;
    background: @@ACENTO_LUZ@@ !important;
}
.stTabs [data-baseweb="tab-border"] { display: none; }

/* ═══════════════════════════════════════════════════════════
   Controles
   ═══════════════════════════════════════════════════════════ */

.stButton button[kind="primary"],
.stFormSubmitButton button[kind="primary"],
.stDownloadButton button[kind="primary"] {
    background: @@ACENTO@@;
    border: 1px solid @@ACENTO@@;
    color: #ffffff;
}
.stButton button[kind="primary"]:hover,
.stFormSubmitButton button[kind="primary"]:hover,
.stDownloadButton button[kind="primary"]:hover {
    background: @@ACENTO_88@@;
    color: #ffffff;
}
.stButton button[kind="primary"] p,
.stFormSubmitButton button[kind="primary"] p,
.stDownloadButton button[kind="primary"] p { color: #ffffff; }

.stButton button[kind="secondary"],
.stFormSubmitButton button[kind="secondary"],
.stDownloadButton button[kind="secondary"],
[data-testid="stPopover"] button {
    background: @@TINTA_08@@;
    border: 1px solid @@TINTA_10@@;
}
.stButton button[kind="secondary"]:hover,
.stFormSubmitButton button[kind="secondary"]:hover,
.stDownloadButton button[kind="secondary"]:hover,
[data-testid="stPopover"] button:hover {
    background: @@TINTA_14@@;
    border-color: @@TINTA_14@@;
    color: @@TINTA@@;
}
.stButton button:focus-visible,
.stFormSubmitButton button:focus-visible {
    outline: 1px solid @@ACENTO@@;
    outline-offset: 2px;
}

/* El foco, como en el editor: un canto azul y nada más. */
[data-baseweb="input"]:focus-within, [data-baseweb="textarea"]:focus-within,
[data-baseweb="select"] > div:focus-within,
.react-aria-TextField > div:focus-within, .react-aria-ComboBox > div:focus-within {
    border-color: @@ACENTO@@ !important;
    box-shadow: none !important;
}

[data-testid="stDataFrame"], [data-testid="stDataEditor"] {
    border-radius: 6px;
    overflow: hidden;
}

/* ═══════════════════════════════════════════════════════════
   Barra de actividad
   ═══════════════════════════════════════════════════════════ */

section[data-testid="stSidebar"] {
    background: @@HOJA@@ !important;
}
[data-testid="stSidebarContent"] {
    padding: 0 !important;
}
[data-testid="stSidebarUserContent"] {
    padding: 0.35rem 0 3rem !important;
}
[data-testid="stSidebarUserContent"] [data-testid="stVerticalBlock"] {
    gap: 0 !important;
}
[class*="st-key-riel"] a {
    height: 52px;
    padding: 0 0 0 14px !important;
    margin: 0 !important;
    gap: 18px;
    border-radius: 0 !important;
    background: transparent !important;
    white-space: nowrap;
}
[class*="st-key-riel"] a span[data-testid="stIconMaterial"] {
    font-size: 28px !important;
    width: 28px;
    color: @@TINTA_45@@ !important;
    transition: color 80ms ease;
}
[class*="st-key-riel"] a p {
    font-size: 13px !important;
    color: @@TINTA_75@@ !important;
}
[class*="st-key-riel"] a:hover span[data-testid="stIconMaterial"],
[class*="st-key-riel"] a:hover p {
    color: @@TINTA@@ !important;
}
[class*="st-key-riel_activo"] a {
    box-shadow: inset 2px 0 0 @@ACENTO@@;
}
[class*="st-key-riel_activo"] a span[data-testid="stIconMaterial"],
[class*="st-key-riel_activo"] a p {
    color: @@TINTA@@ !important;
}
[class*="st-key-riel_activo"] a p { font-weight: 600; }

.marca {
    display: flex;
    align-items: center;
    gap: 14px;
    height: 52px;
    padding-left: 13px;
    margin-bottom: 0.3rem;
    white-space: nowrap;
}
.marca-sello {
    flex: 0 0 30px;
    height: 30px;
    border-radius: 6px;
    display: grid;
    place-items: center;
    background: @@ACENTO@@;
    color: #ffffff;
    font-weight: 700;
    font-size: 16px;
}
.marca-nombre {
    font-size: 13px;
    font-weight: 600;
    color: @@TINTA@@;
}

/* El botón que extiende o recoge la barra, al pie. El icono es una
   ligadura de la tipografía de iconos que ya carga Streamlit. */
.riel-alternar {
    display: flex;
    align-items: center;
    gap: 14px;
    height: 44px;
    padding-left: 9px;
    cursor: pointer;
    white-space: nowrap;
    color: @@TINTA_45@@;
    user-select: none;
}
.riel-alternar:hover { color: @@TINTA@@; }
.riel-icono {
    font-family: "Material Symbols Rounded";
    font-size: 24px;
    line-height: 1;
    width: 24px;
    font-feature-settings: "liga" 1;
}
.riel-texto { font-size: 13px; }
.riel-icono.abrir { display: inline-block; }
.riel-icono.cerrar { display: none; }
html.riel-abierto .riel-icono.abrir { display: none; }
html.riel-abierto .riel-icono.cerrar { display: inline-block; }

/* En pantalla ancha la barra es de iconos y no cambia con el cursor:
   el nombre lo da el navegador al posarse en cada icono. El botón del pie
   la extiende —empujando el contenido, como el panel lateral del
   editor— y la clase `riel-abierto` del documento recuerda cómo se dejó. */
@media (min-width: 769px) {
    section[data-testid="stSidebar"] {
        width: @@RIEL@@ !important;
        min-width: @@RIEL@@ !important;
        max-width: @@RIEL@@ !important;
        transform: none !important;
        transition: width 140ms ease, min-width 140ms ease, max-width 140ms ease;
    }
    html.riel-abierto section[data-testid="stSidebar"] {
        width: @@RIEL_ABIERTO@@ !important;
        min-width: @@RIEL_ABIERTO@@ !important;
        max-width: @@RIEL_ABIERTO@@ !important;
    }
    [data-testid="stSidebarContent"] {
        overflow-x: hidden !important;
        background: @@HOJA@@;
    }
    [data-testid="stSidebarUserContent"] { width: @@RIEL_ABIERTO@@; }
    [class*="st-key-riel"] a p,
    .marca-nombre,
    .riel-texto {
        opacity: 0;
        transition: opacity 100ms ease;
    }
    html.riel-abierto [class*="st-key-riel"] a p,
    html.riel-abierto .marca-nombre,
    html.riel-abierto .riel-texto {
        opacity: 1;
    }
    [data-testid="stSidebarHeader"],
    [data-testid="stSidebarCollapseButton"],
    [data-testid="stSidebarResizeHandle"] {
        display: none !important;
    }
    /* Al pie, como en el editor: los ajustes y, debajo, el botón. */
    [class*="st-key-riel"][class*="_abajo_"],
    .riel-alternar {
        position: fixed;
        left: 0;
        width: @@RIEL@@;
        overflow: hidden;
    }
    html.riel-abierto [class*="st-key-riel"][class*="_abajo_"],
    html.riel-abierto .riel-alternar {
        width: @@RIEL_ABIERTO@@;
    }
    [class*="st-key-riel"][class*="_abajo_"] { bottom: 70px; }
    .riel-alternar { bottom: 26px; }
}
@media (max-width: 768px) {
    .riel-alternar { display: none; }
}

/* ═══════════════════════════════════════════════════════════
   Barra de estado
   ═══════════════════════════════════════════════════════════ */

.estado {
    position: fixed;
    left: 0;
    right: 0;
    bottom: 0;
    height: 22px;
    z-index: 999995;
    display: flex;
    align-items: center;
    gap: 0;
    background: @@HOJA@@;
    border-top: 1px solid @@REGLA@@;
    font-size: 12px;
    color: @@TINTA_75@@;
    white-space: nowrap;
}
.estado-sello {
    height: 100%;
    display: flex;
    align-items: center;
    padding: 0 10px;
    background: @@ACENTO@@;
    color: #ffffff;
    font-weight: 600;
}
.estado-item { padding: 0 10px; }
.estado-derecha { margin-left: auto; }

/* ═══════════════════════════════════════════════════════════
   Botones en grupo
   ═══════════════════════════════════════════════════════════ */

[data-testid="stHorizontalBlock"] .stButton,
[data-testid="stHorizontalBlock"] .stFormSubmitButton {
    flex: 1 1 auto;
}
[data-testid="stHorizontalBlock"] .stButton > button,
[data-testid="stHorizontalBlock"] .stFormSubmitButton > button {
    width: 100%;
}

/* ═══════════════════════════════════════════════════════════
   Teléfono
   ═══════════════════════════════════════════════════════════ */

@media (max-width: 768px) {
    .estado { display: none; }
}
@media (max-width: 640px) {
    input, select, textarea,
    .stTextInput input, .stNumberInput input, .stTextArea textarea,
    .stSelectbox [data-baseweb="select"] *,
    .stDateInput input, .stTimeInput input,
    [data-baseweb="input"] input, [data-baseweb="textarea"] textarea {
        font-size: 16px !important;
    }
    .stMainBlockContainer {
        padding-left: 0.9rem;
        padding-right: 0.9rem;
        padding-top: 1.2rem;
    }
    .st-key-pestanas {
        margin: 0 -0.9rem 1.1rem;
        width: calc(100% + 1.8rem) !important;
        max-width: none !important;
    }
    .stMainBlockContainer:has(.st-key-pestanas) { padding-top: 2.6rem; }
    .libreta-titulo, .stMainBlockContainer h1 { font-size: 1.45rem; }
    [data-testid="stHorizontalBlock"] > [data-testid="stMetric"],
    [data-testid="stHorizontalBlock"] > div:has(> [data-testid="stMetric"]) {
        flex: 1 1 calc(50% - 0.5rem);
        min-width: calc(50% - 0.5rem);
    }
    [data-testid="stMetricValue"] { font-size: 1.35rem; }
    .libro-pista { display: none; }
    .libro-nombre { flex: 1; overflow: hidden; text-overflow: ellipsis; }
    .stButton > button, .stFormSubmitButton > button {
        min-height: 2.75rem;
    }
    .stButton > button[kind="primary"],
    .stFormSubmitButton > button[kind="primary"] {
        width: 100%;
    }
    .stTabs [data-baseweb="tab-list"] {
        gap: 1rem;
        overflow-x: auto;
        -webkit-overflow-scrolling: touch;
    }
    .stTabs [data-baseweb="tab"] { white-space: nowrap; }
    [data-testid="stSegmentedControl"] { overflow-x: auto; }
    .hoja { padding: 0.75rem !important; }
}
</style>
"""


def _con_alfa(color: str, porcentaje: int) -> str:
    """Devuelve el color en `rgba()` con la opacidad dada."""
    crudo = color.lstrip("#")
    r, g, b = (int(crudo[i : i + 2], 16) for i in (0, 2, 4))

    return f"rgba({r}, {g}, {b}, {porcentaje / 100:.2f})"


#: Reescribe la etiqueta viewport, que Streamlit pone y no expone, y marca
#: como hoja los contenedores con borde.
#:
#: `maximum-scale=1` es lo que quita el zoom con los dedos. Corre en un
#: iframe del mismo origen, así que puede tocar el documento padre; se
#: anota en `dataset` para no repetirlo en cada rerun.
_VIEWPORT = """
<script>
var RIEL_JS = @@RIEL_JS@@;
(function () {
    try {
        var doc = window.parent.document;

        if (!doc.documentElement.dataset.viewportFijo) {
            var meta = doc.querySelector('meta[name="viewport"]');
            if (!meta) {
                meta = doc.createElement('meta');
                meta.name = 'viewport';
                doc.head.appendChild(meta);
            }
            meta.content = 'width=device-width, initial-scale=1, ' +
                           'maximum-scale=1, user-scalable=no, viewport-fit=cover';
            doc.documentElement.dataset.viewportFijo = '1';
        }

        // `st.container(border=True)` y el contenedor sin borde son el
        // mismo elemento en el HTML —un stVerticalBlock; el borde va en
        // ese mismo div—, así que sólo los distingue el estilo calculado.
        // Se marcan como hoja los que tienen borde, y se vuelve a mirar en
        // cada cambio porque Streamlit reconstruye el árbol.
        function marcar() {
            var nodos = doc.querySelectorAll(
                '[data-testid="stVerticalBlock"]:not(.hoja)'
            );
            for (var i = 0; i < nodos.length; i++) {
                var estilo = doc.defaultView.getComputedStyle(nodos[i]);
                if (parseFloat(estilo.borderTopWidth) > 0) {
                    nodos[i].classList.add('hoja');
                }
            }
        }
        marcar();

        // La barra: el estado extendido vive en una clase del documento,
        // que Streamlit no toca al redibujar, y se recuerda en el
        // navegador. El código va en un <script> del documento padre y no
        // en este iframe, que Streamlit reemplaza al cambiar de página: un
        // escuchador de un iframe ya cerrado deja de responder.
        if (!doc.getElementById('riel-script')) {
            var guion = doc.createElement('script');
            guion.id = 'riel-script';
            guion.textContent = RIEL_JS;
            doc.head.appendChild(guion);
        }

        if (!doc.documentElement.dataset.hojaObservada) {
            new doc.defaultView.MutationObserver(marcar)
                .observe(doc.body, { childList: true, subtree: true });
            doc.documentElement.dataset.hojaObservada = '1';
        }
    } catch (e) { /* fuera de un navegador no hay documento padre */ }
})();
</script>
"""


#: Corre en el documento padre, una sola vez. Pone el estado de la barra
#: al cargar, alterna con el botón del pie y le da a cada icono su
#: `title`, que es el globo del propio navegador: Streamlit no deja
#: ponerlo en `st.page_link`, y redibuja los enlaces, así que se vuelve a
#: poner en cada cambio. Con la barra extendida sobra, y se quita.
_RIEL_JS = """
(function () {
    var raiz = document.documentElement;
    try {
        if (localStorage.getItem('rielAbierto') === '1') {
            raiz.classList.add('riel-abierto');
        }
    } catch (e) {}

    function titular() {
        var abierto = raiz.classList.contains('riel-abierto');
        var enlaces = document.querySelectorAll('[class*="st-key-riel"] a');
        for (var i = 0; i < enlaces.length; i++) {
            // Sólo la etiqueta: el icono también es texto —su ligadura—.
            var etiqueta = enlaces[i].querySelector('p');
            var nombre = (etiqueta || enlaces[i]).textContent.trim();
            if (abierto) {
                enlaces[i].removeAttribute('title');
            } else if (enlaces[i].getAttribute('title') !== nombre) {
                enlaces[i].setAttribute('title', nombre);
            }
        }
        var boton = document.querySelector('.riel-alternar');
        if (boton) {
            var texto = abierto ? 'Recoger el menú' : 'Extender el menú';
            if (boton.getAttribute('title') !== texto) {
                boton.setAttribute('title', texto);
            }
        }
    }

    document.addEventListener('click', function (evento) {
        if (!evento.target.closest || !evento.target.closest('.riel-alternar')) {
            return;
        }
        var abierto = raiz.classList.toggle('riel-abierto');
        try { localStorage.setItem('rielAbierto', abierto ? '1' : '0'); } catch (e) {}
        titular();
    });

    titular();
    new MutationObserver(titular)
        .observe(document.body, { childList: true, subtree: true });
})();
"""


def _hoja_de_estilos(activa: Paleta) -> str:
    """El CSS con los colores de la paleta activa ya puestos."""
    hoja = (
        _ESTILOS.replace("@@RIEL_ABIERTO@@", RIEL_ABIERTO)
        .replace("@@RIEL@@", RIEL)
        .replace("@@ACENTO_LUZ@@", activa.acento_luz)
    )
    nombres = {
        "ACENTO": activa.acento,
        "ERROR": activa.error,
        "PAPEL": activa.papel,
        "HOJA": activa.hoja,
        "TINTA": activa.tinta,
        "REGLA": activa.regla,
    }
    # Primero las variantes con opacidad, de la más alta a la más baja, para
    # que «TINTA_12» no se confunda con «TINTA_1».
    for nombre, color in nombres.items():
        for porcentaje in range(99, 0, -1):
            hoja = hoja.replace(
                f"@@{nombre}_{porcentaje:02d}@@", _con_alfa(color, porcentaje)
            )
    for nombre, color in nombres.items():
        hoja = hoja.replace(f"@@{nombre}@@", color)
    return hoja


def aplicar_estilos() -> None:
    """
    Inyecta los estilos de la aplicación.

    Se llama una vez por rerun, antes de dibujar nada, con la paleta del
    tema activo.
    """
    st.html(_hoja_de_estilos(paleta()))

    # `st.html` descarta los scripts; el viewport necesita uno, y el
    # componente sí lo ejecuta. Altura cero para que no deje hueco.
    components.html(_VIEWPORT.replace("@@RIEL_JS@@", json.dumps(_RIEL_JS)), height=0)


def encabezado(titulo: str, antetitulo: str = "", bajada: str = "") -> None:
    """
    La cabecera de una página: la ruta en gris, el titular y la bajada.

    Sustituye a `st.title` más `st.caption` en las páginas de todos los
    días: lo que se repite en cada visita se dice en una línea.
    """
    partes = ['<div class="libreta-cabecera">']
    if antetitulo:
        partes.append(
            f'<div class="libreta-antetitulo">{html.escape(antetitulo)}</div>'
        )
    partes.append(f'<div class="libreta-titulo">{html.escape(titulo)}</div>')
    if bajada:
        partes.append(f'<div class="libreta-bajada">{html.escape(bajada)}</div>')
    partes.append("</div>")
    st.markdown("".join(partes), unsafe_allow_html=True)


def rotulo(texto: str) -> None:
    """
    Dibuja un rótulo de sección: versalitas pequeñas y una línea fina.

    Separa bloques que sin él se leerían como una sola lista de tarjetas
    iguales. Es jerarquía por tamaño y peso, no por color.
    """
    st.html(f'<div class="libreta-rotulo">{html.escape(texto)}</div>')


@dataclass(frozen=True, slots=True)
class Renglon:
    """Un renglón del libro de cuentas."""

    nombre: str
    monto: str
    pista: str = ""
    movimiento: str = ""
    alerta: bool = False


def libro(titulo: str, renglones: Iterable[Renglon], total: str, nota: str = "") -> str:
    """
    Arma, como HTML, una columna del libro de cuentas.

    Cada renglón lleva el nombre, una pista corta, lo que se movió y el
    saldo alineado a la derecha; al pie, el total.
    """
    filas = []
    for renglon in renglones:
        clase = "libro-fila alerta" if renglon.alerta else "libro-fila"
        filas.append(
            f'<div class="{clase}">'
            f'<span class="libro-nombre">{html.escape(renglon.nombre)}</span>'
            f'<span class="libro-pista">{html.escape(renglon.pista)}</span>'
            f'<span class="libro-mov">{html.escape(renglon.movimiento)}</span>'
            f'<span class="libro-monto">{html.escape(renglon.monto)}</span>'
            f"</div>"
        )
    if not filas:
        filas.append(
            f'<div class="libro-vacio">{html.escape(nota or "Nada aquí.")}</div>'
        )

    return (
        f'<div class="libro">'
        f'<div class="libro-titulo"><span>{html.escape(titulo)}</span>'
        f"<span>Saldo</span></div>"
        f"{''.join(filas)}"
        f'<div class="libro-total"><span>Total</span>'
        f"<span>{html.escape(total)}</span></div>"
        f"</div>"
    )


def alternar_riel() -> None:
    """
    El botón del pie de la barra que la extiende o la recoge.

    Es HTML y no un `st.button` a propósito: alternar no necesita un
    rerun, y así la barra se abre al instante y recuerda su estado aunque
    se recargue la página. El clic lo atiende el script de `_RIEL_JS`.
    Se llama dentro de `st.sidebar`.
    """
    st.html(
        '<div class="riel-alternar" role="button" tabindex="0">'
        '<span class="riel-icono abrir">left_panel_open</span>'
        '<span class="riel-icono cerrar">left_panel_close</span>'
        '<span class="riel-texto">Recoger</span></div>'
    )


def marca_lateral(titulo: str) -> None:
    """
    El sello de la app, arriba de la barra de actividad.

    Cerrada, la barra muestra sólo la inicial; al abrirse, el nombre.
    Se llama dentro de `st.sidebar`.
    """
    st.html(
        f'<div class="marca"><span class="marca-sello">'
        f"{html.escape(titulo[:1].upper())}</span>"
        f'<span class="marca-nombre">{html.escape(titulo)}</span></div>'
    )


MESES_CORTOS = (
    "ene", "feb", "mar", "abr", "may", "jun",
    "jul", "ago", "sep", "oct", "nov", "dic",
)  # fmt: skip


def barra_de_estado(seccion: str, pagina: str, hoy: date | None = None) -> None:
    """
    La barra de estado al pie: dónde estás y qué día es.

    Como la del editor: la ruta a la izquierda —sección y página— y la
    fecha a la derecha, siempre a la vista sin ocupar el contenido.
    """
    hoy = hoy or date.today()
    ruta = seccion if seccion == pagina else f"{seccion} › {pagina}"
    st.html(
        f'<div class="estado">'
        f'<span class="estado-sello">Finanzas</span>'
        f'<span class="estado-item">{html.escape(ruta)}</span>'
        f'<span class="estado-item estado-derecha">'
        f"{hoy.day} {MESES_CORTOS[hoy.month - 1]} {hoy.year}</span>"
        f"</div>"
    )
