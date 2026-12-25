import SwiftUI

/// Vidrio sobre tinta: paneles translúcidos en un fondo casi negro.
///
/// El color va sólo en los detalles —un icono, una barra, un borde—. Lavanda
/// es el acento de siempre; menta, durazno, cielo y rosa distinguen cosas de
/// un vistazo, y nunca dicen solos algo que el texto no diga.
enum Tema {
    static let fondo = Color(hex: 0x0D0E13)
    /// Las capas son blanco translúcido, para que el fondo se asome.
    static let panel = Color.white.opacity(0.055)
    static let realce = Color.white.opacity(0.09)
    static let borde = Color.white.opacity(0.08)
    static let tinta = Color(hex: 0xE6E6EC)
    static let tenue = Color(hex: 0xA0A1AE)

    static let lavanda = Color(hex: 0xA99DFB)
    static let menta = Color(hex: 0x7FD8BE)
    static let durazno = Color(hex: 0xF3B08C)
    static let cielo = Color(hex: 0x8CC4F2)
    static let rosa = Color(hex: 0xE6A0C4)

    static let acento = lavanda
    /// Más oscuro que el acento: encima va texto blanco.
    static let boton = Color(hex: 0x6A5BD6)
    static let bueno = menta
    static let aviso = Color(hex: 0xE9C46A)
    static let malo = Color(hex: 0xF2788A)
    /// Series de gráfica, en orden fijo.
    static let serie1 = lavanda
    static let serie2 = durazno
}

/// El fondo de toda la app: tinta con tres luces muy tenues arriba.
///
/// Es lo que hace que el vidrio parezca vidrio —sobre un color plano no se
/// nota—. Está quieto a propósito: se mira a diario.
struct Aurora: View {
    /// La portada la lleva un poco más viva; el resto apenas se nota.
    var intensidad = 1.0

    var body: some View {
        GeometryReader { marco in
            let ancho = marco.size.width
            ZStack {
                Tema.fondo
                luz(Tema.lavanda, 0.20, .init(x: 0.05, y: 0.0), ancho * 0.95)
                luz(Tema.menta, 0.10, .init(x: 1.0, y: 0.16), ancho * 0.80)
                luz(Tema.durazno, 0.07, .init(x: 0.25, y: 0.62), ancho * 0.90)
            }
        }
        .ignoresSafeArea()
        .accessibilityHidden(true)
    }

    private func luz(_ color: Color, _ opacidad: Double, _ centro: UnitPoint, _ radio: CGFloat) -> some View {
        RadialGradient(
            colors: [color.opacity(opacidad * intensidad), color.opacity(0)],
            center: centro, startRadius: 0, endRadius: max(radio, 1)
        )
    }
}

extension View {
    func fondoDeApp() -> some View { background { Aurora() } }

    /// Una lámina de vidrio esmerilado con la orilla iluminada desde arriba.
    func vidrio(radio: CGFloat = 20, brillo: Color = .white) -> some View {
        background {
            let forma = RoundedRectangle(cornerRadius: radio, style: .continuous)
            forma.fill(.ultraThinMaterial).opacity(0.42)
                .overlay(forma.fill(Tema.panel))
                .overlay(forma.strokeBorder(
                    LinearGradient(
                        colors: [brillo.opacity(0.30), .white.opacity(0.06), .white.opacity(0.03)],
                        startPoint: .topLeading, endPoint: .bottomTrailing
                    ), lineWidth: 0.75
                ))
        }
    }

    /// Una pastilla que se toca: el vidrio del sistema donde lo hay.
    @ViewBuilder func pastilla(activa: Bool) -> some View {
        if #available(iOS 26, *) {
            glassEffect(activa ? .regular.tint(Tema.boton.opacity(0.75)).interactive() : .regular.interactive(), in: .capsule)
        } else {
            background(activa ? AnyShapeStyle(Tema.boton) : AnyShapeStyle(.ultraThinMaterial), in: .capsule)
        }
    }
}

