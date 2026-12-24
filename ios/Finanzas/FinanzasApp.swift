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
                Tema.fondo.ignoresSafeArea()
                Image(systemName: "dollarsign").font(.system(size: 56, weight: .bold)).foregroundStyle(Tema.acento)
            }
        }
        .background(Tema.fondo)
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

private struct Bloqueo: View {
    let abrir: () async -> Void

    var body: some View {
        VStack(spacing: 20) {
            Image(systemName: "lock.fill").font(.largeTitle).foregroundStyle(Tema.tenue)
            Button("Desbloquear") { Task { await abrir() } }
                .buttonStyle(.borderedProminent).tint(Tema.boton).controlSize(.large)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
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
