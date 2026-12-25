from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import streamlit as st

from finanzas.application.app.theme import (
    alternar_riel,
    aplicar_estilos,
    barra_de_estado,
    marca_lateral,
)
from finanzas.config.logging import setup_logging
from finanzas.config.settings import settings
from finanzas.data.seed import preparar_base

APP_DIR = Path(__file__).resolve().parent
PAGINAS_DIR = APP_DIR / "app_pages"
FAVICON = APP_DIR / "assets" / "favicon.png"


@st.cache_resource
def _arrancar() -> bool:
    """
    Prepara logging y base de datos una sola vez por proceso.

    Deja la aplicación utilizable en un clon recién bajado del repositorio:
    si el archivo SQLite no existe, se crea y se siembra aquí mismo.
    """
    setup_logging(level=settings.log_level, log_file=str(settings.log_file_path))
    preparar_base()

    return True


@dataclass(frozen=True, slots=True)
class Seccion:
    """
    Una entrada de la barra de actividad.

    Agrupa las páginas que se usan juntas: un icono en la barra y, si son
    varias, una pestaña por página arriba del contenido, como los archivos
    abiertos de un editor. `abajo` la separa del resto, al pie de la barra.
    """

    titulo: str
    icono: str
    paginas: tuple[tuple[str, str, str], ...]
    abajo: bool = False


#: Siete entradas en lugar de cuatro secciones con doce páginas. Lo de
#: todos los días arriba —cómo voy, registrar, pagar, cuentas—; lo que
#: se consulta de vez en cuando después; los ajustes al pie.
SECCIONES = (
    Seccion("Inicio", "home", (("streamlit_app.py", "Inicio", "home"),)),
    Seccion(
        "Registrar",
        "edit_note",
        (
            ("registrar.py", "Registrar", "add_notes"),
            ("movimientos.py", "Explorar", "manage_search"),
        ),
    ),
    Seccion(
        "Pagos",
        "event_upcoming",
        (
            ("pagos.py", "El plan", "checklist"),
            ("fijos.py", "Fijos y deudas", "autorenew"),
        ),
    ),
    Seccion(
        "Cuentas",
        "account_balance_wallet",
        (("patrimonio.py", "Saldos y deudas", "account_balance_wallet"),),
    ),
    Seccion(
        "Análisis",
        "insights",
        (
            ("analisis.py", "Análisis", "insights"),
            ("presupuesto.py", "Presupuesto", "savings"),
        ),
    ),
    Seccion(
        "Objetivos",
        "flag",
        (
            ("metas.py", "Metas", "flag"),
            ("proyectos.py", "Proyectos", "folder_special"),
            ("deseos.py", "Lista de deseos", "favorite"),
            ("super.py", "Lista del súper", "shopping_cart"),
        ),
    ),
    Seccion(
        "Ajustes",
        "settings",
        (
            ("configuracion.py", "Configuración", "settings"),
            ("catalogos.py", "Catálogos", "category"),
        ),
        abajo=True,
    ),
)


#: Scripts que no tienen entrada propia: otra página los ejecuta dentro de
#: sí. Importar va en Registrar, junto a la captura a mano; los gastos
#: fijos, en una pestaña de «Fijos y deudas».
INCRUSTADAS = frozenset({"importar.py", "suscripciones.py"})


def _pagina(archivo: str, titulo: str, icono: str, **extra: object) -> st.Page:
    """Una página de la navegación; el inicio vive junto a `main`."""
    ruta = APP_DIR / archivo if archivo == "streamlit_app.py" else PAGINAS_DIR / archivo
    return st.Page(ruta, title=titulo, icon=f":material/{icono}:", **extra)


def _paginas() -> dict[str, list[st.Page]]:
    """Las páginas de cada sección, en orden; la primera del inicio manda."""
    return {
        seccion.titulo: [
            _pagina(archivo, titulo, icono, default=archivo == "streamlit_app.py")
            for archivo, titulo, icono in seccion.paginas
        ]
        for seccion in SECCIONES
    }


def main() -> None:
    """Inicializa la navegación: barra de actividad, pestañas y barra de estado."""
    st.set_page_config(
        page_title="Finanzas personales",
        # El icono propio si está; si no, uno de la tipografía de iconos,
        # para que un clon sin el PNG arranque igual.
        page_icon=str(FAVICON) if FAVICON.exists() else ":material/savings:",
        layout="wide",
        # «auto»: abierta en pantalla ancha —donde es la barra de iconos— y
        # cerrada en el teléfono, donde se abre con el botón de arriba.
        initial_sidebar_state="auto",
    )
    _arrancar()
    aplicar_estilos()

    paginas = _paginas()
    # La navegación de Streamlit queda oculta: la dibuja la barra de
    # actividad, que agrupa por sección y no por página.
    navegacion = st.navigation(
        [pagina for grupo in paginas.values() for pagina in grupo],
        position="hidden",
    )
    actual = next(
        seccion
        for seccion in SECCIONES
        if any(p.url_path == navegacion.url_path for p in paginas[seccion.titulo])
    )

    # Cada sección recuerda en qué pestaña se quedó: volver a «Registrar»
    # regresa a Importar si ahí se estaba, como un editor con sus archivos.
    ultima = st.session_state.setdefault("_ultima_pestana", {})
    ultima[actual.titulo] = navegacion.url_path

    with st.sidebar:
        marca_lateral("Finanzas")
        for seccion in SECCIONES:
            grupo = paginas[seccion.titulo]
            destino = next(
                (p for p in grupo if p.url_path == ultima.get(seccion.titulo)),
                grupo[0],
            )
            clave = "riel_activo" if seccion is actual else "riel"
            if seccion.abajo:
                clave += "_abajo"
            with st.container(key=f"{clave}_{seccion.icono}"):
                st.page_link(
                    destino,
                    label=seccion.titulo,
                    icon=f":material/{seccion.icono}:",
                )
        alternar_riel()

    grupo = paginas[actual.titulo]
    if len(grupo) > 1:
        with st.container(horizontal=True, gap=None, key="pestanas"):
            for pagina in grupo:
                activa = pagina.url_path == navegacion.url_path
                with st.container(
                    key=f"pestana{'_activa' if activa else ''}_{pagina.url_path}",
                    width="content",
                ):
                    st.page_link(pagina, width="content")

    barra_de_estado(actual.titulo, navegacion.title)

    navegacion.run()


