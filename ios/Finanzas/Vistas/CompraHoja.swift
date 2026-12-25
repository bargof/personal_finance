import SwiftUI

/// Poner una compra en el plan, o cambiar una que ya está.
///
/// Se elige de una lista del súper, de los deseos o de un proyecto —o se
/// escribe—, y se dice qué día y con qué cuenta. Se registra hasta que se marca en la lista.
struct CompraHoja: View {
    enum Origen: Hashable { case lista, deseo, proyecto, otra }
    /// Con qué se abre: algo ya elegido, algo por cambiar, o nada.
    enum Inicial {
        case nada
        case deseo(Int), lista(Int)
        case cambiar(GastoPlaneado)
    }

    @Environment(Servidor.self) private var servidor
    var inicial = Inicial.nada
    var fechaInicial = Date.now
    /// A dónde fue a dar, como «2026-12», para abrir ese mes.
    var alGuardar: (String) -> Void = { _ in }

    @State private var opciones: OpcionesDeCompra?
    @State private var origen = Origen.otra
    @State private var listaId: Int?
    @State private var deseoId: Int?
    @State private var concepto = ""
    @State private var monto = ""
    @State private var fecha = Date.now
    @State private var cuentaId: Int?
    @State private var fallo: String?

    private var cambiando: GastoPlaneado? { if case .cambiar(let gasto) = inicial { gasto } else { nil } }
    private var cuenta: CuentaDeCompra? { opciones?.cuentas.first { $0.id == cuentaId } }
    private var valido: Bool { !concepto.isEmpty && (Formato.monto(de: monto) ?? 0) > 0 && opciones != nil }

    /// Lo que se puede elegir según de dónde sale.
    private var cosas: [PorComprar] {
        (opciones?.deseos ?? []).filter { $0.proyecto.isEmpty == (origen == .deseo) }
    }

    var body: some View {
        Hoja(titulo: cambiando == nil ? "Planear compra" : "Cambiar compra", boton: cambiando == nil ? "Agregar" : "Guardar", habilitado: valido) {
            try await guardar()
        } contenido: {
            if cambiando == nil {
                Section {
                    Fichas(
                        opciones: [(.lista, "Súper"), (.deseo, "Deseo"), (.proyecto, "Proyecto"), (.otra, "Otra cosa")],
                        elegida: .init(get: { origen }, set: { origen = $0; elegirPrimero() })
                    )
                    .listRowInsets(.init(top: 8, leading: 12, bottom: 8, trailing: 0))
                    eleccion
                }
            }
            Section {
                TextField("Regalo, viaje…", text: $concepto)
                CampoMonto(titulo: "Monto", texto: $monto)
            }
            Section {
                DatePicker("Cuándo", selection: $fecha, in: min(fecha, .now)..., displayedComponents: .date)
                Picker("Con qué lo pagas", selection: $cuentaId) {
                    Text("Sin decidir").tag(Int?.none)
                    ForEach(opciones?.cuentas ?? []) { Text($0.cuenta).tag(Optional($0.id)) }
                }
            } footer: { Text(fallo ?? pista) }
        }
        .task { await preparar() }
    }

    @ViewBuilder private var eleccion: some View {
        switch origen {
        case .lista:
            if let listas = opciones?.listas, !listas.isEmpty {
                Picker("Lista", selection: .init(get: { listaId }, set: { elegir(lista: $0) })) {
                    ForEach(listas) { Text($0.nombre).tag(Optional($0.id)) }
                }
            } else { vacio("Arma tu lista en Más → Lista del súper.") }
        case .deseo, .proyecto:
            if cosas.isEmpty {
                vacio(origen == .deseo ? "No hay deseos por planear." : "Agrega lo que falta en Más → Proyectos.")
            } else {
                Picker("Cuál", selection: .init(get: { deseoId }, set: { elegir(deseo: $0) })) {
                    ForEach(cosas) { cosa in
                        Text(cosa.proyecto.isEmpty ? cosa.nombre : "\(cosa.proyecto): \(cosa.nombre)").tag(Optional(cosa.id))
                    }
                }
            }
        case .otra: EmptyView()
        }
    }

