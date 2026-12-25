import Charts
import SwiftUI

/// Lo que toca pagar, mes por mes, como una lista que se va tachando.
struct PlanView: View {
    @Environment(Servidor.self) private var servidor
    @State private var anio = Calendar.current.component(.year, from: .now)
    @State private var mes = ""
    @State private var plan: Plan?
    @State private var fallo: String?
    @State private var ocupado: String?
    @State private var hoja: HojaPlan?
    @State private var verAnio = false

    enum HojaPlan: Identifiable {
        case parte(RenglonPlan), traspaso(RenglonPlan), registro(RenglonPlan), retiro(Fondo), compra, cambiar(GastoPlaneado)
        var id: String {
            switch self {
            case .parte(let r): "parte\(r.id)"
            case .traspaso(let r): "traspaso\(r.id)"
            case .registro(let r): "registro\(r.id)"
            case .retiro(let f): "retiro\(f.id)"
            case .compra: "compra"
            case .cambiar(let g): "cambiar\(g.id)"
            }
        }
    }

    private struct Pedido: Equatable { let anio: Int, version: Int }
    private var elegido: MesPlan? { plan?.meses.first { $0.mes == mes } ?? plan?.meses.first }

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 12) {
                    if let fallo { AvisoView(aviso: Aviso(nivel: "error", texto: fallo)) }
                    if let plan {
                        contenido(plan)
                    } else if fallo == nil {
                        ProgressView().frame(maxWidth: .infinity, minHeight: 240)
                    }
                }
                .padding(.horizontal, 16).padding(.bottom, 24)
            }
            .fondoDeApp()
            .navigationTitle("El plan")
            .toolbar {
                if let plan {
                    ToolbarItem(placement: .primaryAction) {
                        Button("Planear una compra", systemImage: "cart.badge.plus") { hoja = .compra }
                    }
                    ToolbarItem(placement: .topBarLeading) {
                        Menu(String(anio)) {
                            Picker("Año", selection: $anio) { ForEach(plan.anios, id: \.self) { Text(String($0)) } }
                        }
                    }
                }
            }
            .refreshable { await Task { await cargar() }.value }
            .task(id: Pedido(anio: anio, version: servidor.version)) { await cargar() }
        }
        .sheet(item: $hoja) { hoja in
            switch hoja {
            case .parte(let renglon): ParteHoja(renglon: renglon) { monto in
                try await decidir(renglon, "parcial", monto)
            }
            case .traspaso(let renglon): if let pedido = renglon.traspaso {
                TraspasoHoja(concepto: renglon.concepto, pedido: pedido)
            }
            case .registro(let renglon): if let pedido = renglon.registro, let mes = elegido?.mes {
                RegistroHoja(concepto: renglon.concepto, pedido: pedido, mes: mes, alRegistrar: abrir) {
                    try await decidir(renglon, "pagado")
                }
            }
            case .retiro(let fondo): RetiroHoja(fondo: fondo, mes: elegido?.nombre ?? "") { monto in
                try await cambiar("PUT", "retiro", ["cuenta_id": fondo.cuentaId, "monto": monto])
            }
            case .compra: CompraHoja(fechaInicial: Fecha.de((elegido?.mes ?? "") + "-01") ?? .now, alGuardar: abrir)
            case .cambiar(let gasto): CompraHoja(inicial: .cambiar(gasto), alGuardar: abrir)
            }
        }
    }

    // MARK: Contenido

    @ViewBuilder private func contenido(_ plan: Plan) -> some View {
        Picker("Vista", selection: $verAnio) {
            Text("Lista del mes").tag(false)
            Text("Cómo termina \(String(plan.anio))").tag(true)
        }
        .pickerStyle(.segmented)

        if !plan.conLoRegistrado {
            AvisoView(aviso: Aviso(nivel: "aviso", texto: "Estás viendo la simulación: lo que registres no mueve estas cifras. Se cambia en la web, en Ajustes del plan."))
        }
        if verAnio {
            ProyeccionView(plan: plan)
        } else if let elegido {
            if plan.meses.count > 1 {
                Fichas(opciones: plan.meses.map { ($0.mes, $0.corto) }, elegida: .init(get: { elegido.mes }, set: { mes = $0 }))
            }
            Text(elegido.nombre.capitalizandoInicial).font(.title3.weight(.semibold))
            CifrasView(cifras: elegido.cifras)
            ForEach(elegido.avisos, id: \.self) { AvisoView(aviso: $0) }
            lista(elegido)
            if let dia = plan.diaEnRojo {
                AvisoView(aviso: Aviso(nivel: "aviso", texto: "El \(Fecha.corta(dia.fecha)) tu saldo quedaría en \(Formato.pesos(dia.saldo)). Pospón algo o muévelo después de tu nómina."))
            }
            ajustes(elegido)
        } else {
            ContentUnavailableView("Nada que planear", systemImage: "checkmark.circle")
        }
    }

    @ViewBuilder private func lista(_ mes: MesPlan) -> some View {
        let total = mes.renglones.count
        Rotulo("Lo que toca", detalle: total > 0 ? "\(mes.hechos) de \(total) hechos" : nil)
        if total == 0 {
            Panel { Label("No hay nada por pagar.", systemImage: "checkmark.circle.fill").foregroundStyle(Tema.bueno) }
        } else {
            Barra(avance: Double(mes.hechos) / Double(total), color: Tema.bueno)
            let anteriores = mes.renglones.filter { $0.seccion == "anterior" }
            if !anteriores.isEmpty {
                Text("¿Ya pagaste esto del mes pasado?").font(.subheadline.weight(.semibold))
                Panel(relleno: 0) { renglones(anteriores) }
            }
            Panel(relleno: 0) { renglones(mes.renglones.filter { $0.seccion != "anterior" }) }
        }
        if mes.tieneDecisiones {
            Button("Volver a lo sugerido", systemImage: "arrow.counterclockwise") {
                intentar("todo") { try await cambiar("DELETE", "decisiones") }
            }
            .font(.subheadline).disabled(ocupado != nil)
        }
    }

    private func renglones(_ lista: [RenglonPlan]) -> some View {
        ForEach(Array(lista.enumerated()), id: \.element.id) { indice, renglon in
            if indice > 0 { Separador() }
            RenglonView(
                renglon: renglon, ocupado: ocupado == renglon.id, bloqueado: ocupado != nil,
                marcar: { marcar(renglon) },
                decidir: { decision in
                    if decision == "parcial" { hoja = .parte(renglon) } else {
                        intentar(renglon.id) { try await decidir(renglon, decision) }
                    }
                }
            )
        }
    }

    @ViewBuilder private func ajustes(_ mes: MesPlan) -> some View {
        Rotulo("Ajustar el plan")
        Panel {
            ForEach(mes.fondos) { fondo in
                Button { hoja = .retiro(fondo) } label: {
                    FilaMonto(
                        titulo: "Retirar de \(fondo.cuenta)",
                        detalle: fondo.sePuede ? "Se pide antes del \(fondo.limite) y entra el \(fondo.abono)" : "Este mes ya no se puede pedir",
                        monto: Formato.pesos(fondo.retiro)
                    )
                }
                .buttonStyle(.plain).disabled(!fondo.sePuede)
                Separador()
            }
            ForEach(mes.gastosPlaneados) { gasto in
                HStack {
                    Button { hoja = .cambiar(gasto) } label: {
                        FilaMonto(titulo: gasto.concepto, detalle: gasto.detalle, monto: Formato.pesos(gasto.monto))
                    }
                    .buttonStyle(.plain).accessibilityHint("Cambia la fecha, la cuenta o el monto")
                    Button("Quitar \(gasto.concepto)", systemImage: "xmark.circle.fill") {
                        intentar("gasto\(gasto.id)") { try await cambiar("DELETE", "gastos/\(gasto.id)") }
                    }
                    .labelStyle(.iconOnly).foregroundStyle(Tema.tenue).frame(width: 44, height: 44)
                    .disabled(ocupado != nil)
                }
                Separador()
            }
            Button("Planear una compra", systemImage: "cart.badge.plus") { hoja = .compra }.padding(.vertical, 9)
        }
        Text("Nada de esto se registra hasta que marcas la compra en la lista.").font(.footnote).foregroundStyle(Tema.tenue)
    }

    // MARK: Cambios

    /// Abre el mes al que fue a dar una compra, aunque sea de otro año.
    private func abrir(_ destino: String) {
        mes = destino
        if let nuevo = Int(destino.prefix(4)), plan?.anios.contains(nuevo) == true { anio = nuevo }
    }

    private func marcar(_ renglon: RenglonPlan) {
        switch renglon.accion {
        case "marcar": intentar(renglon.id) { try await decidir(renglon, "pagado") }
        case "desmarcar": intentar(renglon.id) { try await decidir(renglon, nil) }
        case "traspaso": hoja = .traspaso(renglon)
        case "registrar": hoja = .registro(renglon)
        default: break
        }
    }

    private func decidir(_ renglon: RenglonPlan, _ decision: String?, _ monto: Double? = nil) async throws {
        try await cambiar("PUT", "decision", ["clave": renglon.clave, "decision": decision, "monto": monto])
    }

    /// Cada cambio devuelve el plan ya rehecho: un mes mueve a los que siguen.
    private func cambiar(_ metodo: String, _ ruta: String, _ cuerpo: [String: Any?] = [:]) async throws {
        guard let actual = elegido?.mes else { return }
        let nuevo: Plan = try await servidor.escribir(metodo, "plan/\(actual)/\(ruta)", cuerpo)
        withAnimation { plan = nuevo }
    }

    private func intentar(_ id: String, _ accion: @escaping () async throws -> Void) {
        guard ocupado == nil else { return }
        ocupado = id
        Task {
            do { try await accion(); fallo = nil } catch { fallo = error.localizedDescription }
            ocupado = nil
        }
    }

    private func cargar() async {
        do {
            let nuevo: Plan = try await servidor.pedir("plan", ["anio": String(anio)])
            guard !Task.isCancelled else { return }
            if !nuevo.meses.contains(where: { $0.mes == mes }) {
                mes = (nuevo.meses.first { $0.enCurso } ?? nuevo.meses.first)?.mes ?? ""
            }
            (plan, fallo) = (nuevo, nil)
        } catch is CancellationError {
        } catch {
            if !Task.isCancelled { fallo = error.localizedDescription }
        }
    }
}

