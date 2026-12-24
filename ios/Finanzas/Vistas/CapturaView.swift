import SwiftUI

/// Registrar o corregir un movimiento.
///
/// Arriba lo que siempre se llena —monto, qué, de dónde—; el detalle va
/// plegado. Qué campos salen lo dice el tipo, con la lista del servidor.
struct CapturaView: View {
    @Environment(Servidor.self) private var servidor
    @Environment(\.dismiss) private var cerrar
    var movimiento: Movimiento?

    @State private var tipo = "Gasto"
    @State private var monto = ""
    @State private var fecha = Date.now
    @State private var descripcion = ""
    @State private var categoriaId: Int?
    @State private var subcategoriaId: Int?
    @State private var cuentaId: Int?
    @State private var destinoId: Int?
    @State private var pagado = true
    @State private var empresa = ""
    @State private var lugar = ""
    @State private var medioId: Int?
    @State private var necesidad = "Esencial"
    @State private var naturaleza = "Variable"
    @State private var recurrente = false
    @State private var planeado = true
    @State private var proyecto = ""
    @State private var etiquetas = ""
    @State private var nota = ""
    @State private var estado = "Confirmado"
    @State private var hora: Date?

    @State private var listo = false
    @State private var fallo: String?
    @State private var parecidos: [Parecido] = []
    @State private var preguntarParecidos = false
    @State private var avisoGuardado: String?
    @State private var clave = UUID().uuidString
    @FocusState private var enMonto: Bool

    private var catalogos: Catalogos? { servidor.catalogos }
    private var captura: TipoCaptura? { catalogos?.tipos.first { $0.nombre == tipo } }
    private func admite(_ campo: String) -> Bool { captura?.campos.contains(campo) ?? false }
    private var cuenta: CuentaCatalogo? { catalogos?.cuentas.first { $0.id == cuentaId } }

    private var categorias: [Categoria] {
        let todas = catalogos?.categorias ?? []
        let propias = todas.filter { $0.tipo == tipo }
        return propias.isEmpty ? todas : propias
    }

    private var destinos: [CuentaCatalogo] {
        (catalogos?.cuentas ?? []).filter {
            $0.id != cuentaId && (tipo == "Transferencia" || $0.guardaAhorro)
        }
    }

    private var valido: Bool {
        (Formato.monto(de: monto) ?? 0) > 0 && categoriaId != nil && cuentaId != nil
            && (!admite("cuenta_destino") || destinoId != nil)
    }

