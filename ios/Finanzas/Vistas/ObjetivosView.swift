import SwiftUI

struct MetasView: View {
    @Environment(Servidor.self) private var servidor
    @State private var creando = false
    @State private var abonando: Meta?

    var body: some View {
        Cargador<[Meta], _>(ruta: "metas") { metas in
            if metas.isEmpty {
                ContentUnavailableView("Sin metas", systemImage: "flag", description: Text("Agrega una con el botón +."))
            }
            ForEach(metas) { meta in
                Panel {
                    MetaFila(meta: meta)
                    if let aporte = meta.aporteNecesario, aporte > 0, let limite = meta.fechaLimite {
                        Text("\(Formato.pesos(aporte, centavos: false)) al mes para llegar el \(Fecha.corta(limite))")
                            .font(.caption).foregroundStyle(Tema.tenue).padding(.top, 2)
                    }
                    Button("Abonar") { abonando = meta }.buttonStyle(.bordered).padding(.top, 10)
                }
            }
        }
        .navigationTitle("Metas")
        .toolbar { Button("Nueva meta", systemImage: "plus") { creando = true } }
        .sheet(isPresented: $creando) { MetaHoja() }
        .sheet(item: $abonando) { AbonoHoja(meta: $0) }
    }
}

private struct AbonoHoja: View {
    @Environment(Servidor.self) private var servidor
    let meta: Meta
    @State private var monto = ""

    var body: some View {
        Hoja(titulo: "Abonar", habilitado: (Formato.monto(de: monto) ?? 0) > 0) {
            let _: [Meta] = try await servidor.escribir("POST", "metas/\(meta.id)/abonos", ["monto": Formato.monto(de: monto)])
        } contenido: {
            Section { CampoMonto(titulo: "Monto", texto: $monto) } header: { Text(meta.objetivo) } footer: {
                Text("Sólo sube el avance de la meta. Si moviste dinero, regístralo también como ahorro.")
            }
        }
        .presentationDetents([.medium])
    }
}

private struct MetaHoja: View {
    @Environment(Servidor.self) private var servidor
    @State private var objetivo = ""
    @State private var monto = ""
    @State private var acumulado = ""
    @State private var conFecha = false
    @State private var fecha = Date.now

    var body: some View {
        Hoja(titulo: "Nueva meta", habilitado: !objetivo.isEmpty && (Formato.monto(de: monto) ?? 0) > 0) {
            let _: [Meta] = try await servidor.escribir("POST", "metas", [
                "objetivo": objetivo, "monto_meta": Formato.monto(de: monto),
                "acumulado": Formato.monto(de: acumulado) ?? 0, "fecha_limite": conFecha ? Fecha.texto(fecha) : nil,
            ])
        } contenido: {
            Section {
                TextField("Objetivo", text: $objetivo)
                CampoMonto(titulo: "Cuánto", texto: $monto)
                CampoMonto(titulo: "Ya llevas", texto: $acumulado)
                Toggle("Tiene fecha", isOn: $conFecha)
                if conFecha { DatePicker("Para el", selection: $fecha, in: Date.now..., displayedComponents: .date) }
            }
        }
    }
}

struct DeseosView: View {
    @Environment(Servidor.self) private var servidor
    @State private var creando = false
    @State private var planeando: Deseo?
    @State private var fallo: String?

