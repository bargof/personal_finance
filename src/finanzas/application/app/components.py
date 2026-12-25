from __future__ import annotations

import logging
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

from finanzas.analytics import aggregations as agg
from finanzas.application.app import theme as tema
from finanzas.application.services.analytics_service import (
    AnalyticsService,
    TableroPeriodo,
)
from finanzas.application.services.catalogos_service import CatalogosService
from finanzas.application.services.compras_service import ComprasService
from finanzas.application.services.deseos_service import DeseosService
from finanzas.application.services.metas_service import MetasService
from finanzas.application.services.movimientos_service import MovimientosService
from finanzas.application.services.pagos_service import PagosService
from finanzas.application.services.patrimonio_service import PatrimonioService
from finanzas.application.services.presupuesto_service import PresupuestoService
from finanzas.application.services.productos_service import ProductosService
from finanzas.application.services.proyectos_service import ProyectosService
from finanzas.application.services.suscripciones_service import SuscripcionesService

# ═══════════════════════════════════════════════════════════
# Piezas compartidas por las páginas
#
# Aquí viven el contenedor de servicios, la invalidación de
# caché tras cada escritura, el formato de moneda y los
# gráficos, para que las páginas queden como guiones cortos.
# ═══════════════════════════════════════════════════════════

# ── Paleta ───────────────────────────────────────────────
#
# Los colores viven en `theme.py` y dependen del tema activo:
# aquí sólo se nombran los estados, que son los mismos en
# ambos y se resuelven a color al dibujar.


def estado_color(estado: str) -> str:
    """Color del estado en el tema activo; nunca es un color de serie."""
    p = tema.paleta()
    colores = {
        "En orden": p.exito,
        "Atención": p.atencion,
        "Excedido": p.error,
        "Sin presupuesto": p.neutro,
        "Configurar": p.ajuste,
        "En ruta": p.exito,
        "Ajustar aportación": p.atencion,
        "Vencida": p.error,
        "Lograda": p.exito,
        "Pagado": p.exito,
        "Por pagar": p.neutro,
        "Vence hoy": p.atencion,
        "Vencido": p.error,
    }

    return colores.get(estado, p.neutro)


#: Icono de estado; acompaña siempre al color, que nunca va solo.
ESTADO_ICONO = {
    "En orden": ":material/check_circle:",
    "Atención": ":material/warning:",
    "Excedido": ":material/error:",
    "Sin presupuesto": ":material/remove:",
    "Configurar": ":material/tune:",
    "En ruta": ":material/check_circle:",
    "Ajustar aportación": ":material/warning:",
    "Vencida": ":material/error:",
    "Lograda": ":material/verified:",
    "Pagado": ":material/check_circle:",
    "Por pagar": ":material/schedule:",
    "Vence hoy": ":material/warning:",
    "Vencido": ":material/error:",
}

ALTURA_GRAFICO = 280


@dataclass(slots=True)
class Servicios:
    """Contenedor de los servicios que usan las páginas."""

    movimientos: MovimientosService
    catalogos: CatalogosService
    presupuesto: PresupuestoService
    metas: MetasService
    patrimonio: PatrimonioService
    suscripciones: SuscripcionesService
    analytics: AnalyticsService
    proyectos: ProyectosService
    deseos: DeseosService
    productos: ProductosService
    pagos: PagosService
    compras: ComprasService


@st.cache_resource
def obtener_servicios() -> Servicios:
    """
    Construye los servicios una sola vez por sesión de servidor.

    Son objetos sin estado que abren su propia conexión por operación, así
    que compartirlos entre reruns es seguro y evita rearmarlos en cada uno.
    """
    return Servicios(
        movimientos=MovimientosService(),
        catalogos=CatalogosService(),
        presupuesto=PresupuestoService(),
        metas=MetasService(),
        patrimonio=PatrimonioService(),
        suscripciones=SuscripcionesService(),
        analytics=AnalyticsService(),
        proyectos=ProyectosService(),
        deseos=DeseosService(),
        productos=ProductosService(),
        pagos=PagosService(),
        compras=ComprasService(),
    )


