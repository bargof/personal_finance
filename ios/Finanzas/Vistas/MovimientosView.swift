import SwiftUI

struct MovimientosView: View {
    @State private var texto = ""
    @State private var filtro = "Todos"
    @State private var capturando = false

    private let filtros = ["Todos", "Gasto", "Ingreso", "Transferencia", "Ahorro", "Inversión", "Por pagar"]

    var body: some View {
        NavigationStack {
            ListaMovimientos(parametros: [
                "texto": texto.isEmpty ? nil : texto,
                "tipo": ["Todos", "Por pagar"].contains(filtro) ? nil : filtro,
                "por_pagar": filtro == "Por pagar" ? "true" : nil,
            ]) {
                Fichas(opciones: filtros.map { ($0, $0) }, elegida: $filtro)
                    .listRowInsets(.init(top: 4, leading: 0, bottom: 4, trailing: 0))
                    .listRowBackground(Color.clear).listRowSeparator(.hidden)
            }
            .searchable(text: $texto, placement: .navigationBarDrawer(displayMode: .always), prompt: "Descripción, empresa, nota…")
            .navigationTitle("Movimientos")
            .toolbar { BotonRegistrar { capturando = true } }
        }
        .sheet(isPresented: $capturando) { CapturaView() }
    }
}

/// Los movimientos por día, de a sesenta; sirve para todos y para una cuenta.
struct ListaMovimientos<Encabezado: View>: View {
    @Environment(Servidor.self) private var servidor
    let parametros: [String: String?]
    var desdeCuenta: Int?
    @ViewBuilder let encabezado: Encabezado

    @State private var movimientos: [Movimiento] = []
    @State private var hayMas = false
    @State private var cargado = false
    @State private var fallo: String?
    @State private var editando: Movimiento?
    @State private var porBorrar: Movimiento?

    private struct Pedido: Equatable { let parametros: [String: String?], version: Int }

    private var dias: [(fecha: String, movimientos: [Movimiento])] {
        Dictionary(grouping: movimientos, by: \.fecha)
            .sorted { $0.key > $1.key }
            .map { ($0.key, $0.value) }
    }

    var body: some View {
        List {
            encabezado
            if let fallo {
                AvisoView(aviso: Aviso(nivel: "error", texto: fallo))
                    .listRowInsets(.init()).listRowBackground(Color.clear)
            }
            if !cargado && fallo == nil {
                ProgressView().frame(maxWidth: .infinity).listRowBackground(Color.clear)
            } else if movimientos.isEmpty && fallo == nil {
                ContentUnavailableView("Nada por aquí", systemImage: "tray", description: Text("Ningún movimiento con ese filtro."))
                    .listRowBackground(Color.clear)
            }
            ForEach(dias, id: \.fecha) { dia in
                Section(Fecha.dia(dia.fecha)) {
                    ForEach(dia.movimientos) { movimiento in fila(movimiento) }
                }
                .textCase(nil)
            }
            if hayMas {
                ProgressView().frame(maxWidth: .infinity).listRowBackground(Color.clear)
                    .id(movimientos.count)
                    .task { await cargar(desde: movimientos.count) }
            }
        }
        .listStyle(.insetGrouped)
        .listSectionSpacing(.compact)
        .scrollContentBackground(.hidden)
        .background(Tema.fondo)
        .refreshable { await Task { await cargar(desde: 0) }.value }
        .task(id: Pedido(parametros: parametros, version: servidor.version)) {
            // Un respiro para no pedir con cada letra que se teclea.
            if cargado { try? await Task.sleep(for: .milliseconds(250)) }
            if !Task.isCancelled { await cargar(desde: 0) }
        }
        .sheet(item: $editando) { CapturaView(movimiento: $0) }
        .confirmationDialog(
            "¿Borrar «\(porBorrar?.titulo ?? "")» por \(Formato.pesos(porBorrar?.monto ?? 0))?",
            isPresented: .init(get: { porBorrar != nil }, set: { if !$0 { porBorrar = nil } }),
            titleVisibility: .visible, presenting: porBorrar
        ) { movimiento in
            Button("Borrar", role: .destructive) { hacer { try await servidor.borrar("movimientos/\(movimiento.id)") } }
        } message: { _ in Text("No se puede deshacer.") }
    }

    private func fila(_ movimiento: Movimiento) -> some View {
        Button { editando = movimiento } label: { FilaMovimiento(movimiento: movimiento, desdeCuenta: desdeCuenta) }
            .buttonStyle(.plain)
            .listRowBackground(Tema.panel)
            .listRowSeparatorTint(Tema.borde)
            .swipeActions(edge: .trailing, allowsFullSwipe: false) {
                Button("Borrar", systemImage: "trash") { porBorrar = movimiento }.tint(Tema.malo)
                Button("Repetir hoy", systemImage: "plus.square.on.square") {
                    hacer {
                        let _: Guardado = try await servidor.escribir(
                            "POST", "movimientos/\(movimiento.id)/duplicado",
                            ["fecha": Fecha.texto(.now)], clave: UUID().uuidString
                        )
                    }
                }
                .tint(Tema.boton)
            }
            .swipeActions(edge: .leading) {
                if movimiento.esAdeudo {
                    Button("Ya lo pagué", systemImage: "checkmark") {
                        hacer {
                            let _: Guardado = try await servidor.escribir(
                                "POST", "movimientos/\(movimiento.id)/pago", ["pagado": true]
                            )
                        }
                    }
                    .tint(.green)
                }
            }
    }

    private func hacer(_ accion: @escaping () async throws -> Void) {
        Task {
            do { try await accion(); fallo = nil } catch { fallo = error.localizedDescription }
        }
    }

    private func cargar(desde: Int) async {
        var pedido = parametros
        pedido["desplazamiento"] = String(desde)
        // Al recargar se trae todo lo que ya estaba a la vista, para no perder el lugar.
        pedido["limite"] = String(desde == 0 ? min(max(movimientos.count, 60), 200) : 60)
        do {
            let pagina: PaginaMovimientos = try await servidor.pedir("movimientos", pedido)
            guard !Task.isCancelled else { return }
            if desde == 0 {
                movimientos = pagina.movimientos
            } else {
                let vistos = Set(movimientos.map(\.id))
                movimientos += pagina.movimientos.filter { !vistos.contains($0.id) }
            }
            (hayMas, cargado, fallo) = (pagina.hayMas, true, nil)
        } catch is CancellationError {
        } catch {
            if !Task.isCancelled { (fallo, hayMas) = (error.localizedDescription, false) }
        }
    }
}
