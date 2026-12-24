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
                    HStack {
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
    @State private var nombre = ""
    @State private var costo = ""
    @State private var enlace = ""

    var body: some View {
        Hoja(titulo: "Nuevo deseo", habilitado: !nombre.isEmpty && (Formato.monto(de: costo) ?? 0) > 0) {
            let _: ListaDeseos = try await servidor.escribir("POST", "deseos", [
                "nombre": nombre, "costo": Formato.monto(de: costo), "enlace": enlace,
            ])
        } contenido: {
            Section {
                TextField("Qué quieres", text: $nombre)
                CampoMonto(titulo: "Cuesta", texto: $costo)
                TextField("Enlace (opcional)", text: $enlace).keyboardType(.URL).textInputAutocapitalization(.never)
            }
        }
        .presentationDetents([.medium])
    }
}

struct ProyectosView: View {
    var body: some View {
        Cargador<[Proyecto], _>(ruta: "proyectos") { proyectos in
            if proyectos.isEmpty {
                ContentUnavailableView("Sin proyectos", systemImage: "folder", description: Text("Escribe uno al registrar un gasto y aparece aquí."))
            }
            ForEach(proyectos) { proyecto in
                NavigationLink {
                    ListaMovimientos(parametros: ["proyecto": proyecto.proyecto]) { EmptyView() }
                        .navigationTitle(proyecto.proyecto).navigationBarTitleDisplayMode(.inline)
                } label: {
                    Panel {
                        FilaMonto(
                            titulo: proyecto.proyecto,
                            detalle: "\(proyecto.movimientos) movimientos" + (proyecto.activo == false ? " · cerrado" : ""),
                            monto: Formato.pesos(proyecto.gasto ?? 0)
                        )
                        if let tope = proyecto.presupuesto, tope > 0 {
                            Barra(avance: proyecto.pctUsado ?? 0, color: (proyecto.pctUsado ?? 0) > 1 ? Tema.malo : Tema.acento)
                            Text("de \(Formato.pesos(tope))").font(.caption).foregroundStyle(Tema.tenue).padding(.top, 5)
                        }
                    }
                }
                .buttonStyle(.plain)
            }
        }
        .navigationTitle("Proyectos")
        .navigationBarTitleDisplayMode(.inline)
    }
}