# ── Invalidación de caché ────────────────────────────────


def version_datos() -> int:
    """
    Devuelve la versión actual de los datos.

    Las funciones cacheadas la reciben como argumento: al cambiar, Streamlit
    recalcula en vez de servir un tablero viejo tras una escritura.

    Sale de la propia base —cuándo se escribió por última vez— y no sólo de
    la sesión. La caché es una para todo el servidor, y con un contador por
    sesión cada sesión empezaba en cero: lo guardado desde el celular no
    aparecía en la computadora hasta que caducara la caché, y dos sesiones
    con el mismo número de escrituras se servían el tablero la una a la
    otra. El contador de la sesión se suma encima por si dos escrituras
    caen en el mismo instante del reloj del archivo.
    """
    from finanzas.config.settings import settings

    try:
        escrito = settings.db_path.stat().st_mtime_ns
    except OSError:
        escrito = 0
    return escrito + st.session_state.setdefault("version_datos", 0)


def invalidar_datos() -> None:
    """Marca los datos como cambiados. Llamar tras cada escritura."""
    st.session_state["version_datos"] = version_datos() + 1


@st.cache_data(ttl="10m", max_entries=24, show_spinner="Calculando el periodo…")
def cargar_tablero(periodo: str, version: int) -> TableroPeriodo:
    """Calcula el tablero de un periodo; `version` fuerza el recálculo."""
    return obtener_servicios().analytics.tablero(periodo)


def tablero_del_periodo(periodo: str) -> TableroPeriodo:
    """
    Devuelve el tablero del periodo, cacheado cuando se puede.

    Con el servidor vigilando el código, cambiar un módulo lo recarga; los
    servicios ya construidos siguen apuntando a las clases viejas y lo que
    producen ya no se puede serializar para la caché («no es el mismo
    objeto que…»). Ahí se reconstruyen los servicios y se reintenta; si
    ni así, se calcula sin caché, que es lento pero no deja la página en
    blanco. Reiniciar el servidor lo deja como nuevo.
    """
    from streamlit.runtime.caching.cache_errors import (
        UnserializableReturnValueError,
    )

    try:
        return cargar_tablero(periodo, version_datos())
    except UnserializableReturnValueError:
        logging.getLogger(__name__).warning(
            "Servicios de una versión anterior del código; se reconstruyen. "
            "Reinicia el servidor para recuperar la caché."
        )
        obtener_servicios.clear()
        cargar_tablero.clear()

    try:
        return cargar_tablero(periodo, version_datos())
    except UnserializableReturnValueError:
        return obtener_servicios().analytics.tablero(periodo)


# ── Formato ──────────────────────────────────────────────


def moneda(valor: float, simbolo: str = "$", decimales: int = 0) -> str:
    """Formatea un importe como moneda; el signo va antes del símbolo: −$300."""
    if round(valor, decimales) < 0:
        return f"−{simbolo}{-valor:,.{decimales}f}"
    return f"{simbolo}{valor:,.{decimales}f}"


def moneda_md(valor: float, simbolo: str = "$", decimales: int = 0) -> str:
    """
    El importe para un texto con Markdown: con el «$» escapado.

    Streamlit lee lo que va entre dos «$» como una fórmula: «debe $0 de
    $20,000» salía como código y la mitad de las cifras desaparecían.
    """
    return moneda(valor, simbolo, decimales).replace("$", r"\$")


def porcentaje(valor: float, decimales: int = 0) -> str:
    """Formatea una proporción (0–1) como porcentaje."""
    return f"{valor * 100:.{decimales}f}%"


def insignia_estado(estado: str) -> str:
    """Devuelve el estado con su icono, para no depender sólo del color."""
    return f"{ESTADO_ICONO.get(estado, '')} {estado}".strip()


