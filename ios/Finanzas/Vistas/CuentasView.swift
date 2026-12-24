import Charts
import SwiftUI

/// Lo que tienes, menos lo que debes, es lo que vales.
struct CuentasView: View {
    var body: some View {
        NavigationStack {
            Cargador<Cuentas, _>(ruta: "cuentas") { datos in
                Panel(relleno: 16) {
                    Text("Patrimonio neto").font(.subheadline).foregroundStyle(Tema.tenue)
                    Text(Formato.pesos(datos.resumen.patrimonioNeto))
                        .font(.system(size: 36, weight: .semibold)).minimumScaleFactor(0.6).lineLimit(1)
                    Cambio(serie: datos.series.patrimonioNeto, deuda: false, desde: datos.cierre)
                    if datos.evolucion.count > 1 { Evolucion(cierres: datos.evolucion).padding(.top, 14) }
                }
                Text("\(Formato.pesos(datos.resumen.liquidos)) disponibles de inmediato.")
                    .font(.footnote).foregroundStyle(Tema.tenue)
                ForEach(datos.descuadres, id: \.self) { tramo in
                    AvisoView(aviso: Aviso(
                        nivel: "aviso",
                        texto: "\(tramo.cuenta) no cuadra del \(Fecha.corta(tramo.desde)) al \(Fecha.corta(tramo.hasta)): \(tramo.diferencia > 0 ? "entraron" : "salieron") \(Formato.pesos(abs(tramo.diferencia))) sin registrarse."
                    ))
                }
                lado(datos.tienes, cierre: datos.cierre)
                lado(datos.debes, cierre: datos.cierre)
                if !datos.enCero.isEmpty {
                    Rotulo("En cero")
                    Panel {
                        ForEach(Array(datos.enCero.enumerated()), id: \.offset) { indice, cuenta in
                            if indice > 0 { Separador() }
                            enlace(cuenta, cierre: datos.cierre)
                        }
                    }
                }
            }
            .navigationTitle("Cuentas")
        }
    }

    @ViewBuilder private func lado(_ lado: LadoBalance, cierre: String) -> some View {
        HStack {
            Text(lado.titulo).font(.title3.weight(.semibold))
            Spacer()
            Text(Formato.pesos(lado.total)).font(.title3.weight(.semibold).monospacedDigit())
        }
        .padding(.top, 14)
        if lado.grupos.isEmpty { Text("Nada de este lado.").foregroundStyle(Tema.tenue) }
        ForEach(lado.grupos, id: \.nombre) { grupo in
            Rotulo(grupo.nombre, detalle: grupo.cuentas.count > 1 ? Formato.pesos(grupo.subtotal) : nil)
            Panel {
                ForEach(Array(grupo.cuentas.enumerated()), id: \.offset) { indice, cuenta in
                    if indice > 0 { Separador() }
                    enlace(cuenta, cierre: cierre)
                }
            }
        }
    }

    @ViewBuilder private func enlace(_ cuenta: Cuenta, cierre: String) -> some View {
        if let id = cuenta.id {
            NavigationLink { CuentaDetalle(id: id, cuenta: cuenta) } label: { CuentaFila(cuenta: cuenta, cierre: cierre) }
                .buttonStyle(.plain)
        } else {
            CuentaFila(cuenta: cuenta, cierre: cierre)
        }
    }
}

private struct CuentaFila: View {
    let cuenta: Cuenta
    let cierre: String

    var body: some View {
        HStack(spacing: 10) {
            VStack(alignment: .leading, spacing: 2) {
                Text(cuenta.nombre)
                if !cuenta.nota.isEmpty {
                    Text(cuenta.nota).font(.caption).foregroundStyle(cuenta.alerta ? Tema.malo : Tema.tenue)
                }
            }
            Spacer(minLength: 4)
            VStack(alignment: .trailing, spacing: 2) {
                Text(Formato.pesos(cuenta.saldo)).monospacedDigit()
                Cambio(serie: cuenta.serie, deuda: cuenta.esDeuda, desde: nil)
            }
            .layoutPriority(1)
            if cuenta.id != nil { Image(systemName: "chevron.right").font(.caption2).foregroundStyle(Tema.tenue) }
        }
        .padding(.vertical, 9)
        .contentShape(.rect)
        .accessibilityElement(children: .combine)
    }
}

/// Cuánto cambió desde el cierre del mes pasado. En una deuda, bajar es bueno.
private struct Cambio: View {
    let serie: [Double]
    let deuda: Bool
    let desde: String?

