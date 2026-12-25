import SwiftUI

struct MasView: View {
    var body: some View {
        NavigationStack {
            List {
                Section {
                    NavigationLink { AnalisisView() } label: { Entrada("Análisis", "chart.bar", Tema.lavanda) }
                    NavigationLink { PresupuestoView() } label: { Entrada("Presupuesto", "gauge.with.needle", Tema.cielo) }
                    NavigationLink { FijosView() } label: { Entrada("Fijos y deudas", "calendar", Tema.durazno) }
                }
                .listRowBackground(Tema.panel)
                Section("Objetivos") {
                    NavigationLink { MetasView() } label: { Entrada("Metas", "flag", Tema.menta) }
                    NavigationLink { DeseosView() } label: { Entrada("Lista de deseos", "heart", Tema.rosa) }
                    NavigationLink { ProyectosView() } label: { Entrada("Proyectos", "folder", Tema.cielo) }
                    NavigationLink { SuperView() } label: { Entrada("Lista del súper", "cart", Tema.durazno) }
                }
                .listRowBackground(Tema.panel)
                Section {
                    NavigationLink { ConexionView() } label: { Entrada("Conexión y seguridad", "lock.shield", Tema.tenue) }
                } footer: {
                    Text("Importar estados de cuenta, catálogos y configuración se quedan en la web.")
                }
                .listRowBackground(Tema.panel)
            }
            .scrollContentBackground(.hidden)
            .fondoDeApp()
            .navigationTitle("Más")
        }
    }
}

private struct Entrada: View {
    let titulo, simbolo: String
    let color: Color

    init(_ titulo: String, _ simbolo: String, _ color: Color) {
        (self.titulo, self.simbolo, self.color) = (titulo, simbolo, color)
    }

    var body: some View {
        HStack(spacing: 14) {
            Insignia(simbolo: simbolo, color: color)
            Text(titulo)
        }
        .padding(.vertical, 2)
    }
}

struct ConexionView: View {
    @Environment(Servidor.self) private var servidor
    @AppStorage("candado") private var candado = false
    @State private var direccion = ""
    @State private var token = ""
    @State private var estado: String?
    @State private var desconectando = false

    var body: some View {
        Form {
            Section {
                TextField("https://mi-mac.….ts.net:8443", text: $direccion)
                    .keyboardType(.URL).textContentType(.URL)
                    .textInputAutocapitalization(.never).autocorrectionDisabled()
                SecureField(servidor.configurado ? "Token (vacío: el de ahora)" : "Token", text: $token)
                BotonGuardar(titulo: "Conectar", habilitado: !direccion.isEmpty && (servidor.configurado || !token.isEmpty)) {
                    try await servidor.conectar(direccion: direccion, token: token.isEmpty ? servidor.token : token)
                    (token, estado) = ("", "Conectado.")
                }
            } header: { Text("Tu servidor") } footer: {
                Text(estado ?? "La dirección la da scripts/servir.sh; el token, scripts/token_api.py. Tailscale tiene que estar conectado en este teléfono.")
            }
            .listRowBackground(Tema.panel)
            if servidor.configurado {
                Section {
                    Toggle("Pedir Face ID al abrir", isOn: $candado)
                } footer: { Text("Si Face ID falla, sirve el código del teléfono.") }
                .listRowBackground(Tema.panel)
                Section { Button("Desconectar este teléfono", role: .destructive) { desconectando = true } }
                    .listRowBackground(Tema.panel)
            }
        }
        .scrollContentBackground(.hidden)
        .fondoDeApp()
        .navigationTitle(servidor.configurado ? "Conexión" : "Finanzas")
        .onAppear { if direccion.isEmpty { direccion = servidor.direccion } }
        .confirmationDialog("¿Desconectar?", isPresented: $desconectando, titleVisibility: .visible) {
            Button("Desconectar", role: .destructive) { servidor.desconectar() }
        } message: { Text("Se borra el token de este teléfono. Tus datos siguen en el servidor.") }
    }
}
