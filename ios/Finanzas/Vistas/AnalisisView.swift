import Charts
import SwiftUI

/// El selector de periodo, en la barra de arriba.
private struct MenuPeriodo: View {
    @Environment(Servidor.self) private var servidor
    @Binding var periodo: String?
    var conHistorico = true
    @State private var periodos: [Periodo] = []

    var body: some View {
        Menu {
            Picker("Periodo", selection: $periodo) {
                ForEach(periodos.filter { conHistorico || $0.clave != "historico" }) {
                    Text($0.nombre.capitalizandoInicial).tag(Optional($0.clave))
                }
            }
        } label: { Label("Periodo", systemImage: "calendar") }
        .task {
            periodos = (try? await servidor.pedir("periodos")) ?? []
        }
    }
}

struct AnalisisView: View {
    @State private var periodo: String?

    var body: some View {
        Cargador<Analisis, _>(ruta: "analisis", parametros: ["periodo": periodo]) { datos in
            Text(datos.nombre.capitalizandoInicial).font(.title3.weight(.semibold))
            Panel {
                FilaMonto(titulo: "Ingresos", monto: Formato.pesos(datos.resumen.ingresos))
                Separador()
                FilaMonto(titulo: "Gastos", monto: Formato.pesos(datos.resumen.gastos))
                Separador()
                FilaMonto(
                    titulo: "Ahorro e inversión", detalle: "\(Formato.porcentaje(datos.resumen.tasaAhorro)) de lo que entró",
                    monto: Formato.pesos(datos.resumen.ahorroInversion)
                )
            }
            if datos.hayDatos {
                BarrasGasto(titulo: "En qué se fue", datos: datos.porCategoria.prefix(8).map { ($0.categoria, $0.gasto) })
                if datos.mezcla.count > 1 { BarrasGasto(titulo: "Esencial o deseo", datos: datos.mezcla.map { ($0.nombre, $0.gasto) }) }
            } else {
                ContentUnavailableView("Sin movimientos", systemImage: "chart.bar", description: Text("Elige otro periodo arriba."))
            }
            Tendencia(meses: datos.tendencia)
            if datos.hayDatos {
                Calendario(dias: datos.calendario)
                Rotulo("Fugas")
                Panel {
                    FilaMonto(titulo: "Microgastos", detalle: "\(Int(datos.fugas.microgastosCantidad)) movimientos", monto: Formato.pesos(datos.fugas.microgastosMonto))
                    Separador()
                    FilaMonto(titulo: "Gasto no planeado", monto: Formato.pesos(datos.fugas.gastoNoPlaneado))
                    Separador()
                    FilaMonto(titulo: "Deseos no planeados", monto: Formato.pesos(datos.fugas.deseosNoPlaneados))
                }
                Panel {
                    DisclosureGroup("Por subcategoría") {
                        ForEach(datos.subcategorias, id: \.self) { fila in
                            Separador()
                            FilaMonto(titulo: fila.subcategoria ?? "Sin subcategoría", detalle: fila.categoria, monto: Formato.pesos(fila.gasto))
                        }
                    }
                }
            }
            Panel {
                DisclosureGroup("Score financiero: \(datos.score) / 100") {
                    ForEach(datos.scoreDesglose, id: \.self) { parte in
                        Separador()
                        FilaMonto(titulo: parte.componente, monto: "\(parte.puntos.formatted(.number.precision(.fractionLength(0...1)))) / \(Int(parte.maximo))")
                    }
                    Separador()
                    FilaMonto(titulo: "Fondo de emergencia", detalle: "objetivo \(datos.resumen.metaMesesFondo) meses", monto: "\(datos.resumen.mesesFondo.formatted(.number.precision(.fractionLength(1)))) meses")
                    Text(datos.accion).font(.footnote).foregroundStyle(Tema.tenue).padding(.top, 6)
                }
            }
        }
        .navigationTitle("Análisis")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar { MenuPeriodo(periodo: $periodo) }
    }
}

/// Barras de un solo color con su cifra escrita: es magnitud, no identidad.
private struct BarrasGasto: View {
    let titulo: String
    let datos: [(nombre: String, gasto: Double)]

    var body: some View {
        let maximo = datos.map(\.gasto).max() ?? 1
        Rotulo(titulo)
        Panel {
            ForEach(datos, id: \.nombre) { fila in
                VStack(spacing: 5) {
                    HStack {
                        Text(fila.nombre)
                        Spacer()
                        Text(Formato.pesos(fila.gasto, centavos: false)).monospacedDigit()
                    }
                    .font(.subheadline)
                    Barra(avance: fila.gasto / max(maximo, 1), color: Tema.serie1)
                }
                .padding(.vertical, 6)
                .accessibilityElement(children: .combine)
            }
        }
    }
}

