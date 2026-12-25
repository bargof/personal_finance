import SwiftUI

// MARK: Piezas

/// Un panel de vidrio: la pieza con que se arma casi todo.
struct Panel<Contenido: View>: View {
    var relleno: CGFloat = 14
    @ViewBuilder let contenido: Contenido

    var body: some View {
        VStack(alignment: .leading, spacing: 0) { contenido }
            .padding(relleno)
            .frame(maxWidth: .infinity, alignment: .leading)
            .vidrio()
    }
}

struct Rotulo: View {
    let texto: String
    var detalle: String?

    init(_ texto: String, detalle: String? = nil) {
        self.texto = texto
        self.detalle = detalle
    }

    var body: some View {
        HStack(alignment: .firstTextBaseline) {
            Text(texto).font(.subheadline.weight(.semibold)).foregroundStyle(Tema.tenue)
            Spacer()
            if let detalle { Text(detalle).font(.subheadline.monospacedDigit()).foregroundStyle(Tema.tinta) }
        }
        .padding(.top, 8)
        .accessibilityAddTraits(.isHeader)
    }
}

struct Separador: View {
    var body: some View { Rectangle().fill(Tema.borde).frame(height: 0.75) }
}

/// Concepto a la izquierda, monto a la derecha y una línea gris debajo.
struct FilaMonto: View {
    let titulo: String
    var detalle = ""
    let monto: String
    var color = Tema.tinta
    var colorDetalle = Tema.tenue
    var fuerte = false

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 12) {
            VStack(alignment: .leading, spacing: 2) {
                Text(titulo).fontWeight(fuerte ? .semibold : .regular)
                if !detalle.isEmpty { Text(detalle).font(.caption).foregroundStyle(colorDetalle) }
            }
            Spacer(minLength: 0)
            Text(monto).monospacedDigit().fontWeight(fuerte ? .semibold : .regular)
                .foregroundStyle(color).lineLimit(1).layoutPriority(1)
        }
        .padding(.vertical, 9)
        .contentShape(.rect)
        .accessibilityElement(children: .combine)
    }
}

/// Una barra de avance que cabe bajo un renglón.
struct Barra: View {
    let avance: Double
    var color = Tema.acento

    var body: some View {
        GeometryReader { marco in
            ZStack(alignment: .leading) {
                Capsule().fill(Tema.realce)
                Capsule().fill(LinearGradient(colors: [color.opacity(0.65), color], startPoint: .leading, endPoint: .trailing))
                    .frame(width: marco.size.width * min(max(avance, 0), 1))
            }
        }
        .frame(height: 6)
        .accessibilityHidden(true)
    }
}

struct AvisoView: View {
    let aviso: Aviso

    private var estilo: (String, Color) {
        switch aviso.nivel {
        case "error": ("exclamationmark.octagon.fill", Tema.malo)
        case "aviso": ("exclamationmark.triangle.fill", Tema.aviso)
        default: ("info.circle.fill", Tema.acento)
        }
    }

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 10) {
            Image(systemName: estilo.0).foregroundStyle(estilo.1)
            Text(aviso.texto).font(.subheadline)
            Spacer(minLength: 0)
        }
        .padding(12)
        .background(estilo.1.opacity(0.08), in: .rect(cornerRadius: 16, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: 16, style: .continuous).strokeBorder(estilo.1.opacity(0.22), lineWidth: 0.75))
    }
}

/// Un icono en su cuadrito de color tenue: el detalle que distingue.
struct Insignia: View {
    let simbolo: String
    var color = Tema.acento
    var lado: CGFloat = 32

    var body: some View {
        Image(systemName: simbolo)
            .font(.system(size: lado * 0.42, weight: .semibold))
            .foregroundStyle(color)
            .frame(width: lado, height: lado)
            .background(color.opacity(0.13), in: .rect(cornerRadius: lado * 0.31, style: .continuous))
            .accessibilityHidden(true)
    }
}

/// Botones en fila que se deslizan: un selector que no se aprieta en pantalla chica.
struct Fichas<Valor: Hashable>: View {
    let opciones: [(valor: Valor, nombre: String)]
    @Binding var elegida: Valor

    var body: some View {
        ScrollViewReader { lector in
            ScrollView(.horizontal, showsIndicators: false) {
                HStack(spacing: 8) {
                    ForEach(opciones, id: \.valor) { opcion in
                        let activa = opcion.valor == elegida
                        Button(opcion.nombre) { elegida = opcion.valor }
                            .font(.subheadline.weight(activa ? .semibold : .regular))
                            .padding(.horizontal, 14).frame(minHeight: 36)
                            .foregroundStyle(activa ? .white : Tema.tinta)
                            .contentShape(.capsule)
                            .buttonStyle(.plain)
                            .pastilla(activa: activa)
                            .accessibilityAddTraits(activa ? .isSelected : [])
                            .id(opcion.valor)
                    }
                }
            }
            .onAppear { lector.scrollTo(elegida, anchor: .center) }
            .onChange(of: elegida) { withAnimation { lector.scrollTo(elegida, anchor: .center) } }
        }
    }
}

struct FilaMovimiento: View {
    let movimiento: Movimiento
    /// Vista desde una cuenta: un traspaso que llega a ella suma.
    var desdeCuenta: Int?