# ── Selector de periodo ──────────────────────────────────


def _periodos_del_selector() -> list[str]:
    """
    Los periodos con movimientos más el mes en curso, con el histórico
    primero: es el punto de partida, y un mes es un filtro.
    """
    servicios = obtener_servicios()
    disponibles = servicios.analytics.periodos_disponibles()

    actual = agg.periodo_de(date.today())
    if actual not in disponibles:
        disponibles = [actual, *disponibles]

    return [agg.HISTORICO, *disponibles]


def periodo_elegido(clave: str = "periodo_activo") -> str:
    """
    El periodo que el selector tiene puesto, sin dibujarlo.

    Sirve para calcular con el periodo antes del lugar de la página donde
    va el selector: el valor de un widget ya está en `session_state` al
    empezar el rerun.
    """
    disponibles = _periodos_del_selector()
    elegido = st.session_state.get(clave)

    return elegido if elegido in disponibles else agg.HISTORICO


def selector_periodo(clave: str = "periodo_activo") -> str:
    """
    Dibuja el selector de periodo donde se llama y devuelve el elegido.

    Va en la página y no en la barra lateral, que es sólo de iconos.
    Ofrece los periodos con movimientos más el mes en curso, para poder
    empezar a capturar un mes que aún no existe en la base.
    """
    disponibles = _periodos_del_selector()
    indice = disponibles.index(periodo_elegido(clave))

    return st.selectbox(
        "Periodo",
        disponibles,
        index=indice,
        format_func=agg.etiqueta_periodo,
        key=clave,
        help="Histórico es todo lo registrado. Elige un mes para filtrar.",
        width=240,
    )


def opciones_periodo(extra: str | None = None) -> list[str]:
    """Lista de periodos para selectores fuera de la barra lateral."""
    servicios = obtener_servicios()
    periodos = servicios.analytics.periodos_disponibles()

    actual = agg.periodo_de(date.today())
    for candidato in (actual, extra):
        if candidato and candidato not in periodos:
            periodos.insert(0, candidato)

    return periodos


# ── Gráficos ─────────────────────────────────────────────


def grafico_tendencia(tendencia: pd.DataFrame) -> alt.Chart:
    """
    Línea de ingresos, gastos y ahorro por mes.

    Tres series sobre un solo eje: comparar magnitudes de la misma unidad
    en un eje compartido es justo lo que un segundo eje arruinaría.
    """
    largo = tendencia.melt(
        id_vars=["periodo", "etiqueta"],
        value_vars=["ingresos", "gastos", "ahorro_inversion"],
        var_name="serie",
        value_name="monto",
    )
    largo["serie"] = largo["serie"].map(
        {
            "ingresos": "Ingresos",
            "gastos": "Gastos",
            "ahorro_inversion": "Ahorro e inversión",
        }
    )
    p = tema.paleta()

    return (
        alt.Chart(largo)
        .mark_line(strokeWidth=2.2, point=alt.OverlayMarkDef(size=42, filled=True))
        .encode(
            x=alt.X("periodo:O", title=None, axis=alt.Axis(labelAngle=-45)),
            y=alt.Y("monto:Q", title=None),
            color=alt.Color(
                "serie:N",
                title=None,
                scale=alt.Scale(
                    domain=["Ingresos", "Gastos", "Ahorro e inversión"],
                    range=[p.serie_1, p.serie_2, p.serie_3],
                ),
                legend=alt.Legend(orient="top"),
            ),
            tooltip=[
                alt.Tooltip("etiqueta:N", title="Mes"),
                alt.Tooltip("serie:N", title="Serie"),
                alt.Tooltip("monto:Q", title="Monto", format=",.0f"),
            ],
        )
        .properties(height=ALTURA_GRAFICO)
    )


