import SwiftUI

/// La carátula: el saludo, lo que queda del mes en grande y de dónde sale.
///
/// El anillo dice qué parte de lo que tienes este mes sigue libre después de
/// pagar. Todo se toca para ver su desglose.
struct Portada: View {
    let datos: Inicio
    @State private var abierta: Cifra?
    @State private var dibujado = false
    @Environment(\.accessibilityReduceMotion) private var sinMovimiento

    private func cifra(_ clave: String) -> Cifra? { datos.cifras.first { $0.clave == clave } }

    /// Lo libre entre todo lo del mes; nada si no alcanza.
    private var libre: Double {
        let queda = cifra("queda")?.monto ?? 0, pagar = cifra("por_pagar")?.monto ?? 0
        guard queda > 0, queda + pagar > 0 else { return 0 }
        return queda / (queda + pagar)
    }

    private var saludo: String {
        switch Calendar.current.component(.hour, from: .now) {
        case 5..<12: "Buenos días"
        case 12..<19: "Buenas tardes"
        default: "Buenas noches"
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            VStack(alignment: .leading, spacing: 2) {
                Text(saludo).font(.system(.largeTitle, design: .rounded).weight(.semibold))
                Text(Date.now.formatted(.dateTime.weekday(.wide).day().month(.wide).locale(Formato.localidad)).capitalizandoInicial)
                    .font(.subheadline).foregroundStyle(Tema.tenue)
            }
            if let queda = cifra("queda") { principal(queda) }
            HStack(spacing: 10) {
                ficha("ingreso", "Entra", "arrow.down.left", Tema.menta)
                ficha("disponible", "Tienes hoy", "wallet.bifold", Tema.cielo)
                ficha("por_pagar", "Por pagar", "arrow.up.right", Tema.durazno)
            }
            // Los vales van aparte y no están en ninguna de las cifras.
            if let detalle = cifra("disponible")?.detalle, detalle.contains("vales") {
                Text(detalle.capitalizandoInicial).font(.footnote).foregroundStyle(Tema.tenue)
            }
        }
        .padding(.top, 4)
        .sheet(item: $abierta) { DesgloseView(cifra: $0) }
        .onAppear {
            if sinMovimiento { dibujado = true } else { withAnimation(.smooth(duration: 0.9)) { dibujado = true } }
        }
    }

    private func principal(_ queda: Cifra) -> some View {
        let alcanza = queda.tono != "malo"
        return Button { abierta = queda } label: {
            HStack(spacing: 16) {
                VStack(alignment: .leading, spacing: 6) {
                    Text(queda.titulo).font(.subheadline).foregroundStyle(Tema.tenue)
                    Text(Formato.pesos(queda.monto))
                        .font(.system(size: 38, weight: .semibold, design: .rounded)).monospacedDigit()
                        .minimumScaleFactor(0.5).lineLimit(1)
                    Label(queda.detalle, systemImage: alcanza ? "checkmark.circle.fill" : "xmark.circle.fill")
                        .font(.footnote).foregroundStyle(alcanza ? Tema.bueno : Tema.malo)
                }
                Spacer(minLength: 0)
                anillo(alcanza)
            }
            .padding(20)
            .frame(maxWidth: .infinity, alignment: .leading)
            .vidrio(radio: 28, brillo: alcanza ? Tema.lavanda : Tema.malo)
            .contentShape(.rect(cornerRadius: 28))
        }
        .buttonStyle(.plain)
        .accessibilityElement(children: .combine)
        .accessibilityHint("Muestra de dónde sale")
    }

    private func anillo(_ alcanza: Bool) -> some View {
        ZStack {
            Circle().stroke(Tema.realce, lineWidth: 6)
            Circle().trim(from: 0, to: dibujado ? libre : 0)
                .stroke(
                    AngularGradient(colors: [Tema.lavanda, Tema.menta], center: .center, startAngle: .zero, endAngle: .degrees(360 * max(libre, 0.01))),
                    style: .init(lineWidth: 6, lineCap: .round)
                )
                .rotationEffect(.degrees(-90))
            VStack(spacing: 0) {
                Text(Formato.porcentaje(libre)).font(.system(.subheadline, design: .rounded).weight(.semibold)).monospacedDigit()
                Text("libre").font(.caption2).foregroundStyle(Tema.tenue)
            }
        }
        .frame(width: 74, height: 74)
    }

    @ViewBuilder private func ficha(_ clave: String, _ titulo: String, _ simbolo: String, _ color: Color) -> some View {
        if let cifra = cifra(clave) {
            Button { abierta = cifra } label: {
                VStack(alignment: .leading, spacing: 8) {
                    Insignia(simbolo: simbolo, color: color, lado: 28)
                    VStack(alignment: .leading, spacing: 2) {
                        Text(Formato.pesos(cifra.monto, centavos: false))
                            .font(.system(.callout, design: .rounded).weight(.semibold)).monospacedDigit()
                            .minimumScaleFactor(0.6).lineLimit(1)
                        Text(titulo).font(.caption).foregroundStyle(Tema.tenue).lineLimit(1).minimumScaleFactor(0.8)
                    }
                }
                .padding(12)
                .frame(maxWidth: .infinity, alignment: .leading)
                .vidrio(radio: 18, brillo: color)
                .contentShape(.rect(cornerRadius: 18))
            }
            .buttonStyle(.plain)
            .accessibilityElement(children: .combine)
            .accessibilityHint("Muestra de dónde sale")
        }
    }
}
