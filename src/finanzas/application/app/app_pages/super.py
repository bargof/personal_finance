from __future__ import annotations

import pandas as pd
import streamlit as st

from finanzas.application.app.components import (
    moneda,
    obtener_servicios,
    reportar_error,
)

# ═══════════════════════════════════════════════════════════
# Lista del súper
#
# Una plantilla: lo que se compra siempre, con lo que suele
# costar. En el plan se elige con su total, se le pone fecha y
# con qué se paga; la plantilla queda igual para la próxima.
# ═══════════════════════════════════════════════════════════

NUEVA = 0

servicios = obtener_servicios()
listas = {lista["id"]: lista for lista in servicios.compras.listas()}

st.title("Lista del súper")
st.caption(
    "Lo que compras siempre y lo que suele costar. Para ponerle fecha y cuenta, "
    "elígela en **Pagos → El plan**."
)

elegida = NUEVA
if listas:
    elegida = st.segmented_control(
        "Lista",
        [*listas, NUEVA],
        format_func=lambda i: listas[i]["nombre"] if i else "+ Nueva",
        default=next(iter(listas)),
        label_visibility="collapsed",
        key="super_elegida",
    )
    if elegida is None:
        elegida = next(iter(listas))
lista = listas.get(elegida, {"nombre": "", "articulos": []})

with st.container(border=True):
    nombre = st.text_input(
        "Nombre",
        value=lista["nombre"],
        placeholder="Súper de la quincena",
        key=f"super_nombre_{elegida}",
    )
    articulos = st.data_editor(
        pd.DataFrame(lista["articulos"], columns=["nombre", "cantidad", "precio"])
        .astype({"nombre": "object", "cantidad": float, "precio": float})
        .reset_index(drop=True),
        num_rows="dynamic",
        hide_index=True,
        width="stretch",
        key=f"super_articulos_{elegida}",
        column_config={
            "nombre": st.column_config.TextColumn("Artículo", width="large"),
            "cantidad": st.column_config.NumberColumn(
                "Cantidad", min_value=0.0, default=1.0, format="%g"
            ),
            "precio": st.column_config.NumberColumn(
                "Precio", min_value=0.0, format="$%.2f"
            ),
        },
    )
    total = float(
        (articulos["cantidad"].fillna(1.0) * articulos["precio"].fillna(0.0)).sum()
    )
    st.metric("Total aproximado", moneda(total, decimales=2))

    with st.container(horizontal=True):
        if st.button("Guardar lista", type="primary", icon=":material/save:"):
            try:
                servicios.compras.guardar_lista(
                    nombre, articulos.to_dict("records"), elegida or None
                )
            except ValueError as error:
                reportar_error(error)
            else:
                # El editor recuerda los cambios sobre la lista de antes; al
                # soltarlos se vuelve a llenar con la guardada.
                st.session_state.pop(f"super_articulos_{elegida}", None)
                st.session_state.pop(f"super_nombre_{elegida}", None)
                st.toast("Lista guardada.", icon=":material/check_circle:")
                st.rerun()
        if elegida and st.button("Borrar lista", icon=":material/delete:"):
            servicios.compras.eliminar_lista(elegida)
            st.session_state.pop("super_elegida", None)
            st.rerun()