    private var entra: Bool {
        movimiento.tipo == "Ingreso" || (desdeCuenta != nil && movimiento.cuentaDestinoId == desdeCuenta)
    }

    private var detalle: String {
        var partes: [String] = []
        if let destino = movimiento.cuentaDestino, !destino.isEmpty {
            partes.append("\(movimiento.cuenta ?? "") → \(destino)")
        } else {
            partes = [movimiento.categoria ?? "", movimiento.cuenta ?? ""]
        }
        if movimiento.estado == "Pendiente" { partes.append("pendiente") }
        return partes.filter { !$0.isEmpty }.joined(separator: " · ")
    }

    var body: some View {
        HStack(spacing: 12) {
            Insignia(simbolo: movimiento.icono, color: entra ? Tema.menta : movimiento.color)
            VStack(alignment: .leading, spacing: 2) {
                Text(movimiento.titulo).lineLimit(1)
                Text(detalle).font(.caption).foregroundStyle(Tema.tenue).lineLimit(1)
            }
            Spacer(minLength: 4)
            VStack(alignment: .trailing, spacing: 2) {
                Text((entra ? "+" : "") + Formato.pesos(movimiento.monto))
                    .monospacedDigit().foregroundStyle(entra ? Tema.bueno : Tema.tinta)
                if movimiento.esAdeudo {
                    Text("por pagar").font(.caption).foregroundStyle(Tema.aviso)
                }
            }
            .layoutPriority(1)
        }
        .contentShape(.rect)
        .accessibilityElement(children: .combine)
    }
}

// MARK: Cargar

/// Pide una ruta y dibuja lo que llega; se rehace al deslizar o al cambiar algo.
///
/// Mientras recarga deja lo anterior a la vista, y si falla lo dice arriba
/// sin borrarlo: un dato de hace un minuto sirve más que una pantalla vacía.
struct Cargador<T: Decodable, Contenido: View>: View {
    @Environment(Servidor.self) private var servidor
    let ruta: String
    var parametros: [String: String?] = [:]
    @ViewBuilder let contenido: (T) -> Contenido

    @State private var datos: T?
    @State private var fallo: String?

    private struct Pedido: Equatable {
        let ruta: String, parametros: [String: String?], version: Int
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 12) {
                if let fallo { AvisoView(aviso: Aviso(nivel: "error", texto: fallo)) }
                if let datos {
                    contenido(datos)
                } else if fallo == nil {
                    ProgressView().frame(maxWidth: .infinity, minHeight: 240)
                } else {
                    Button("Reintentar") { Task { await cargar() } }
                        .buttonStyle(.borderedProminent).tint(Tema.boton)
                }
            }
            .padding(.horizontal, 16).padding(.bottom, 24)
        }
        .fondoDeApp()
        .refreshable { await Task { await cargar() }.value }
        .task(id: Pedido(ruta: ruta, parametros: parametros, version: servidor.version)) { await cargar() }
    }

    private func cargar() async {
        do {
            let nuevos: T = try await servidor.pedir(ruta, parametros)
            if !Task.isCancelled { (datos, fallo) = (nuevos, nil) }
        } catch is CancellationError {
        } catch {
            if !Task.isCancelled { fallo = error.localizedDescription }
        }
    }
}

/// Guarda, y si no se pudo dice por qué sin cerrar lo que se estaba llenando.
struct BotonGuardar: View {
    let titulo: String
    var habilitado = true
    let accion: () async throws -> Void

    @State private var ocupado = false
    @State private var fallo: String?

    var body: some View {
        Button {
            guard !ocupado else { return }
            ocupado = true
            Task {
                do { try await accion() } catch { fallo = error.localizedDescription }
                ocupado = false
            }
        } label: {
            if ocupado { ProgressView() } else { Text(titulo).fontWeight(.semibold) }
        }
        .disabled(!habilitado || ocupado)
        .alert("No se guardó", isPresented: .init(get: { fallo != nil }, set: { if !$0 { fallo = nil } })) {
            Button("Entendido") {}
        } message: { Text(fallo ?? "") }
    }
}

/// Una hoja con formulario: cancelar a la izquierda, guardar a la derecha.
struct Hoja<Contenido: View>: View {
    let titulo: String
    var boton = "Guardar"
    var habilitado = true
    let guardar: () async throws -> Void
    @ViewBuilder let contenido: Contenido
    @Environment(\.dismiss) private var cerrar

    var body: some View {
        NavigationStack {
            Form { contenido.listRowBackground(Tema.panel) }
                .scrollContentBackground(.hidden)
                .fondoDeApp()
                .navigationTitle(titulo)
                .navigationBarTitleDisplayMode(.inline)
                .toolbar {
                    ToolbarItem(placement: .cancellationAction) { Button("Cancelar") { cerrar() } }
                    ToolbarItem(placement: .confirmationAction) {
                        BotonGuardar(titulo: boton, habilitado: habilitado) {
                            try await guardar()
                            cerrar()
                        }
                    }
                }
        }
    }
}

struct CampoMonto: View {
    let titulo: String
    @Binding var texto: String

    var body: some View {
        LabeledContent(titulo) {
            TextField("0.00", text: $texto)
                .keyboardType(.decimalPad).multilineTextAlignment(.trailing).monospacedDigit()
        }
    }
}