def grafico_barras(
    datos: pd.DataFrame,
    dimension: str,
    medida: str,
    titulo_dimension: str,
    titulo_medida: str,
    horizontal: bool = True,
) -> alt.Chart:
    """
    Barras de una sola serie: todas del mismo color.

    Teñir cada barra según su tamaño duplicaría lo que ya dice su longitud
    y gastaría el único canal libre que queda.
    """
    eje_categoria = alt.Axis(labelLimit=180, domain=False, ticks=False)

    if horizontal:
        codificacion = {
            "y": alt.Y(
                f"{dimension}:N",
                title=titulo_dimension,
                sort="-x",
                axis=eje_categoria,
            ),
            "x": alt.X(f"{medida}:Q", title=None),
        }
    else:
        codificacion = {
            "x": alt.X(
                f"{dimension}:N",
                title=titulo_dimension,
                sort="-y",
                axis=eje_categoria,
            ),
            "y": alt.Y(f"{medida}:Q", title=None),
        }

    return (
        alt.Chart(datos)
        .mark_bar(color=tema.paleta().serie_1, cornerRadius=3, size=17)
        .encode(
            **codificacion,
            tooltip=[
                alt.Tooltip(f"{dimension}:N", title=titulo_dimension),
                alt.Tooltip(f"{medida}:Q", title=titulo_medida, format=",.0f"),
            ],
        )
        .properties(height=ALTURA_GRAFICO)
    )


def grafico_presupuesto(presupuesto: pd.DataFrame) -> alt.Chart:
    """
    Presupuesto activo contra gasto real, por categoría.

    Dos medidas de la misma unidad, en barras agrupadas sobre un solo eje.
    """
    largo = presupuesto.melt(
        id_vars=["categoria"],
        value_vars=["presupuesto_activo", "gasto_del_mes"],
        var_name="serie",
        value_name="monto",
    )
    largo["serie"] = largo["serie"].map(
        {"presupuesto_activo": "Presupuesto", "gasto_del_mes": "Gasto"}
    )
    p = tema.paleta()

    return (
        alt.Chart(largo)
        .mark_bar(cornerRadius=3, size=11)
        .encode(
            y=alt.Y(
                "categoria:N",
                title=None,
                sort="-x",
                axis=alt.Axis(labelLimit=180, domain=False, ticks=False),
            ),
            x=alt.X("monto:Q", title=None),
            yOffset=alt.YOffset("serie:N"),
            color=alt.Color(
                "serie:N",
                title=None,
                scale=alt.Scale(
                    domain=["Presupuesto", "Gasto"],
                    range=[p.serie_1, p.serie_2],
                ),
                legend=alt.Legend(orient="top"),
            ),
            tooltip=[
                alt.Tooltip("categoria:N", title="Categoría"),
                alt.Tooltip("serie:N", title=None),
                alt.Tooltip("monto:Q", title="Monto", format=",.0f"),
            ],
        )
        .properties(height=max(ALTURA_GRAFICO, 26 * len(presupuesto)))
    )


def grafico_calendario(calendario: pd.DataFrame) -> alt.Chart:
    """Gasto por día del mes; los días en cero se ven como huecos."""
    return (
        alt.Chart(calendario)
        .mark_bar(color=tema.paleta().serie_1, cornerRadius=3, size=11)
        .encode(
            x=alt.X(
                "dia:O",
                title="Día del mes",
                axis=alt.Axis(domain=False, ticks=False, labelOverlap=True),
            ),
            y=alt.Y("gasto:Q", title=None),
            tooltip=[
                alt.Tooltip("dia:O", title="Día"),
                alt.Tooltip("gasto:Q", title="Gasto", format=",.0f"),
            ],
        )
        .properties(height=220)
    )