private struct RenglonView: View {
    let renglon: RenglonPlan
    let ocupado, bloqueado: Bool
    let marcar: () -> Void
    let decidir: (String) -> Void

    private static let nombres = ["pagar": "Pagar completo", "parcial": "Pagar una parte…", "posponer": "Posponer"]

    var body: some View {
        HStack(alignment: .center, spacing: 4) {
            Button(action: marcar) {
                Group {
                    if ocupado { ProgressView() } else {
                        Image(systemName: renglon.hecho ? "checkmark.circle.fill" : "circle")
                            .font(.title3)
                            .foregroundStyle(renglon.hecho ? Tema.bueno : renglon.accion == "ninguna" ? Tema.borde : Tema.tenue)
                    }
                }
                .frame(width: 44, height: 48)
            }
            .buttonStyle(.plain)
            .disabled(bloqueado || renglon.accion == "ninguna")
            .accessibilityLabel(renglon.hecho ? "Hecho: \(renglon.concepto)" : "Marcar \(renglon.concepto)")

            VStack(alignment: .leading, spacing: 2) {
                Text(renglon.concepto).strikethrough(renglon.hecho)
                    .foregroundStyle(renglon.hecho ? Tema.tenue : Tema.tinta)
                Text(renglon.detalle).font(.caption).foregroundStyle(Tema.tenue)
            }
            Spacer(minLength: 6)
            VStack(alignment: .trailing, spacing: 2) {
                Text(Formato.pesos(renglon.hecho ? renglon.monto : renglon.aPagar)).monospacedDigit()
                    .foregroundStyle(renglon.hecho ? Tema.tenue : Tema.tinta)
                if !renglon.hecho && renglon.aPagar + 0.005 < renglon.monto {
                    Text("de \(Formato.pesos(renglon.monto))").font(.caption.monospacedDigit()).foregroundStyle(Tema.tenue)
                }
            }
            .layoutPriority(1)
            if renglon.opciones.isEmpty {
                Color.clear.frame(width: 14, height: 1)
            } else {
                Menu {
                    Section(renglon.razon) {
                        ForEach(renglon.opciones, id: \.self) { opcion in
                            Button { decidir(opcion) } label: {
                                if renglon.decision == opcion {
                                    Label(Self.nombres[opcion] ?? opcion, systemImage: "checkmark")
                                } else { Text(Self.nombres[opcion] ?? opcion) }
                            }
                        }
                    }
                } label: {
                    Image(systemName: "ellipsis").foregroundStyle(Tema.tenue).frame(width: 40, height: 48).contentShape(.rect)
                }
                .disabled(bloqueado)
                .accessibilityLabel("Opciones de \(renglon.concepto)")
            }
        }
        .padding(.vertical, 4)
    }
}