    private func vacio(_ texto: String) -> some View {
        Text(opciones == nil ? "Cargando…" : texto).font(.subheadline).foregroundStyle(Tema.tenue)
    }

    /// Qué dinero usa, antes de guardarlo.
    private var pista: String {
        guard let cuenta else { return "Sin cuenta, sale de tu efectivo del mes. Se registra hasta que la marques en el plan." }
        switch cuenta.tipo {
        case "Vales": return "Tienes \(Formato.pesos(cuenta.saldo)) en vales. No usa tu efectivo."
        case "Crédito": return "Se paga con la tarjeta: cuenta en el mes en que toca pagarla, o en éste si no tiene día de corte y de pago."
        default: return "Hoy hay \(Formato.pesos(cuenta.saldo)). Sale de tu efectivo del mes."
        }
    }

    // MARK: Elegir

    private func elegirPrimero() {
        (listaId, deseoId, concepto, monto) = (nil, nil, "", "")
        switch origen {
        case .lista:
            elegir(lista: opciones?.listas.first?.id)
            cuentaId = opciones?.cuentaDelSuper
        case .deseo, .proyecto:
            elegir(deseo: cosas.first?.id)
            cuentaId = opciones?.cuentaDeSiempre
        case .otra: cuentaId = opciones?.cuentaDeSiempre
        }
    }

    private func elegir(lista id: Int?) {
        listaId = id
        guard let lista = opciones?.listas.first(where: { $0.id == id }) else { return }
        (concepto, monto) = (lista.nombre, lista.total > 0 ? Formato.editable(lista.total) : "")
    }

    private func elegir(deseo id: Int?) {
        deseoId = id
        guard let cosa = opciones?.deseos.first(where: { $0.id == id }) else { return }
        (concepto, monto) = (cosa.nombre, cosa.costo > 0 ? Formato.editable(cosa.costo) : "")
    }

    private func preparar() async {
        guard opciones == nil else { return }
        fecha = max(fechaInicial, Calendar.current.startOfDay(for: .now))
        do {
            opciones = try await servidor.pedir("plan/opciones")
        } catch {
            fallo = error.localizedDescription
            return
        }
        switch inicial {
        case .cambiar(let gasto):
            (concepto, monto, cuentaId) = (gasto.concepto, Formato.editable(gasto.monto), gasto.cuentaId)
            fecha = Fecha.de(gasto.fecha) ?? fecha
        case .lista(let id):
            origen = .lista
            elegirPrimero()
            elegir(lista: id)
        case .deseo(let id):
            origen = opciones?.deseos.first { $0.id == id }?.proyecto.isEmpty == false ? .proyecto : .deseo
            elegirPrimero()
            elegir(deseo: id)
        case .nada:
            origen = opciones?.listas.isEmpty == false ? .lista : .otra
            elegirPrimero()
        }
    }

    private func guardar() async throws {
        let dia = Fecha.texto(fecha), mes = String(dia.prefix(7))
        var cuerpo: [String: Any?] = [
            "concepto": concepto, "monto": Formato.monto(de: monto), "fecha": dia, "cuenta_id": cuentaId,
        ]
        if let gasto = cambiando {
            let _: Plan = try await servidor.escribir("PUT", "plan/\(mes)/gastos/\(gasto.id)", cuerpo)
        } else {
            cuerpo["lista_id"] = .some(origen == .lista ? listaId : nil)
            cuerpo["deseo_id"] = .some([.deseo, .proyecto].contains(origen) ? deseoId : nil)
            let _: Plan = try await servidor.escribir("POST", "plan/\(mes)/gastos", cuerpo)
        }
        alGuardar(mes)
    }
}