def grafico_patrimonio(cierres: pd.DataFrame) -> alt.Chart:
    """Evolución del patrimonio neto: una sola serie, sin leyenda."""
    p = tema.paleta()

    return (
        alt.Chart(cierres)
        .mark_line(
            color=p.serie_1,
            strokeWidth=2.2,
            point=alt.OverlayMarkDef(size=48, filled=True, color=p.serie_1),
        )
        .encode(
            x=alt.X("periodo:O", title=None, axis=alt.Axis(labelAngle=-45)),
            y=alt.Y("patrimonio_neto:Q", title=None),
            tooltip=[
                alt.Tooltip("periodo:N", title="Periodo"),
                alt.Tooltip("patrimonio_neto:Q", title="Patrimonio", format=",.0f"),
                alt.Tooltip("cambio_mensual:Q", title="Cambio", format=",.0f"),
            ],
        )
        .properties(height=ALTURA_GRAFICO)
    )


def grafico_saldo_proyectado(flujo: pd.DataFrame) -> alt.Chart:
    """
    El saldo día a día según el plan: una sola serie, sin leyenda.

    Va en escalón porque el saldo no se desliza entre dos fechas: cambia
    el día que algo entra o sale. El cero es una regla del eje, no una
    serie; los días que quedan por debajo se marcan con el color de error
    y lo dicen también el tooltip y la tabla, así que nunca es sólo el
    color. La única etiqueta directa es el cierre, que es la cifra que
    importa.
    """
    p = tema.paleta()

    # Un punto por día, con lo que se movió ese día, para el tooltip.
    por_dia = (
        flujo.assign(movimiento=flujo["concepto"])
        .groupby("fecha", as_index=False)
        .agg(
            entra=("entra", "sum"),
            sale=("sale", "sum"),
            saldo=("saldo", "last"),
            movimiento=("movimiento", lambda c: " · ".join(c)),
        )
    )
    por_dia["fecha"] = pd.to_datetime(por_dia["fecha"])
    por_dia["negativo"] = por_dia["saldo"] < 0

    base = alt.Chart(por_dia).encode(
        x=alt.X(
            "fecha:T",
            title=None,
            axis=alt.Axis(format="%d %b", labelOverlap=True, grid=False),
        )
    )
    cursor = alt.selection_point(
        fields=["fecha"], nearest=True, on="pointerover", empty=False
    )

    linea = base.mark_line(
        interpolate="step-after", strokeWidth=2, color=p.serie_1
    ).encode(y=alt.Y("saldo:Q", title=None, axis=alt.Axis(format=",.0f")))
    cero = (
        alt.Chart(pd.DataFrame({"y": [0]}))
        .mark_rule(color=p.eje, strokeWidth=1)
        .encode(y="y:Q")
    )
    rojos = (
        base.transform_filter(alt.datum.negativo)
        .mark_point(size=64, filled=True, color=p.error, opacity=1)
        .encode(y="saldo:Q")
    )
    tooltip = [
        alt.Tooltip("fecha:T", title="Día", format="%d/%m/%Y"),
        alt.Tooltip("saldo:Q", title="Saldo al cerrar el día", format=",.2f"),
        alt.Tooltip("entra:Q", title="Entra", format=",.2f"),
        alt.Tooltip("sale:Q", title="Sale", format=",.2f"),
        alt.Tooltip("movimiento:N", title="Qué"),
    ]
    # Blancos más grandes que la marca: se atina con el cursor sin tener
    # que caer justo en la línea.
    blanco = (
        base.mark_point(size=400, opacity=0)
        .encode(y="saldo:Q", tooltip=tooltip)
        .add_params(cursor)
    )
    regla = base.mark_rule(color=p.texto_tenue, strokeWidth=1).encode(
        opacity=alt.condition(cursor, alt.value(0.6), alt.value(0))
    )
    foco = base.mark_point(size=90, filled=True, color=p.serie_1).encode(
        y="saldo:Q",
        opacity=alt.condition(cursor, alt.value(1), alt.value(0)),
    )
    cierre = (
        base.transform_window(
            orden="rank()", sort=[alt.SortField("fecha", "descending")]
        )
        .transform_filter(alt.datum.orden == 1)
        .mark_text(align="right", dx=-6, dy=-12, fontWeight="bold")
        .encode(y="saldo:Q", text=alt.Text("saldo:Q", format="$,.0f"))
    )

    return (cero + linea + rojos + regla + foco + blanco + cierre).properties(
        height=ALTURA_GRAFICO
    )


