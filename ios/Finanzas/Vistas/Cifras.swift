import SwiftUI

/// Las cuatro cifras del mes: la que responde «¿alcanza?» en grande y las
/// otras tres debajo. Tocar una enseña de dónde sale.
struct CifrasView: View {
    let cifras: [Cifra]
    @State private var abierta: Cifra?

    private func color(_ tono: String) -> Color {
        switch tono {
        case "bueno": Tema.bueno
        case "malo": Tema.malo
        default: Tema.tenue
        }
    }

    var body: some View {
        VStack(spacing: 10) {
            if let principal = cifras.first {
                boton(principal) {
                    VStack(alignment: .leading, spacing: 4) {
                        Text(principal.titulo).font(.subheadline).foregroundStyle(Tema.tenue)
                        Text(Formato.pesos(principal.monto))
                            .font(.system(size: 36, weight: .semibold))
                            .minimumScaleFactor(0.6).lineLimit(1)
                        Label(principal.detalle, systemImage: principal.tono == "malo" ? "xmark.circle.fill" : "checkmark.circle.fill")
                            .font(.footnote).foregroundStyle(color(principal.tono))
                    }
                }
            }
            Panel(relleno: 0) {
                ForEach(Array(cifras.dropFirst().enumerated()), id: \.element.id) { indice, cifra in
                    if indice > 0 { Separador() }
                    Button { abierta = cifra } label: {
                        HStack(spacing: 8) {
                            FilaMonto(
                                titulo: cifra.titulo, detalle: cifra.detalle,
                                monto: Formato.pesos(cifra.monto), colorDetalle: color(cifra.tono)
                            )
                            Image(systemName: "chevron.right").font(.caption2).foregroundStyle(Tema.tenue)
                        }
                        .padding(.horizontal, 14)
                    }
                    .buttonStyle(.plain)
                }
            }
        }
        .sheet(item: $abierta) { DesgloseView(cifra: $0) }
    }

    private func boton(_ cifra: Cifra, @ViewBuilder contenido: () -> some View) -> some View {
        Button { abierta = cifra } label: { Panel(relleno: 16) { contenido() } }
            .buttonStyle(.plain)
            .accessibilityHint("Muestra de dónde sale")
    }
}

struct DesgloseView: View {
    let cifra: Cifra
    @Environment(\.dismiss) private var cerrar

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 10) {
                    ForEach(cifra.desglose, id: \.self) { seccion in
                        Rotulo(seccion.titulo)
                        if !seccion.renglones.isEmpty {
                            Panel {
                                ForEach(Array(seccion.renglones.enumerated()), id: \.offset) { indice, renglon in
                                    if indice > 0 { Separador() }
                                    FilaMonto(
                                        titulo: renglon.concepto, detalle: renglon.detalle,
                                        monto: Formato.pesos(renglon.monto), fuerte: renglon.total
                                    )
                                }
                            }
                        }
                        if !seccion.nota.isEmpty {
                            Text(seccion.nota).font(.footnote).foregroundStyle(Tema.tenue)
                        }
                    }
                }
                .padding(16)
            }
            .background(Tema.fondo)
            .navigationTitle(cifra.titulo)
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .confirmationAction) { Button("Listo") { cerrar() } } }
        }
        .presentationDetents([.medium, .large])
    }
}