    var body: some View {
        NavigationStack {
            Group {
                if listo { formulario } else if let fallo {
                    ContentUnavailableView("Sin conexión", systemImage: "wifi.slash", description: Text(fallo))
                } else { ProgressView() }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .background(Tema.fondo)
            .navigationTitle(movimiento == nil ? "Registrar" : "Corregir")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Cancelar") { cerrar() } }
                ToolbarItem(placement: .confirmationAction) {
                    BotonGuardar(titulo: "Guardar", habilitado: listo && valido) { try await revisarYGuardar() }
                }
                ToolbarItemGroup(placement: .keyboard) {
                    Spacer()
                    Button("Listo") { UIApplication.shared.sendAction(#selector(UIResponder.resignFirstResponder), to: nil, from: nil, for: nil) }
                }
            }
        }
        .interactiveDismissDisabled(movimiento == nil && !monto.isEmpty)
        .task { await preparar() }
        .confirmationDialog("Ya hay algo parecido", isPresented: $preguntarParecidos, titleVisibility: .visible) {
            Button("Guardar de todos modos") {
                Task { do { try await guardar() } catch { avisoGuardado = error.localizedDescription } }
            }
        } message: {
            Text(parecidos.prefix(3).map {
                "\(Fecha.corta($0.fecha)) · \($0.descripcion ?? "") · \($0.cuenta ?? "") · \(Formato.pesos($0.monto))"
            }.joined(separator: "\n"))
        }
        .alert("Aviso", isPresented: .init(get: { avisoGuardado != nil }, set: { if !$0 { avisoGuardado = nil } })) {
            Button("Entendido") { if guardadoConAviso { cerrar() } }
        } message: { Text(avisoGuardado ?? "") }
    }

    @State private var guardadoConAviso = false

    // MARK: Formulario

    private var formulario: some View {
        Form {
            Section {
                HStack(alignment: .firstTextBaseline, spacing: 4) {
                    Text("$").foregroundStyle(Tema.tenue)
                    TextField("0", text: $monto).keyboardType(.decimalPad).focused($enMonto)
                        .accessibilityLabel("Monto")
                }
                .font(.system(size: 40, weight: .semibold))
                Fichas(opciones: (catalogos?.tipos ?? []).map { ($0.nombre, $0.nombre) }, elegida: $tipo)
                    .listRowInsets(.init(top: 8, leading: 12, bottom: 8, trailing: 0))
            }
            .listRowBackground(Tema.panel)

            Section {
                TextField("Descripción", text: $descripcion)
                if admite("categoria") || categorias.count > 1 {
                    Picker("Categoría", selection: $categoriaId) {
                        ForEach(categorias) { Text($0.nombre).tag(Optional($0.id)) }
                    }
                    let subcategorias = (catalogos?.subcategorias ?? []).filter { $0.categoriaId == categoriaId }
                    if !subcategorias.isEmpty {
                        Picker("Subcategoría", selection: $subcategoriaId) {
                            Text("Ninguna").tag(Int?.none)
                            ForEach(subcategorias) { Text($0.nombre).tag(Optional($0.id)) }
                        }
                    }
                }
                Picker(captura?.etiquetaCuenta ?? "Cuenta", selection: $cuentaId) {
                    ForEach(catalogos?.cuentas ?? []) { Text($0.nombre).tag(Optional($0.id)) }
                }
                if admite("cuenta_destino") {
                    Picker("Llega a", selection: $destinoId) {
                        Text("Elige una cuenta").tag(Int?.none)
                        ForEach(destinos) { Text($0.nombre).tag(Optional($0.id)) }
                    }
                }
                DatePicker("Fecha", selection: $fecha, displayedComponents: .date)
                if admite("pago"), let cuenta, !cuenta.esDeuda {
                    Toggle("Ya se pagó", isOn: $pagado)
                }
            } footer: { Text(pista) }
            .listRowBackground(Tema.panel)

            if admite("empresa") {
                Section {
                    CampoSugerido(titulo: "Empresa", texto: $empresa, opciones: catalogos?.empresas ?? [])
                    CampoSugerido(titulo: "Lugar", texto: $lugar, opciones: catalogos?.lugares ?? [])
                    Picker("Necesidad", selection: $necesidad) {
                        ForEach(["Esencial", "Deseo"], id: \.self) { Text($0) }
                    }
                    .pickerStyle(.segmented)
                }
                .listRowBackground(Tema.panel)
            }

            Section {
                DisclosureGroup("Más detalle") {
                    if admite("medio_pago") {
                        Picker("Medio de pago", selection: $medioId) {
                            Text("El de la cuenta").tag(Int?.none)
                            ForEach(catalogos?.mediosPago ?? []) { Text($0.nombre).tag(Optional($0.id)) }
                        }
                        Picker("Fijo o variable", selection: $naturaleza) {
                            ForEach(["Fijo", "Variable"], id: \.self) { Text($0) }
                        }
                        Toggle("Es recurrente", isOn: $recurrente)
                        Toggle("Estaba planeado", isOn: $planeado)
                        Toggle("Poner la hora", isOn: .init(get: { hora != nil }, set: { hora = $0 ? .now : nil }))
                        if let actual = hora {
                            DatePicker("Hora", selection: .init(get: { actual }, set: { hora = $0 }), displayedComponents: .hourAndMinute)
                        }
                    }
                    if admite("proyecto") {
                        CampoSugerido(titulo: "Proyecto o persona", texto: $proyecto, opciones: catalogos?.proyectos ?? [])
                    }
                    TextField("Etiquetas", text: $etiquetas).textInputAutocapitalization(.never)
                    if admite("estado") {
                        Picker("Estado", selection: $estado) {
                            ForEach(["Confirmado", "Pendiente"], id: \.self) { Text($0) }
                        }
                    }
                    TextField("Nota", text: $nota, axis: .vertical).lineLimit(2...5)
                }
            } footer: {
                if let banco = movimiento?.descripcionBanco, !banco.isEmpty { Text("Del banco: \(banco)") }
            }
            .listRowBackground(Tema.panel)
        }
        .scrollContentBackground(.hidden)
        .scrollDismissesKeyboard(.interactively)
        .onChange(of: tipo) { ajustarAlTipo() }
        .onChange(of: categoriaId) {
            let propia = catalogos?.subcategorias.contains { $0.id == subcategoriaId && $0.categoriaId == categoriaId }
            if propia != true { subcategoriaId = nil }
        }
        .onChange(of: cuentaId) { if destinoId == cuentaId { destinoId = nil } }
    }

    /// Qué significa lo que se va a guardar, antes de guardarlo.
    private var pista: String {
        guard let cuenta else { return "" }
        if tipo == "Gasto" {
            if cuenta.esDeuda { return "Lo paga la tarjeta: queda como deuda hasta que la pagues con una transferencia." }
            if !pagado { return "Queda por pagar y suma a tus adeudos." }
            if cuenta.guardaAhorro { return "Sale de tu ahorro: cuenta como gasto y como retiro." }
        }
        if tipo == "Transferencia", let destino = destinos.first(where: { $0.id == destinoId }) {
            if destino.esDeuda { return "Es un pago de deuda: la baja sin contar como gasto." }
            if cuenta.guardaAhorro && !destino.guardaAhorro { return "Sale de tu ahorro: cuenta como retiro." }
            if destino.guardaAhorro && !cuenta.guardaAhorro { return "Entra a una cuenta de ahorro: cuenta como aportación." }
        }
        return ""
    }

    private func ajustarAlTipo() {
        if !categorias.contains(where: { $0.id == categoriaId }) { categoriaId = categorias.first?.id }
        if !destinos.contains(where: { $0.id == destinoId }) { destinoId = nil }
    }

    // MARK: Datos

    private func preparar() async {
        guard !listo else { return }
        do {
            // Al corregir importan los nombres al día; al registrar, abrir ya.
            if catalogos == nil { try await servidor.refrescarCatalogos() }
        } catch {
            fallo = error.localizedDescription
            return
        }
        if let m = movimiento {
            (tipo, monto, descripcion) = (m.tipo, Formato.editable(m.monto), m.descripcion ?? "")
            fecha = Fecha.de(m.fecha) ?? .now
            (categoriaId, subcategoriaId) = (m.categoriaId, m.subcategoriaId)
            (cuentaId, destinoId, medioId) = (m.cuentaId, m.cuentaDestinoId, m.medioPagoId)
            (pagado, empresa, lugar) = (m.pagado, m.empresa ?? "", m.lugar ?? "")
            (necesidad, naturaleza) = (m.necesidad ?? "Esencial", m.naturaleza ?? "Variable")
            (recurrente, planeado, estado) = (m.recurrente, m.planeado, m.estado)
            (proyecto, etiquetas, nota) = (m.proyecto ?? "", m.etiquetas ?? "", m.nota ?? "")
            if let texto = m.hora, !texto.isEmpty {
                let partes = texto.split(separator: ":").compactMap { Int($0) }
                if partes.count >= 2 { hora = Calendar.current.date(bySettingHour: partes[0], minute: partes[1], second: 0, of: .now) }
            }
        } else {
            cuentaId = (catalogos?.cuentas.first { $0.tipo == "Débito" } ?? catalogos?.cuentas.first)?.id
            categoriaId = categorias.first?.id
        }
        listo = true
        if movimiento == nil {
            enMonto = true
            try? await servidor.refrescarCatalogos()
        }
    }

    private func revisarYGuardar() async throws {
        let cambioLoQueIdentifica = movimiento.map {
            $0.monto != Formato.monto(de: monto) || $0.fecha != Fecha.texto(fecha)
        } ?? true
        if cambioLoQueIdentifica {
            parecidos = try await servidor.pedir("movimientos/parecidos", [
                "fecha": Fecha.texto(fecha), "monto": String(Formato.monto(de: monto) ?? 0),
                "excluir": movimiento.map { String($0.id) },
            ])
            if !parecidos.isEmpty { preguntarParecidos = true; return }
        }
        try await guardar()
    }

    private func guardar() async throws {
        var cuerpo: [String: Any?] = [
            "tipo": tipo, "monto": Formato.monto(de: monto), "fecha": Fecha.texto(fecha),
            "descripcion": descripcion, "categoria_id": categoriaId, "subcategoria_id": subcategoriaId,
            "cuenta_id": cuentaId, "cuenta_destino_id": admite("cuenta_destino") ? destinoId : nil,
            "medio_pago_id": medioId, "empresa": empresa, "lugar": lugar,
            "necesidad": necesidad, "naturaleza": naturaleza, "recurrente": recurrente, "planeado": planeado,
            "proyecto": proyecto, "etiquetas": etiquetas, "nota": nota,
            "estado": admite("estado") ? estado : "Confirmado",
        ]
        cuerpo["hora"] = .some(hora.map {
            let partes = Calendar.current.dateComponents([.hour, .minute], from: $0)
            return String(format: "%02d:%02d", partes.hour ?? 0, partes.minute ?? 0)
        })
        // Con tarjeta, o fuera de un gasto, «ya se pagó» no se pregunta.
        cuerpo["pagado"] = admite("pago") && cuenta?.esDeuda != true ? pagado : true

        let resultado: Guardado
        if let movimiento {
            resultado = try await servidor.escribir("PATCH", "movimientos/\(movimiento.id)", cuerpo)
        } else {
            resultado = try await servidor.escribir("POST", "movimientos", cuerpo, clave: clave)
        }
        if resultado.aviso.isEmpty {
            cerrar()
        } else {
            guardadoConAviso = true
            avisoGuardado = resultado.aviso
        }
    }
}

/// Texto libre con lo ya usado a un toque, para no escribirlo de dos formas.
struct CampoSugerido: View {
    let titulo: String
    @Binding var texto: String
    let opciones: [String]
    @FocusState private var activo: Bool

    private var sugerencias: [String] {
        guard activo else { return [] }
        let coinciden = texto.isEmpty ? opciones : opciones.filter { $0.localizedStandardContains(texto) && $0 != texto }
        return Array(coinciden.prefix(6))
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            TextField(titulo, text: $texto).focused($activo).autocorrectionDisabled()
            if !sugerencias.isEmpty {
                ScrollView(.horizontal, showsIndicators: false) {
                    HStack {
                        ForEach(sugerencias, id: \.self) { opcion in
                            Button(opcion) { texto = opcion; activo = false }
                                .font(.footnote).padding(.horizontal, 10).frame(minHeight: 32)
                                .background(Tema.realce, in: .capsule).buttonStyle(.plain)
                        }
                    }
                }
            }
        }
    }
}
