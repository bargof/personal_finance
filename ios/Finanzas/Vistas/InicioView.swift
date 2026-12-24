import SwiftUI

/// ¿Alcanza este mes?, ¿cuánto tengo?, ¿qué fue lo último?
struct InicioView: View {
    let ir: (Pestana) -> Void
    @State private var capturando = false
    @State private var editando: Movimiento?

    var body: some View {
        NavigationStack {
            Cargador<Inicio, _>(ruta: "inicio") { datos in
                Text(Fecha.dia(datos.hoy) == "Hoy" ? datos.mes.capitalizandoInicial : Fecha.dia(datos.hoy))
                    .font(.subheadline).foregroundStyle(Tema.tenue)
                CifrasView(cifras: datos.cifras)
                ForEach(datos.avisos, id: \.self) { AvisoView(aviso: $0) }

                Rotulo("Tus cuentas hoy")
                Button { ir(.cuentas) } label: {
                    Panel {
                        FilaMonto(titulo: "Tienes", monto: Formato.pesos(datos.balance.activos))
                        Separador()
                        FilaMonto(titulo: "Debes", monto: Formato.pesos(datos.balance.pasivos))
                        Separador()
                        FilaMonto(
                            titulo: "Patrimonio neto", monto: Formato.pesos(datos.balance.patrimonioNeto),
                            color: datos.balance.patrimonioNeto < 0 ? Tema.malo : Tema.tinta, fuerte: true
                        )
                    }
                }
                .buttonStyle(.plain)

                if !datos.metas.isEmpty {
                    Rotulo("Metas")
                    Panel { ForEach(datos.metas.prefix(3)) { MetaFila(meta: $0).padding(.vertical, 7) } }
                }
                if !datos.compras.deseos.isEmpty {
                    Rotulo("¿Es seguro comprarlo?")
                    Panel { ForEach(datos.compras.deseos.prefix(3)) { DeseoFila(deseo: $0).padding(.vertical, 7) } }
                }

                Rotulo("Lo último")
                Panel {
                    ForEach(Array(datos.ultimos.enumerated()), id: \.element.id) { indice, movimiento in
                        if indice > 0 { Separador() }
                        Button { editando = movimiento } label: {
                            FilaMovimiento(movimiento: movimiento).padding(.vertical, 9)
                        }
                        .buttonStyle(.plain)
                    }
                    if datos.ultimos.isEmpty {
                        Text("Aún no registras nada.").foregroundStyle(Tema.tenue)
                    }
                }
            }
            .navigationTitle("¿Cómo voy?")
            .toolbar { BotonRegistrar { capturando = true } }
        }
        .sheet(isPresented: $capturando) { CapturaView() }
        .sheet(item: $editando) { CapturaView(movimiento: $0) }
    }
}

struct BotonRegistrar: ToolbarContent {
    let accion: () -> Void

    var body: some ToolbarContent {
        ToolbarItem(placement: .primaryAction) {
            Button(action: accion) { Label("Registrar", systemImage: "plus").fontWeight(.semibold) }
        }
    }
}

struct MetaFila: View {
    let meta: Meta

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack {
                Text(meta.objetivo)
                Spacer()
                Text(Formato.porcentaje(meta.pctAvance)).monospacedDigit().foregroundStyle(Tema.tenue)
            }
            Barra(avance: meta.pctAvance)
            Text("\(Formato.pesos(meta.acumulado, centavos: false)) de \(Formato.pesos(meta.montoMeta, centavos: false)) · \(meta.estado)")
                .font(.caption).foregroundStyle(Tema.tenue)
        }
        .accessibilityElement(children: .combine)
    }
}

struct DeseoFila: View {
    let deseo: Deseo

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 10) {
            Image(systemName: deseo.seguro ? "checkmark.circle.fill" : "minus.circle")
                .foregroundStyle(deseo.seguro ? Tema.bueno : Tema.tenue)
            VStack(alignment: .leading, spacing: 2) {
                Text(deseo.nombre)
                Text(deseo.seguro ? "te quedarían \(Formato.pesos(deseo.queda))" : deseo.motivo)
                    .font(.caption).foregroundStyle(Tema.tenue)
            }
            Spacer(minLength: 4)
            Text(Formato.pesos(deseo.costo)).monospacedDigit().layoutPriority(1)
        }
        .contentShape(.rect)
        .accessibilityElement(children: .combine)
    }
}
