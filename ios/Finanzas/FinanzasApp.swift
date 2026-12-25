import LocalAuthentication
import SwiftUI

@main
struct FinanzasApp: App {
    @State private var servidor = Servidor()

    var body: some Scene {
        WindowGroup {
            Group {
                #if DEBUG
                if PantallaDePrueba.elegida != nil { PantallaDePrueba() } else { Raiz() }
                #else
                Raiz()
                #endif
            }
                .environment(servidor)
                .environment(\.locale, Formato.localidad)
                .preferredColorScheme(.dark)
                .foregroundStyle(Tema.tinta)
                .tint(Tema.acento)
        }
    }
}

/// Decide qué se ve: la conexión, el candado o la app.
struct Raiz: View {
    @Environment(Servidor.self) private var servidor
    @Environment(\.scenePhase) private var fase
    @AppStorage("candado") private var candado = false
    @State private var abierto = false

    var body: some View {
        ZStack {
            if !servidor.configurado {
                NavigationStack { ConexionView() }
            } else if candado && !abierto {
                Bloqueo { await abrir() }
            } else {
                Pestanas()
            }
            // Que las cifras no queden en la foto del selector de apps.
            if fase != .active && servidor.configurado {
                Aurora(intensidad: 1.6)
                Emblema()
            }
        }
        .fondoDeApp()
        .onChange(of: fase) { _, nueva in
            if nueva == .background { abierto = false }
        }
        // Encender el candado no debe cerrar la app que ya se está usando.
        .onChange(of: candado) { _, puesto in if puesto { abierto = true } }
    }

    private func abrir() async {
        let contexto = LAContext()
        abierto = (try? await contexto.evaluatePolicy(
            .deviceOwnerAuthentication, localizedReason: "Abrir tus finanzas"
        )) ?? false
    }
}

/// El signo de la app en un disco de vidrio: la cara del candado y de la
/// portada que tapa las cifras al salir.
struct Emblema: View {
    var body: some View {
        Image(systemName: "dollarsign")
            .font(.system(size: 44, weight: .semibold, design: .rounded))
            .foregroundStyle(LinearGradient(colors: [Tema.tinta, Tema.lavanda], startPoint: .top, endPoint: .bottom))
            .frame(width: 112, height: 112)
            .vidrio(radio: 56, brillo: Tema.lavanda)
            .accessibilityHidden(true)
    }
}

private struct Bloqueo: View {
    let abrir: () async -> Void

    var body: some View {
        VStack(spacing: 28) {
            Emblema()
            VStack(spacing: 6) {
                Text("Finanzas").font(.title2.weight(.semibold))
                Text("Tus cifras están guardadas").font(.subheadline).foregroundStyle(Tema.tenue)
            }
            Button { Task { await abrir() } } label: {
                Label("Desbloquear", systemImage: "lock.open").fontWeight(.semibold)
                    .foregroundStyle(.white).padding(.horizontal, 22).frame(minHeight: 48)
                    .contentShape(.capsule)
            }
            .buttonStyle(.plain).pastilla(activa: true)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background { Aurora(intensidad: 1.6) }
        .task { await abrir() }
    }
}

enum Pestana: String { case inicio, movimientos, plan, cuentas, mas }

struct Pestanas: View {
    @State private var elegida: Pestana = {
        #if DEBUG
        Pestana(rawValue: ProcessInfo.processInfo.environment["FINANZAS_PESTANA"] ?? "") ?? .inicio
        #else
        .inicio
        #endif
    }()

    var body: some View {
        TabView(selection: $elegida) {
            Tab("Inicio", systemImage: "house", value: Pestana.inicio) { InicioView(ir: { elegida = $0 }) }
            Tab("Movimientos", systemImage: "list.bullet", value: Pestana.movimientos) { MovimientosView() }
            Tab("Plan", systemImage: "checklist", value: Pestana.plan) { PlanView() }
            Tab("Cuentas", systemImage: "building.columns", value: Pestana.cuentas) { CuentasView() }
            Tab("Más", systemImage: "ellipsis", value: Pestana.mas) { MasView() }
        }
    }
}