extension Color {
    init(hex: UInt32) {
        self.init(
            .sRGB,
            red: Double((hex >> 16) & 0xFF) / 255,
            green: Double((hex >> 8) & 0xFF) / 255,
            blue: Double(hex & 0xFF) / 255
        )
    }
}

enum Formato {
    static let localidad = Locale(identifier: "es_MX")

    /// «$1,234.56»; sin centavos donde sólo importa el tamaño.
    static func pesos(_ monto: Double, centavos: Bool = true) -> String {
        let digitos = centavos ? 2 : 0
        // Sin esto, -0.001 se lee «-$0.00».
        let escala = centavos ? 100.0 : 1.0
        let limpio = (abs(monto) * escala).rounded() / escala
        let texto = limpio.formatted(
            .number.precision(.fractionLength(digitos)).grouping(.automatic).locale(localidad)
        )
        return (monto < 0 && limpio > 0 ? "-$" : "$") + texto
    }

    /// Para ejes: «$12k».
    static func corto(_ monto: Double) -> String {
        let absoluto = abs(monto)
        let signo = monto < 0 ? "-" : ""
        if absoluto >= 1_000_000 { return "\(signo)$\((absoluto / 1_000_000).formatted(.number.precision(.fractionLength(0...1))))M" }
        if absoluto >= 1_000 { return "\(signo)$\((absoluto / 1_000).formatted(.number.precision(.fractionLength(0...1))))k" }
        return "\(signo)$\(Int(absoluto))"
    }

    static func porcentaje(_ proporcion: Double) -> String {
        "\(Int((proporcion * 100).rounded()))%"
    }

    /// Lo que se teclea como monto: acepta coma o punto decimal.
    static func monto(de texto: String) -> Double? {
        var limpio = texto.filter { $0.isNumber || $0 == "." || $0 == "," || $0 == "-" }
        if limpio.contains(".") {
            limpio = limpio.replacingOccurrences(of: ",", with: "")
        } else {
            limpio = limpio.replacingOccurrences(of: ",", with: ".")
        }
        return Double(limpio)
    }

    /// Un monto para editarlo: sin símbolo ni ceros de más.
    static func editable(_ monto: Double) -> String {
        monto == monto.rounded() ? String(Int(monto)) : String(format: "%.2f", monto)
    }
}

/// Las fechas viajan como «2026-12-23», sin hora ni zona.
enum Fecha {
    private static func hacer(_ patron: String) -> DateFormatter {
        let formato = DateFormatter()
        formato.calendar = Calendar(identifier: .gregorian)
        formato.locale = patron == "yyyy-MM-dd" ? Locale(identifier: "en_US_POSIX") : Formato.localidad
        formato.dateFormat = patron
        return formato
    }

    private static let iso = hacer("yyyy-MM-dd")
    private static let larga = hacer("EEEE d 'de' MMMM")
    private static let conAnio = hacer("d MMM yyyy")
    private static let breve = hacer("d MMM")

    static func de(_ texto: String?) -> Date? { texto.flatMap { iso.date(from: String($0.prefix(10))) } }
    static func texto(_ fecha: Date) -> String { iso.string(from: fecha) }
    static func corta(_ texto: String?) -> String { de(texto).map { breve.string(from: $0) } ?? "" }

    /// Como `corta`, con el año cuando no es el de hoy.
    static func cortaConAnio(_ texto: String) -> String {
        guard let fecha = de(texto) else { return texto }
        return (Calendar.current.isDate(fecha, equalTo: .now, toGranularity: .year) ? breve : conAnio).string(from: fecha)
    }

    static func dia(_ texto: String) -> String {
        guard let fecha = de(texto) else { return texto }
        if Calendar.current.isDateInToday(fecha) { return "Hoy" }
        if Calendar.current.isDateInYesterday(fecha) { return "Ayer" }
        let mismoAnio = Calendar.current.isDate(fecha, equalTo: .now, toGranularity: .year)
        return (mismoAnio ? larga : conAnio).string(from: fecha).capitalizandoInicial
    }
}

extension String {
    var capitalizandoInicial: String { prefix(1).uppercased() + dropFirst() }
}
