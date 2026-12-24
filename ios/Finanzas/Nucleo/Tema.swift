import SwiftUI

/// Los mismos colores que la web (`.streamlit/config.toml`): grises neutros,
/// líneas finas y un solo acento azul.
enum Tema {
    static let fondo = Color(hex: 0x1F1F1F)
    static let panel = Color(hex: 0x181818)
    static let realce = Color(hex: 0x2A2A2A)
    static let borde = Color(hex: 0x2B2B2B)
    static let tinta = Color(hex: 0xD4D4D4)
    static let tenue = Color(hex: 0x9D9D9D)
    static let acento = Color(hex: 0x3794FF)
    static let boton = Color(hex: 0x0078D4)
    static let bueno = Color(hex: 0x89D185)
    static let aviso = Color(hex: 0xCCA700)
    static let malo = Color(hex: 0xF85149)
    /// Series de gráfica, en orden fijo.
    static let serie1 = Color(hex: 0x3794FF)
    static let serie2 = Color(hex: 0xD18616)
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