def tabla_equivalente(datos: pd.DataFrame, etiqueta: str = "Ver los datos") -> None:
    """
    Muestra la tabla que acompaña a cada gráfico.

    El color y la posición nunca son la única vía para leer un valor: aquí
    están los mismos números en texto.
    """
    with st.expander(etiqueta, icon=":material/table_rows:"):
        st.dataframe(datos, hide_index=True)


# ── Mensajes ─────────────────────────────────────────────


def sin_datos(mensaje: str = "No hay movimientos en este periodo.") -> None:
    """Estado vacío uniforme, con la salida a la mano."""
    st.info(
        f"{mensaje} Captura uno en **Movimientos** para empezar.",
        icon=":material/info:",
    )


def reportar_error(error: Exception) -> None:
    """Muestra un error de validación como mensaje, no como traza."""
    st.error(str(error), icon=":material/error:")


# ── Aviso de posible duplicado ───────────────────────────
#
# El mismo cobro puede entrar dos veces: capturado a mano y
# otra vez al importar el estado de cuenta, o desde dos
# documentos distintos —Mercado Pago y el banco que lo
# liquida—, donde cada uno le pone su propio folio y la
# deduplicación por folio no los reconoce como el mismo.
# Fecha y monto sí, y por eso el aviso se dibuja mientras se
# captura: es cuando todavía se puede no duplicar.
#
# El aviso no decide nada. Dos cafés iguales el mismo día son
# dos gastos legítimos, así que sólo enseña qué hay y deja
# mirarlo de cerca en Movimientos.


#: Lo que «Ver más» deja pedido en la sesión: qué mirar, y que se abra
#: la vista de explorar, donde se mira.
FOCO_PARECIDOS = "foco_parecidos"
ABRIR_EXPLORAR = "abrir_explorar"

#: A dónde lleva «Ver más» desde la captura o la importación: la página de
#: movimientos abierta directamente, que es la vista de explorar.
PAGINA_MOVIMIENTOS = Path(__file__).resolve().parent / "app_pages" / "movimientos.py"

#: Las dos vistas de movimientos. Abierta directamente, la página es la de
#: explorar; Registrar la ejecuta con la de captura, junto a la importación.
VISTA_REGISTRAR = "registrar"
VISTA_EXPLORAR = "explorar"

#: Cuántos parecidos se enumeran en el aviso antes de resumir.
_PARECIDOS_A_LA_VISTA = 3


@st.cache_data(ttl="2m", max_entries=64, show_spinner=False)
def _cargar_parecidos(
    fecha: date, monto: float, excluir: tuple[int, ...], version: int
) -> pd.DataFrame:
    """Busca lo registrado que se parece; `version` fuerza el recálculo."""
    return obtener_servicios().movimientos.parecidos(
        fecha, monto, excluir=list(excluir)
    )


def buscar_parecidos(
    fecha: date | None, monto: float, excluir: Iterable[int] = ()
) -> pd.DataFrame:
    """
    Devuelve lo ya registrado con la misma fecha y el mismo monto.

    Se llama en cada rerun mientras se captura, así que va cacheada: lo
    que cambia entre pulsación y pulsación es casi siempre otro campo.
    """
    if fecha is None or not monto or monto <= 0:
        return pd.DataFrame()

    return _cargar_parecidos(
        fecha, round(float(monto), 2), tuple(sorted(excluir)), version_datos()
    )