    var body: some View {
        if let primero = serie.first, let ultimo = serie.last, abs(ultimo - primero) >= 0.005 {
            let diferencia = ultimo - primero
            HStack(spacing: 3) {
                Image(systemName: diferencia > 0 ? "arrow.up" : "arrow.down").imageScale(.small)
                Text(Formato.pesos(abs(diferencia))).monospacedDigit()
                if let desde { Text("desde el \(Fecha.corta(desde))").foregroundStyle(Tema.tenue) }
            }
            .font(.caption)
            .foregroundStyle((diferencia > 0) != deuda ? Tema.bueno : Tema.malo)
        }
    }
}

private struct Evolucion: View {
    let cierres: [CierreMensual]
    @State private var elegida: Date?

    private var puntos: [(fecha: Date, monto: Double)] {
        cierres.compactMap { cierre in Fecha.de(cierre.periodo + "-01").map { ($0, cierre.patrimonioNeto) } }
    }

    var body: some View {
        let visto = elegida.flatMap { fecha in puntos.min { abs($0.fecha.timeIntervalSince(fecha)) < abs($1.fecha.timeIntervalSince(fecha)) } }
        VStack(alignment: .leading, spacing: 8) {
            Text(visto.map { "\($0.fecha.formatted(.dateTime.month(.wide).year().locale(Formato.localidad))): \(Formato.pesos($0.monto))" } ?? "Al cierre de cada mes")
                .font(.caption.monospacedDigit()).foregroundStyle(Tema.tenue)
            Chart {
                ForEach(puntos, id: \.fecha) { punto in
                    LineMark(x: .value("Mes", punto.fecha), y: .value("Patrimonio", punto.monto))
                        .lineStyle(.init(lineWidth: 2)).foregroundStyle(Tema.serie1)
                }
                RuleMark(y: .value("Cero", 0)).foregroundStyle(Tema.tenue).lineStyle(.init(lineWidth: 1))
                if let visto {
                    PointMark(x: .value("Mes", visto.fecha), y: .value("Patrimonio", visto.monto)).foregroundStyle(Tema.serie1)
                }
            }
            .chartXSelection(value: $elegida)
            .ejesDePesos()
            .chartXAxis {
                AxisMarks(values: .stride(by: .month, count: max(1, puntos.count / 4))) {
                    AxisValueLabel(format: .dateTime.month(.abbreviated).locale(Formato.localidad)).foregroundStyle(Tema.tenue)
                }
            }
            .frame(height: 130)
        }
    }
}

struct CuentaDetalle: View {
    let id: Int
    let cuenta: Cuenta
    @State private var verificando = false

    var body: some View {
        ListaMovimientos(parametros: ["cuenta": cuenta.nombre], desdeCuenta: id) {
            Section {
                VStack(alignment: .leading, spacing: 4) {
                    Text(cuenta.esDeuda ? "Debes" : "Tienes").font(.subheadline).foregroundStyle(Tema.tenue)
                    Text(Formato.pesos(cuenta.saldo)).font(.system(size: 32, weight: .semibold))
                    Text(cuenta.verificadoEl.map { "Verificado el \(Fecha.corta($0))" } ?? "Sin verificar: se suma desde cero")
                        .font(.caption).foregroundStyle(Tema.tenue)
                }
                Button("Verificar saldo", systemImage: "checkmark.seal") { verificando = true }
            }
            .listRowBackground(Tema.panel)
        }
        .navigationTitle(cuenta.nombre)
        .navigationBarTitleDisplayMode(.inline)
        .sheet(isPresented: $verificando) { VerificarHoja(id: id, cuenta: cuenta) }
    }
}

private struct VerificarHoja: View {
    @Environment(Servidor.self) private var servidor
    let id: Int
    let cuenta: Cuenta
    @State private var saldo = ""
    @State private var fecha = Date.now

    var body: some View {
        Hoja(titulo: "Verificar saldo", habilitado: Formato.monto(de: saldo) != nil) {
            let _: Cuentas = try await servidor.escribir("POST", "cuentas/\(id)/saldo", [
                "fecha": Fecha.texto(fecha), "saldo": Formato.monto(de: saldo),
            ])
        } contenido: {
            Section {
                CampoMonto(titulo: cuenta.esDeuda ? "Debes" : "Saldo", texto: $saldo)
                DatePicker("Al cierre del", selection: $fecha, in: ...Date.now, displayedComponents: .date)
            } header: { Text(cuenta.nombre) } footer: {
                Text("Pon lo que dice la app del banco. Desde esa fecha se calcula el saldo de hoy; aquí van \(Formato.pesos(cuenta.saldo)).")
            }
        }
        .presentationDetents([.medium])
    }
}