// MARK: Hojas

private struct ParteHoja: View {
    let renglon: RenglonPlan
    let guardar: (Double) async throws -> Void
    @State private var monto = ""

    var body: some View {
        Hoja(titulo: "Pagar una parte", habilitado: Formato.monto(de: monto) != nil) {
            try await guardar(Formato.monto(de: monto) ?? 0)
        } contenido: {
            Section { CampoMonto(titulo: "Pagas ahora", texto: $monto) } header: { Text(renglon.concepto) } footer: {
                Text("Debes \(Formato.pesos(renglon.monto)). Lo que no pagues pasa al mes siguiente.")
            }
        }
        .onAppear { monto = Formato.editable(renglon.parte ?? renglon.monto) }
        .presentationDetents([.medium])
    }
}

/// Pagar una deuda o retirar del fondo: registra el traspaso de verdad.
private struct TraspasoHoja: View {
    @Environment(Servidor.self) private var servidor
    let concepto: String
    let pedido: TraspasoPedido
    @State private var cuentaId: Int?
    @State private var monto = ""
    @State private var fecha = Date.now
    @State private var fallo: String?
    @State private var clave = UUID().uuidString

    private var cuentas: [CuentaCatalogo] {
        (servidor.catalogos?.cuentas ?? []).filter {
            $0.esLiquida && $0.id != pedido.origenId && $0.id != pedido.destinoId
        }
    }

