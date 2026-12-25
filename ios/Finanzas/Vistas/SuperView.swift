import SwiftUI

/// Las listas del súper: plantillas que se ponen en el plan con su fecha.
struct SuperView: View {
    @State private var editando: ListaSuper?
    @State private var planeando: ListaSuper?
    @State private var creando = false

    var body: some View {
        Cargador<[ListaSuper], _>(ruta: "listas") { listas in
            if listas.isEmpty {
                ContentUnavailableView("Sin listas", systemImage: "cart", description: Text("Arma una con lo que compras siempre: botón +."))
            }
            ForEach(listas) { lista in
                Panel {
                    HStack(spacing: 12) {
                        Insignia(simbolo: "cart", color: Tema.durazno)
                        VStack(alignment: .leading, spacing: 2) {
                            Text(lista.nombre).fontWeight(.semibold)
                            Text("\(lista.articulos.count) artículo\(lista.articulos.count == 1 ? "" : "s")").font(.caption).foregroundStyle(Tema.tenue)
                        }
                        Spacer(minLength: 4)
                        Text(Formato.pesos(lista.total)).monospacedDigit().fontWeight(.semibold)
                    }
                    if !lista.articulos.isEmpty {
                        Separador().padding(.vertical, 10)
                        DisclosureGroup("Artículos") {
                            ForEach(Array(lista.articulos.enumerated()), id: \.offset) { _, articulo in
                                FilaMonto(
                                    titulo: articulo.nombre,
                                    detalle: articulo.cantidad == 1 ? "" : "\(articulo.cantidad.formatted()) × \(Formato.pesos(articulo.precio))",
                                    monto: Formato.pesos(articulo.cantidad * articulo.precio)
                                )
                            }
                        }
                        .font(.subheadline)
                    }
                    HStack {
                        Button("Planear", systemImage: "calendar.badge.plus") { planeando = lista }
                        Button("Editar", systemImage: "pencil") { editando = lista }
                    }
                    .buttonStyle(.bordered).padding(.top, 12)
                }
            }
        }
        .navigationTitle("Lista del súper")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar { Button("Nueva lista", systemImage: "plus") { creando = true } }
        .sheet(isPresented: $creando) { ListaHoja() }
        .sheet(item: $editando) { ListaHoja(lista: $0) }
        .sheet(item: $planeando) { CompraHoja(inicial: .lista($0.id)) }
    }
}

private struct ListaHoja: View {
    @Environment(Servidor.self) private var servidor
    @Environment(\.dismiss) private var cerrar
    var lista: ListaSuper?

    private struct Renglon: Identifiable {
        let id = UUID()
        var nombre = "", cantidad = "1", precio = ""
        var vacio: Bool { nombre.trimmingCharacters(in: .whitespaces).isEmpty }
        var importe: Double { (Formato.monto(de: cantidad) ?? 1) * (Formato.monto(de: precio) ?? 0) }
    }

    @State private var nombre = ""
    @State private var renglones: [Renglon] = [Renglon()]
    @State private var borrando = false
    @State private var fallo: String?
    @FocusState private var enNombre: UUID?

    var body: some View {
        Hoja(titulo: lista == nil ? "Nueva lista" : "Editar lista", habilitado: !nombre.trimmingCharacters(in: .whitespaces).isEmpty) {
            let cuerpo: [String: Any?] = [
                "nombre": nombre,
                "articulos": renglones.filter { !$0.vacio }.map {
                    ["nombre": $0.nombre, "cantidad": Formato.monto(de: $0.cantidad) ?? 1, "precio": Formato.monto(de: $0.precio) ?? 0] as [String: Any]
                },
            ]
            let _: [ListaSuper] = try await servidor.escribir(lista == nil ? "POST" : "PUT", lista.map { "listas/\($0.id)" } ?? "listas", cuerpo)
        } contenido: {
            Section { TextField("Súper de la quincena", text: $nombre) } header: { Text("Nombre") }
            Section {
                ForEach($renglones) { $renglon in
                    HStack(spacing: 10) {
                        TextField("Artículo", text: $renglon.nombre).focused($enNombre, equals: renglon.id).submitLabel(.next).onSubmit(agregar)
                        TextField("1", text: $renglon.cantidad).frame(width: 40).multilineTextAlignment(.center)
                            .keyboardType(.decimalPad).foregroundStyle(Tema.tenue).accessibilityLabel("Cantidad")
                        TextField("$0", text: $renglon.precio).frame(width: 76).multilineTextAlignment(.trailing)
                            .keyboardType(.decimalPad).monospacedDigit().accessibilityLabel("Precio")
                    }
                }
                .onDelete { renglones.remove(atOffsets: $0) }
                .onMove { renglones.move(fromOffsets: $0, toOffset: $1) }
                Button("Agregar artículo", systemImage: "plus", action: agregar)
            } header: {
                HStack { Text("Artículo"); Spacer(); Text("Cant."); Text("Precio").frame(width: 76, alignment: .trailing) }
            } footer: {
                Text("Total aproximado: \(Formato.pesos(renglones.filter { !$0.vacio }.map(\.importe).reduce(0, +))). El precio es por pieza y puede quedar vacío.")
            }
            if let lista {
                Section { Button("Borrar lista", role: .destructive) { borrando = true } } footer: { Text(fallo ?? "") }
                    .confirmationDialog("¿Borrar «\(lista.nombre)»?", isPresented: $borrando, titleVisibility: .visible) {
                        Button("Borrar", role: .destructive) {
                            Task {
                                do { try await servidor.borrar("listas/\(lista.id)"); cerrar() } catch { fallo = error.localizedDescription }
                            }
                        }
                    } message: { Text("Lo que ya planeaste con ella se queda en el plan.") }
            }
        }
        .onAppear {
            guard let lista, nombre.isEmpty else { return }
            nombre = lista.nombre
            renglones = lista.articulos.map {
                Renglon(nombre: $0.nombre, cantidad: Formato.editable($0.cantidad), precio: $0.precio > 0 ? Formato.editable($0.precio) : "")
            }
        }
    }

    private func agregar() {
        let nuevo = Renglon()
        renglones.append(nuevo)
        enNombre = nuevo.id
    }
}