private struct Tendencia: View {
    let meses: [MesTendencia]
    @State private var elegido: String?

    var body: some View {
        let visto = meses.first { $0.periodo == elegido } ?? meses.last
        Rotulo("Doce meses")
        Panel {
            HStack(spacing: 14) {
                leyenda("Ingresos", visto?.ingresos, Tema.serie1)
                leyenda("Gastos", visto?.gastos, Tema.serie2)
                Spacer()
                Text(visto?.etiqueta ?? "").font(.caption).foregroundStyle(Tema.tenue)
            }
            .padding(.bottom, 10)
            Chart(meses, id: \.periodo) { mes in
                BarMark(x: .value("Mes", mes.periodo), y: .value("Monto", mes.ingresos), width: .ratio(0.75))
                    .foregroundStyle(Tema.serie1).position(by: .value("Serie", "Ingresos")).clipShape(.rect(topLeadingRadius: 2, topTrailingRadius: 2))
                    .opacity(elegido == nil || elegido == mes.periodo ? 1 : 0.4)
                BarMark(x: .value("Mes", mes.periodo), y: .value("Monto", mes.gastos), width: .ratio(0.75))
                    .foregroundStyle(Tema.serie2).position(by: .value("Serie", "Gastos")).clipShape(.rect(topLeadingRadius: 2, topTrailingRadius: 2))
                    .opacity(elegido == nil || elegido == mes.periodo ? 1 : 0.4)
            }
            .chartXSelection(value: $elegido)
            .chartLegend(.hidden)
            .ejesDePesos()
            .chartXAxis {
                AxisMarks { valor in
                    AxisValueLabel { if let clave = valor.as(String.self) { Text(inicial(clave)).foregroundStyle(Tema.tenue) } }
                }
            }
            .frame(height: 170)
        }
    }

    private func inicial(_ periodo: String) -> String {
        let letras = ["E", "F", "M", "A", "M", "J", "J", "A", "S", "O", "N", "D"]
        guard let mes = Int(periodo.suffix(2)), (1...12).contains(mes) else { return "" }
        return letras[mes - 1]
    }

    private func leyenda(_ nombre: String, _ monto: Double?, _ color: Color) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            HStack(spacing: 5) {
                RoundedRectangle(cornerRadius: 2).fill(color).frame(width: 9, height: 9)
                Text(nombre).font(.caption).foregroundStyle(Tema.tenue)
            }
            Text(Formato.pesos(monto ?? 0, centavos: false)).font(.subheadline.monospacedDigit())
        }
    }
}

private struct Calendario: View {
    let dias: [GastoDia]
    @State private var elegido: Int?

    var body: some View {
        let visto = dias.first { $0.dia == elegido }
        Rotulo("Gasto por día", detalle: visto.map { "día \($0.dia): \(Formato.pesos($0.gasto))" } ?? "\(dias.filter { $0.gasto == 0 }.count) días sin gasto")
        Panel {
            Chart(dias, id: \.dia) { dia in
                BarMark(x: .value("Día", dia.dia), y: .value("Gasto", dia.gasto), width: .fixed(6))
                    .foregroundStyle(Tema.serie1).cornerRadius(2)
                    .opacity(elegido == nil || elegido == dia.dia ? 1 : 0.4)
            }
            .chartXSelection(value: $elegido)
            .chartXScale(domain: 0...32)
            .ejesDePesos()
            .chartXAxis { AxisMarks(values: [1, 8, 15, 22, 29]) { AxisValueLabel().foregroundStyle(Tema.tenue) } }
            .frame(height: 140)
        }
    }
}

struct PresupuestoView: View {
    @State private var periodo: String?

    private func color(_ estado: String) -> Color {
        switch estado {
        case "Excedido": Tema.malo
        case "Atención": Tema.aviso
        default: Tema.acento
        }
    }