    var body: some View {
        Hoja(titulo: "Registrar el traspaso", boton: "Registrar", habilitado: cuentaId != nil && (Formato.monto(de: monto) ?? 0) > 0) {
            let _: Guardado = try await servidor.escribir("POST", "traspasos", [
                "origen_id": pedido.origenId ?? cuentaId, "destino_id": pedido.destinoId ?? cuentaId,
                "monto": Formato.monto(de: monto), "fecha": Fecha.texto(fecha), "descripcion": pedido.descripcion,
            ], clave: clave)
        } contenido: {
            Section {
                Picker(pedido.origenId == nil ? "Sale de" : "Entra a", selection: $cuentaId) {
                    ForEach(cuentas) { Text($0.nombre).tag(Optional($0.id)) }
                }
                CampoMonto(titulo: "Monto", texto: $monto)
                DatePicker("Fecha", selection: $fecha, in: ...Date.now, displayedComponents: .date)
            } header: { Text(concepto) } footer: {
                Text(fallo ?? "Queda registrado entre tus cuentas: no es un gasto más, y la lista lo tacha sola.")
            }
        }
        .task {
            monto = Formato.editable(pedido.monto)
            do {
                if servidor.catalogos == nil { try await servidor.refrescarCatalogos() }
            } catch { fallo = error.localizedDescription }
            cuentaId = (cuentas.first { $0.tipo == "Débito" } ?? cuentas.first)?.id
        }
        .presentationDetents([.medium, .large])
    }
}

/// Marcar una compra o un gasto fijo: se registra con lo que se planeó.
private struct RegistroHoja: View {
    @Environment(Servidor.self) private var servidor
    @Environment(\.dismiss) private var cerrar
    let concepto: String
    let pedido: RegistroPedido
    let mes: String
    /// A qué mes fue a dar, por si se compró en otro.
    let alRegistrar: (String) -> Void
    let soloMarcar: () async throws -> Void

    @State private var cuentas: [CuentaDeCompra] = []
    @State private var monto = ""
    @State private var cuentaId: Int?
    @State private var categoriaId: Int?
    @State private var necesidad = "Esencial"
    @State private var fecha = Date.now
    @State private var fallo: String?
    @State private var marcando = false
    @State private var clave = UUID().uuidString