def _resumir(fila: pd.Series) -> str:
    """Una línea que baste para reconocer el movimiento sin abrirlo."""
    partes = [
        f"**{int(fila['id'])}**",
        f"{fila['fecha']:%d/%m/%Y}",
        str(fila["tipo"]),
        moneda(float(fila["monto"]), decimales=2),
    ]

    descripcion = str(fila["descripcion"] or fila["descripcion_banco"] or "").strip()
    if descripcion:
        partes.append(descripcion)

    cuenta = str(fila["cuenta"] or "")
    if fila["cuenta_destino"]:
        cuenta += f" → {fila['cuenta_destino']}"
    if cuenta:
        partes.append(cuenta)

    # El folio es justo lo que no cuadra cuando el duplicado viene de otro
    # documento, así que se enseña: ver dos folios distintos para el mismo
    # cobro explica por qué la importación no lo había cazado.
    if str(fila["referencia_externa"] or "").strip():
        partes.append(f"folio `{fila['referencia_externa']}`")

    return " · ".join(partes)


def avisar_parecidos(
    fecha: date | None,
    monto: float,
    *,
    clave: str,
    excluir: Iterable[int] = (),
    en_movimientos: bool = False,
    al_salir: Callable[[], None] | None = None,
) -> pd.DataFrame:
    """
    Avisa si lo que se está capturando ya parece estar registrado.

    Parameters
    ----------
    fecha, monto : date or None, float
        Lo capturado hasta ahora. Sin monto no hay nada que comparar.
    clave : str
        Sufijo único de los widgets: el aviso se dibuja en varias
        pantallas y en varias líneas de la misma.
    excluir : iterable of int
        Ids que no cuentan como duplicado: el movimiento que se edita, o
        el que esta misma línea del documento ya guardó.
    en_movimientos : bool
        True si el aviso se dibuja en la vista de explorar, donde «Ver
        más» no navega: sólo vuelve a dibujar la tabla con los parecidos.
    al_salir : callable, optional
        Se ejecuta antes de navegar, para que quien esté a media
        captura pueda dejar su avance a salvo.

    Returns
    -------
    pandas.DataFrame
        Los parecidos encontrados, vacío si no hay ninguno.
    """
    parecidos = buscar_parecidos(fecha, monto, excluir)
    if parecidos.empty:
        return parecidos

    cuantos = len(parecidos)
    with st.container(border=True):
        st.warning(
            f"**Posible duplicado** · ya hay {cuantos} "
            f"movimiento{'s' if cuantos > 1 else ''} por "
            f"{moneda_md(float(monto), decimales=2)} con esta fecha "
            "(o un día antes o después).",
            icon=":material/content_copy:",
        )

        for _, fila in parecidos.head(_PARECIDOS_A_LA_VISTA).iterrows():
            st.markdown(_resumir(fila))

        if cuantos > _PARECIDOS_A_LA_VISTA:
            st.caption(f"y {cuantos - _PARECIDOS_A_LA_VISTA} más")

        st.caption("Si es otro movimiento distinto, sigue adelante: esto sólo avisa.")

        if st.button(
            "Ver más",
            key=f"ver_parecidos_{clave}",
            icon=":material/open_in_new:",
            help=(
                "Abre estos movimientos en «Explorar», donde "
                "puedes revisarlos uno por uno."
            ),
        ):
            enfocar_parecidos(fecha, monto, excluir)
            if al_salir is not None:
                al_salir()
            if en_movimientos:
                st.rerun()
            st.switch_page(str(PAGINA_MOVIMIENTOS))

    return parecidos


def enfocar_parecidos(
    fecha: date | None, monto: float, excluir: Iterable[int] = ()
) -> None:
    """
    Deja pedido que movimientos enseñe estos parecidos y nada más.

    Va por `session_state` y no por la pestaña directamente porque el
    aviso se dibuja dentro de ella: para entonces el widget de las
    pestañas ya existe y Streamlit no deja tocar su estado. La página lo
    recoge al principio del rerun siguiente, antes de crearlo.
    """
    st.session_state[FOCO_PARECIDOS] = {
        "fecha": fecha,
        "monto": round(float(monto), 2),
        "excluir": [int(identificador) for identificador in excluir],
    }
    st.session_state[ABRIR_EXPLORAR] = True