    var body: some View {
        Cargador<ListaDeseos, _>(ruta: "deseos") { lista in
            Text("Después del plan te quedan \(Formato.pesos(lista.disponible)).").foregroundStyle(Tema.tenue)
            if let fallo { AvisoView(aviso: Aviso(nivel: "error", texto: fallo)) }
            if lista.deseos.isEmpty {
                ContentUnavailableView("Lista vacía", systemImage: "heart", description: Text("Agrega algo con el botón +."))
            }
            ForEach(lista.deseos) { deseo in
                Panel {
                    DeseoFila(deseo: deseo)
                    if let planeado = deseo.planeadoPara {
                        Label("En el plan para el \(Fecha.cortaConAnio(planeado))", systemImage: "calendar")
                            .font(.caption).foregroundStyle(Tema.acento).padding(.top, 6)
                    }
                    HStack {
                        if deseo.planeadoPara == nil {
                            Button("Planear") { planeando = deseo }.buttonStyle(.bordered)
                        }
                        Button("Ya lo compré") { marcar(deseo.id, true) }.buttonStyle(.bordered)
                        if let enlace = deseo.enlace, let url = URL(string: enlace), ["http", "https"].contains(url.scheme) {
                            Link("Ver", destination: url).buttonStyle(.bordered)
                        }
                    }
                    .padding(.top, 10)
                }
            }
            if !lista.comprados.isEmpty {
                Rotulo("Comprados")
                Panel {
                    ForEach(lista.comprados) { deseo in
                        HStack {
                            FilaMonto(titulo: deseo.nombre, detalle: Fecha.corta(deseo.compradoEn), monto: Formato.pesos(deseo.costo))
                            Button("Devolver a la lista", systemImage: "arrow.uturn.backward") { marcar(deseo.id, false) }
                                .labelStyle(.iconOnly).frame(width: 44, height: 44)
                        }
                    }
                }
            }
        }
        .navigationTitle("Lista de deseos")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar { Button("Nuevo deseo", systemImage: "plus") { creando = true } }
        .sheet(isPresented: $creando) { DeseoHoja() }
        .sheet(item: $planeando) { CompraHoja(inicial: .deseo($0.id)) }
    }

    private func marcar(_ id: Int, _ comprado: Bool) {
        Task {
            do {
                let _: ListaDeseos = try await servidor.escribir("POST", "deseos/\(id)/comprado", ["comprado": comprado])
                fallo = nil
            } catch { fallo = error.localizedDescription }
        }
    }
}

private struct DeseoHoja: View {
    @Environment(Servidor.self) private var servidor
    /// Para qué proyecto es; vacío, va a la lista de deseos.
    var proyecto = ""
    @State private var nombre = ""
    @State private var costo = ""
    @State private var enlace = ""

    var body: some View {
        Hoja(titulo: proyecto.isEmpty ? "Nuevo deseo" : "Por comprar", habilitado: !nombre.isEmpty && (Formato.monto(de: costo) ?? 0) > 0) {
            let _: ListaDeseos = try await servidor.escribir("POST", "deseos", [
                "nombre": nombre, "costo": Formato.monto(de: costo), "enlace": enlace, "proyecto": proyecto,
            ])
        } contenido: {
            Section {
                TextField(proyecto.isEmpty ? "Qué quieres" : "Qué falta", text: $nombre)
                CampoMonto(titulo: "Cuesta", texto: $costo)
                TextField("Enlace (opcional)", text: $enlace).keyboardType(.URL).textInputAutocapitalization(.never)
            }
        }
        .presentationDetents([.medium])
    }
}

struct ProyectosView: View {
    @State private var creando = false

    var body: some View {
        Cargador<[Proyecto], _>(ruta: "proyectos") { proyectos in
            if proyectos.isEmpty {
                ContentUnavailableView("Sin proyectos", systemImage: "folder", description: Text("Crea uno con el botón +, o escríbelo al registrar un gasto."))
            }
            ForEach(proyectos) { proyecto in
                NavigationLink { ProyectoDetalle(inicial: proyecto) } label: {
                    Panel {
                        FilaMonto(titulo: proyecto.proyecto, detalle: detalle(proyecto), monto: Formato.pesos(proyecto.gasto ?? 0))
                        if let tope = proyecto.presupuesto, tope > 0 {
                            Barra(avance: proyecto.pctUsado ?? 0, color: (proyecto.pctUsado ?? 0) > 1 ? Tema.malo : Tema.cielo)
                            Text("de \(Formato.pesos(tope))").font(.caption).foregroundStyle(Tema.tenue).padding(.top, 5)
                        }
                    }
                }
                .buttonStyle(.plain)
            }
        }
        .navigationTitle("Proyectos")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar { Button("Nuevo proyecto", systemImage: "plus") { creando = true } }
        .sheet(isPresented: $creando) { ProyectoHoja() }
    }

    private func detalle(_ proyecto: Proyecto) -> String {
        [
            "\(proyecto.movimientos) movimientos",
            (proyecto.porComprar ?? 0) > 0 ? "faltan \(Formato.pesos(proyecto.porComprar ?? 0)) por comprar" : "",
            proyecto.activo == false ? "cerrado" : "",
        ].filter { !$0.isEmpty }.joined(separator: " · ")
    }
}