    private var categorias: [Categoria] { (servidor.catalogos?.categorias ?? []).filter { $0.tipo == "Gasto" } }
    private var valido: Bool {
        cuentaId != nil && categoriaId != nil && (Formato.monto(de: monto) ?? 0) > 0 && !cuentas.isEmpty && !marcando
    }

    var body: some View {
        Hoja(titulo: pedido.esCompra ? "Compra hecha" : "Pago hecho", boton: "Registrar", habilitado: valido) {
            let dia = Fecha.texto(fecha)
            let _: Plan = try await servidor.escribir("POST", "plan/\(mes)/registro", [
                "clave": pedido.clave, "monto": Formato.monto(de: monto), "fecha": dia, "cuenta_id": cuentaId,
                "categoria_id": categoriaId, "necesidad": necesidad,
            ], clave: clave)
            if pedido.esCompra { alRegistrar(String(dia.prefix(7))) }
        } contenido: {
            Section {
                CampoMonto(titulo: "Cuánto fue", texto: $monto)
                Picker("Con qué pagaste", selection: $cuentaId) {
                    if cuentaId == nil { Text("Elige una").tag(Int?.none) }
                    ForEach(cuentas) { Text($0.cuenta).tag(Optional($0.id)) }
                }
                DatePicker("Fecha", selection: $fecha, in: ...Date.now, displayedComponents: .date)
            } header: { Text(concepto) }
            Section {
                Picker("Categoría", selection: $categoriaId) {
                    if categoriaId == nil { Text("Elige una").tag(Int?.none) }
                    ForEach(categorias) { Text($0.nombre).tag(Optional($0.id)) }
                }
                Picker("Necesidad", selection: $necesidad) {
                    ForEach(["Esencial", "Deseo"], id: \.self) { Text($0) }
                }
                .pickerStyle(.segmented)
            } footer: { Text(fallo ?? "Queda como gasto y la lista lo tacha sola. Etiquetas: \(pedido.etiquetas).") }
            Section {
                Button("Ya estaba registrado: sólo tachar") { tachar() }.disabled(marcando)
            }
        }
        .task { await preparar() }
        .presentationDetents([.large])
    }

    private func preparar() async {
        guard cuentas.isEmpty else { return }
        (monto, necesidad) = (Formato.editable(pedido.monto), pedido.necesidad)
        do {
            if servidor.catalogos == nil { try await servidor.refrescarCatalogos() }
            let opciones: OpcionesDeCompra = try await servidor.pedir("plan/opciones")
            cuentas = opciones.cuentas
        } catch {
            fallo = error.localizedDescription
            return
        }
        cuentaId = cuentas.first { $0.id == pedido.cuentaId }?.id
        categoriaId = categorias.first { $0.id == pedido.categoriaId }?.id
    }

    private func tachar() {
        marcando = true
        Task {
            do { try await soloMarcar(); cerrar() } catch { fallo = error.localizedDescription }
            marcando = false
        }
    }
}

private struct RetiroHoja: View {
    let fondo: Fondo
    let mes: String
    let guardar: (Double) async throws -> Void
    @State private var monto = ""

    var body: some View {
        Hoja(titulo: "Simular un retiro", habilitado: monto.isEmpty || Formato.monto(de: monto) != nil) {
            try await guardar(Formato.monto(de: monto) ?? 0)
        } contenido: {
            Section { CampoMonto(titulo: "Retirar", texto: $monto) } header: { Text("\(fondo.cuenta) · \(mes)") } footer: {
                Text("Hoy tiene \(Formato.pesos(fondo.saldoHoy)). Entra el día \(fondo.abono). Con cero se quita.")
            }
        }
        .onAppear { monto = fondo.retiro > 0 ? Formato.editable(fondo.retiro) : "" }
        .presentationDetents([.medium])
    }
}

// MARK: Cómo termina el año

private struct ProyeccionView: View {
    let plan: Plan
    @State private var elegida: Date?