    var body: some View {
        Cargador<Presupuesto, _>(ruta: "presupuesto", parametros: ["periodo": periodo]) { datos in
            Text(datos.nombre.capitalizandoInicial).font(.title3.weight(.semibold))
            Panel {
                FilaMonto(titulo: "Presupuesto", monto: Formato.pesos(datos.presupuesto))
                Separador()
                FilaMonto(titulo: "Gastado", monto: Formato.pesos(datos.gasto))
                Separador()
                FilaMonto(
                    titulo: "Queda", monto: Formato.pesos(datos.presupuesto - datos.gasto),
                    color: datos.gasto > datos.presupuesto ? Tema.malo : Tema.tinta, fuerte: true
                )
            }
            if datos.lineas.isEmpty {
                Text("Sin presupuesto ni gasto en este mes.").foregroundStyle(Tema.tenue)
            } else {
                Rotulo("Por categoría")
                Panel {
                    ForEach(datos.lineas, id: \.self) { linea in
                        VStack(alignment: .leading, spacing: 5) {
                            HStack {
                                Text(linea.categoria)
                                Spacer()
                                Text(Formato.pesos(linea.gastoDelMes, centavos: false)).monospacedDigit()
                            }
                            Barra(avance: linea.pctUsado ?? 0, color: color(linea.estado))
                            Text(linea.presupuestoActivo > 0 ? "de \(Formato.pesos(linea.presupuestoActivo, centavos: false)) · \(linea.estado)" : linea.estado)
                                .font(.caption).foregroundStyle(Tema.tenue)
                        }
                        .padding(.vertical, 7)
                        .accessibilityElement(children: .combine)
                    }
                }
            }
            Text("Los montos se editan en la web.").font(.footnote).foregroundStyle(Tema.tenue)
        }
        .navigationTitle("Presupuesto")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar { MenuPeriodo(periodo: $periodo, conHistorico: false) }
    }
}

struct FijosView: View {
    var body: some View {
        Cargador<Fijos, _>(ruta: "fijos") { datos in
            Rotulo("Gastos fijos y suscripciones", detalle: "\(Formato.pesos(datos.resumen.costoMensual)) al mes")
            Panel {
                ForEach(Array(datos.gastos.enumerated()), id: \.element.id) { indice, gasto in
                    if indice > 0 { Separador() }
                    FilaMonto(
                        titulo: gasto.servicio,
                        detalle: [
                            gasto.activa ? gasto.frecuencia : "Dado de baja",
                            gasto.proximoCobro.map { "próximo \(Fecha.cortaConAnio($0))" } ?? "", gasto.cuenta ?? "",
                        ].filter { !$0.isEmpty }.joined(separator: " · "),
                        monto: Formato.pesos(gasto.costoPorCobro), color: gasto.activa ? Tema.tinta : Tema.tenue
                    )
                }
                if datos.gastos.isEmpty { Text("Ninguno.").foregroundStyle(Tema.tenue) }
            }
            Rotulo("Ingresos fijos")
            Panel {
                ForEach(Array(datos.ingresos.enumerated()), id: \.element.id) { indice, ingreso in
                    if indice > 0 { Separador() }
                    FilaMonto(
                        titulo: ingreso.concepto,
                        detalle: ["Día \(ingreso.dia)", ingreso.cuenta ?? "", ingreso.activo ? "" : "inactivo"].filter { !$0.isEmpty }.joined(separator: " · "),
                        monto: Formato.pesos(ingreso.monto), color: ingreso.activo ? Tema.tinta : Tema.tenue
                    )
                }
                if datos.ingresos.isEmpty { Text("Ninguno.").foregroundStyle(Tema.tenue) }
            }
            Rotulo("Lo que debes")
            Panel {
                ForEach(Array(datos.deudas.enumerated()), id: \.element.id) { indice, deuda in
                    if indice > 0 { Separador() }
                    FilaMonto(titulo: deuda.cuenta, detalle: detalle(deuda), monto: Formato.pesos(deuda.deuda),
                              colorDetalle: deuda.estado == "Vencido" ? Tema.malo : Tema.tenue)
                }
                if datos.deudas.isEmpty { Text("Sin deudas.").foregroundStyle(Tema.tenue) }
            }
            Text("Se dan de alta y se corrigen en la web.").font(.footnote).foregroundStyle(Tema.tenue)
        }
        .navigationTitle("Fijos y deudas")
        .navigationBarTitleDisplayMode(.inline)
    }

    private func detalle(_ deuda: DeudaFija) -> String {
        guard let estado = deuda.estado, !estado.isEmpty else { return "Sin fecha de pago" }
        guard let pendiente = deuda.pendiente, pendiente > 0 else { return "Al corriente" }
        let limite = deuda.fechaLimite.map { " antes del \(Fecha.corta($0))" } ?? ""
        return "\(estado): \(Formato.pesos(pendiente))\(limite)"
    }
}