/// Lo que le falta por comprar a un proyecto, y lo que ya se le gastó.
private struct ProyectoDetalle: View {
    @Environment(Servidor.self) private var servidor
    let inicial: Proyecto
    @State private var actual: Proyecto?
    @State private var agregando = false
    @State private var planeando: Cosa?
    @State private var fallo: String?

    var body: some View {
        ListaMovimientos(parametros: ["proyecto": inicial.proyecto]) {
            Section {
                ForEach((actual ?? inicial).cosas ?? []) { cosa in
                    HStack(spacing: 10) {
                        Button { cambiar("POST", "deseos/\(cosa.id)/comprado", ["comprado": cosa.compradoEn == nil]) } label: {
                            Image(systemName: cosa.compradoEn == nil ? "circle" : "checkmark.circle.fill").font(.title3)
                                .foregroundStyle(cosa.compradoEn == nil ? Tema.tenue : Tema.bueno)
                        }
                        .buttonStyle(.plain)
                        .accessibilityLabel(cosa.compradoEn == nil ? "Marcar \(cosa.nombre)" : "Comprado: \(cosa.nombre)")
                        VStack(alignment: .leading, spacing: 2) {
                            Text(cosa.nombre).strikethrough(cosa.compradoEn != nil).foregroundStyle(cosa.compradoEn == nil ? Tema.tinta : Tema.tenue)
                            if let planeado = cosa.planeadoPara, cosa.compradoEn == nil {
                                Text("en el plan para el \(Fecha.cortaConAnio(planeado))").font(.caption).foregroundStyle(Tema.tenue)
                            }
                        }
                        Spacer(minLength: 4)
                        Text(Formato.pesos(cosa.costo)).monospacedDigit()
                        if cosa.compradoEn == nil && cosa.planeadoPara == nil {
                            Button("Planear \(cosa.nombre)", systemImage: "calendar.badge.plus") { planeando = cosa }
                                .labelStyle(.iconOnly).buttonStyle(.borderless)
                        }
                    }
                    .swipeActions {
                        Button("Quitar", systemImage: "trash") { cambiar("DELETE", "deseos/\(cosa.id)") }.tint(Tema.malo)
                    }
                }
                Button("Agregar algo por comprar", systemImage: "plus") { agregando = true }
            } header: { Text("Por comprar") } footer: { if let fallo { Text(fallo).foregroundStyle(Tema.malo) } }
            .textCase(nil)
            .listRowBackground(Tema.panel)
        }
        .navigationTitle(inicial.proyecto)
        .navigationBarTitleDisplayMode(.inline)
        .sheet(isPresented: $agregando) { DeseoHoja(proyecto: inicial.proyecto) }
        .sheet(item: $planeando) { CompraHoja(inicial: .deseo($0.id)) }
        .task(id: servidor.version) {
            if let todos: [Proyecto] = try? await servidor.pedir("proyectos"),
               let nuevo = todos.first(where: { $0.proyecto == inicial.proyecto }) { actual = nuevo }
        }
    }

    private func cambiar(_ metodo: String, _ ruta: String, _ cuerpo: [String: Any?] = [:]) {
        Task {
            do {
                let _: ListaDeseos = try await servidor.escribir(metodo, ruta, cuerpo)
                fallo = nil
            } catch { fallo = error.localizedDescription }
        }
    }
}

private struct ProyectoHoja: View {
    @Environment(Servidor.self) private var servidor
    @State private var nombre = ""
    @State private var presupuesto = ""

    var body: some View {
        Hoja(titulo: "Nuevo proyecto", habilitado: !nombre.isEmpty) {
            let _: [Proyecto] = try await servidor.escribir("POST", "proyectos", [
                "nombre": nombre, "presupuesto": Formato.monto(de: presupuesto) ?? 0,
            ])
        } contenido: {
            Section {
                TextField("Mudanza, viaje…", text: $nombre)
                CampoMonto(titulo: "Presupuesto", texto: $presupuesto)
            } footer: { Text("Sin presupuesto, déjalo vacío.") }
        }
        .presentationDetents([.medium])
    }
}