    /// El saldo al cerrar cada día: varios pasos del mismo día son uno.
    private var dias: [(fecha: Date, saldo: Double)] {
        var ultimo: [Date: Double] = [:]
        for paso in plan.flujo { if let fecha = Fecha.de(paso.fecha) { ultimo[fecha] = paso.saldo } }
        return ultimo.sorted { $0.key < $1.key }.map { ($0.key, $0.value) }
    }

    var body: some View {
        if let cierre = plan.cierre {
            Panel(relleno: 16) {
                Text("Terminas \(cierre.nombre) con").font(.subheadline).foregroundStyle(Tema.tenue)
                Text(Formato.pesos(cierre.neto)).font(.system(size: 34, weight: .semibold)).minimumScaleFactor(0.6).lineLimit(1)
                Label(cierre.neto < 0 ? "en negativo" : "en positivo", systemImage: cierre.neto < 0 ? "xmark.circle.fill" : "checkmark.circle.fill")
                    .font(.footnote).foregroundStyle(cierre.neto < 0 ? Tema.malo : Tema.bueno)
            }
            Panel {
                FilaMonto(titulo: "Efectivo al cierre", monto: Formato.pesos(cierre.efectivo))
                Separador()
                FilaMonto(titulo: "Seguirías debiendo", monto: Formato.pesos(cierre.deudas))
                Separador()
                FilaMonto(titulo: "Intereses por posponer", monto: Formato.pesos(cierre.intereses))
                Separador()
                FilaMonto(titulo: "Queda en el fondo", monto: Formato.pesos(cierre.fondo))
            }
        }
        if dias.count > 1 {
            let visto = elegida.flatMap { fecha in dias.last { $0.fecha <= fecha } ?? dias.first }
            Rotulo("Tu saldo, día por día", detalle: visto.map { "\(Fecha.corta(Fecha.texto($0.fecha))): \(Formato.pesos($0.saldo))" })
            Panel {
                Chart {
                    ForEach(dias, id: \.fecha) { dia in
                        LineMark(x: .value("Día", dia.fecha), y: .value("Saldo", dia.saldo))
                            .interpolationMethod(.stepEnd).lineStyle(.init(lineWidth: 2)).foregroundStyle(Tema.serie1)
                    }
                    RuleMark(y: .value("Cero", 0)).foregroundStyle(Tema.tenue).lineStyle(.init(lineWidth: 1))
                    if let visto {
                        RuleMark(x: .value("Día", visto.fecha)).foregroundStyle(Tema.borde)
                        PointMark(x: .value("Día", visto.fecha), y: .value("Saldo", visto.saldo)).foregroundStyle(Tema.serie1)
                    }
                }
                .chartXSelection(value: $elegida)
                .ejesDePesos()
                .chartXAxis {
                    AxisMarks(values: .automatic(desiredCount: 4)) {
                        AxisValueLabel(format: .dateTime.day().month(.abbreviated).locale(Formato.localidad)).foregroundStyle(Tema.tenue)
                    }
                }
                .frame(height: 190)
            }
        }
        Rotulo("Mes por mes")
        Panel {
            ForEach(Array(plan.meses.enumerated()), id: \.element.id) { indice, mes in
                if indice > 0 { Separador() }
                FilaMonto(
                    titulo: mes.nombre.capitalizandoInicial,
                    detalle: "entra \(Formato.pesos(mes.resumen.entra, centavos: false)) · pagas \(Formato.pesos(mes.resumen.aPagar, centavos: false))",
                    monto: Formato.pesos(mes.resumen.balance),
                    color: mes.resumen.balance < 0 ? Tema.malo : Tema.tinta
                )
            }
        }
        Text("Sólo cuenta lo que tienes registrado o configurado; no supone cuánto más vas a gastar.")
            .font(.footnote).foregroundStyle(Tema.tenue)
    }
}

extension View {
    /// Rejilla tenue y montos cortos: la gráfica manda, los ejes acompañan.
    /// El eje X lo pone cada gráfica: si se pusiera aquí, taparía al suyo.
    func ejesDePesos() -> some View {
        chartYAxis {
            AxisMarks(values: .automatic(desiredCount: 4)) { valor in
                AxisGridLine().foregroundStyle(Tema.borde)
                AxisValueLabel { if let monto = valor.as(Double.self) { Text(Formato.corto(monto)).foregroundStyle(Tema.tenue) } }
            }
        }
    }
}