"""
Pendientes del proyecto.

Hecho
-----
1. Subcategoría en suscripciones. Se agregó `suscripciones.subcategoria_id`
   y el servicio valida que la subcategoría cuelgue de la categoría elegida:
   el esquema no lo puede exigir porque las dos claves van por separado.
2. IDs de la base. El sembrado usaba `ON CONFLICT DO NOTHING` sobre tablas
   `AUTOINCREMENT`, que reserva el id antes de detectar el conflicto y no lo
   devuelve; corriendo en cada arranque, quemaba ~92 ids por arranque. Ya usa
   `WHERE NOT EXISTS` y sólo siembra cuando el catálogo está vacío.
   `scripts/compactar_ids.py` compactó los ids existentes a 1..N.
3. Monto de las cuentas. `patrimonio.cuenta_id` liga una posición del balance
   con su cuenta del catálogo, sin capturar el nombre dos veces. La página de
   patrimonio avisa qué cuentas activas aún no tienen saldo, para que el
   estado de situación financiera no se lea como completo estando incompleto.

4. Dark mode. El tema vive en `.streamlit/config.toml` y los colores que
   los gráficos reciben explícitos, en `theme.py`, que lee el tema activo
   en cada rerun para que las series sigan al tema.

4b. Gasto devengado. `movimientos.fecha_pago` separa cuándo se incurrió
   el gasto de cuándo salió el dinero: nula significa adeudo generado,
   que consume presupuesto en su mes pero no toca la caja y entra al
   balance como pasivo vía `v_por_pagar`. `estado` sigue respondiendo
   otra pregunta —si el movimiento ocurrió o es una proyección—, y las
   dos son independientes.

5. Lector de estados de cuenta. Cinco formatos en `data/lectores`: los
   dos de Nu —el viejo con categoría, el nuevo con doble fecha—, la
   tarjeta de Mercado Pago en PDF, su cuenta en CSV y la cuenta de BBVA.
   La extracción va por coordenadas y el parser trabaja sobre líneas, así
   que se puede probar sin arrastrar el PDF. El cuadre contra los totales
   del propio documento avisa si se perdió una fila.

5b. Columnas en el lector. BBVA no escribe el signo del importe: lo dice
   la columna en que cae, y el mismo concepto —«PAGO CUENTA DE TERCERO»—
   sirve para lo que entra y para lo que sale. Por eso la línea que sale
   de la extracción (`Fila`) es un `str` que además trae la posición de
   cada palabra: los demás lectores la usan como texto y no se enteran.
   Ese estado trae más que los otros —dos fechas, folio, saldos y el
   conteo de movimientos—, así que además del cuadre por importe se
   contrasta cuántos cargos y abonos declara.

6. Proyectos y lista de deseos. El proyecto agrupa gasto ya hecho y le
   pone tope; el deseo mide lo que falta contra el saldo de las cuentas
   ligadas al balance. El asistente de importación guarda conforme se
   avanza y deja su avance en `importacion_en_curso`, porque
   `session_state` de Streamlit no sobrevive una recarga.

Por hacer
---------
7. El cuarto banco, cuando se pueda sacar el archivo.
8. Clasificación que aprenda: hoy sólo se traduce la categoría que trae
   Nu. Guardando el concepto del banco —que ya va en la nota— se podría
   sugerir la categoría de un comercio visto antes.
9. Pasar base de datos a imac con api de consulta y escritura.
10. Proteger endpoints, base, app.

Además, encontrado al revisar el esquema y aún sin resolver:
- `movimientos` tampoco garantiza que `subcategoria_id` pertenezca a
  `categoria_id`. La UI lo filtra, pero el importador de Excel y la futura
  API no pasan por ahí. La validación ya existe en
  `CatalogosRepository.subcategoria_pertenece_a`; falta llamarla desde
  `MovimientosService`.
- `movimientos.cuenta_destino_id` cierra el traspaso entre cuentas propias.
  `v_flujo_cuentas` lo descompone en dos patas —sale del origen, entra al
  destino— porque por cuenta un traspaso no es neutro aunque lo sea para la
  caja. Es lo que permite registrar el pago de una tarjeta sin volver a
  contar el gasto: se marcan pagados los devengados y se captura el traspaso
  del banco a la tarjeta, que no es gasto.
- Sigue faltando derivar el saldo por cuenta de los movimientos; hoy el
  balance se captura a mano y se liga con `patrimonio.cuenta_id`.
"""
