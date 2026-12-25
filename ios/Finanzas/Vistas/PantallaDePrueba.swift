#if DEBUG
import SwiftUI

/// Abre una pantalla interna de una vez, para revisarla en el simulador:
/// `SIMCTL_CHILD_FINANZAS_PANTALLA=analisis xcrun simctl launch …`.
/// No existe en la versión que se instala en el teléfono con Release.
struct PantallaDePrueba: View {
    static let elegida = ProcessInfo.processInfo.environment["FINANZAS_PANTALLA"]

    var body: some View {
        if Self.elegida == "registrar" { CapturaView() } else {
            NavigationStack {
                switch Self.elegida {
                case "analisis": AnalisisView()
                case "presupuesto": PresupuestoView()
                case "fijos": FijosView()
                case "metas": MetasView()
                case "deseos": DeseosView()
                case "proyectos": ProyectosView()
                case "super": SuperView()
                default: ConexionView()
                }
            }
        }
    }
}
#endif
