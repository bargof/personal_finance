import SwiftUI

// Lo que manda la API (`src/finanzas/api`), con los nombres en camelCase.

struct Renglon: Decodable, Hashable {
    let concepto: String
    let monto: Double
    let detalle: String
    let total: Bool
}

struct SeccionDesglose: Decodable, Hashable {
    let titulo: String
    let renglones: [Renglon]
    let nota: String
}

struct Cifra: Decodable, Identifiable, Hashable {
    let clave, titulo: String
    let monto: Double
    let detalle, tono: String
    let desglose: [SeccionDesglose]
    var id: String { clave }
}

struct Aviso: Decodable, Hashable {
    let nivel, texto: String
}

struct Movimiento: Decodable, Identifiable, Hashable {
    let id: Int
    let fecha, tipo: String
    let monto: Double
    let categoriaId: Int
    let categoria: String?
    let subcategoriaId: Int?
    let subcategoria: String?
    let cuentaId: Int
    let cuenta: String?
    let cuentaDestinoId: Int?
    let cuentaDestino: String?
    let medioPagoId: Int?
    let descripcion, descripcionBanco, empresa, lugar, hora: String?
    let necesidad, naturaleza: String?
    let recurrente, planeado: Bool
    let proyecto, etiquetas, nota: String?
    let estado: String
    let fechaPago: String?
    let pagado: Bool

    var titulo: String {
        [descripcion, empresa, descripcionBanco, categoria].compactMap { $0 }.first { !$0.isEmpty } ?? tipo
    }

    var esAdeudo: Bool { tipo == "Gasto" && estado == "Confirmado" && !pagado }

    var icono: String {
        switch tipo {
        case "Ingreso": "arrow.down.left"
        case "Gasto": "arrow.up.right"
        case "Transferencia": "arrow.left.arrow.right"
        default: "leaf"
        }
    }

    var color: Color {
        switch tipo {
        case "Ingreso": Tema.menta
        case "Gasto": Tema.durazno
        case "Transferencia": Tema.cielo
        default: Tema.lavanda
        }
    }
}

struct PaginaMovimientos: Decodable {
    let movimientos: [Movimiento]
    let hayMas: Bool
}

struct Guardado: Decodable {
    let movimiento: Movimiento
    let aviso: String
}

struct Parecido: Decodable, Identifiable {
    let id: Int
    let fecha: String
    let descripcion, cuenta: String?
    let monto: Double
}

// MARK: Catálogos

struct Categoria: Decodable, Identifiable, Hashable {
    let id: Int
    let nombre, tipo: String
}

struct Subcategoria: Decodable, Identifiable, Hashable {
    let id, categoriaId: Int
    let nombre: String
}

struct CuentaCatalogo: Decodable, Identifiable, Hashable {
    let id: Int
    let nombre, tipo: String
    let restringida: Bool
    let lado: String

    var esDeuda: Bool { lado == "Pasivo" }
    var guardaAhorro: Bool { tipo == "Ahorro" || tipo == "Inversión" }
    var esLiquida: Bool { ["Efectivo", "Débito", "Ahorro"].contains(tipo) }
}

struct MedioPago: Decodable, Identifiable, Hashable {
    let id: Int
    let nombre: String
}

struct TipoCaptura: Decodable, Hashable {
    let nombre, etiquetaCuenta: String
    let campos: [String]
}

struct Catalogos: Decodable {
    let categorias: [Categoria]
    let subcategorias: [Subcategoria]
    let cuentas: [CuentaCatalogo]
    let mediosPago: [MedioPago]
    let proyectos, empresas, lugares: [String]
    let tipos: [TipoCaptura]
}

// MARK: Inicio y objetivos

struct Meta: Decodable, Identifiable {
    let id: Int
    let objetivo: String
    let montoMeta, acumulado, pctAvance: Double
    let estado: String
    let fechaLimite: String?
    let aporteNecesario: Double?
}

struct Deseo: Decodable, Identifiable {
    let id: Int
    let nombre: String
    let costo: Double
    let enlace: String?
    let queda: Double
    let motivo: String
    let seguro: Bool
    /// Para cuándo está en el plan; vacío si no se ha planeado.
    let planeadoPara: String?
}

struct Compras: Decodable {
    let disponible, tope, colchon: Double
    let deseos: [Deseo]
}

struct DeseoComprado: Decodable, Identifiable {
    let id: Int
    let nombre: String
    let costo: Double
    let compradoEn: String?
}

struct ListaDeseos: Decodable {
    let disponible, tope, colchon: Double
    let deseos: [Deseo]
    let comprados: [DeseoComprado]
}

struct Proyecto: Decodable, Identifiable {
    let proyecto: String
    let descripcion: String?
    let presupuesto, gasto, disponible, pctUsado: Double?
    let activo: Bool?
    let movimientos: Int
    let porComprar: Double?
    let cosas: [Cosa]?
    var id: String { proyecto }
}

/// Algo que un proyecto necesita y se compra una vez.
struct Cosa: Decodable, Identifiable, Hashable {
    let id: Int
    let nombre: String
    let costo: Double
    let enlace, compradoEn, planeadoPara: String?
}

struct Articulo: Decodable, Hashable {
    let nombre: String
    let cantidad, precio: Double
}

/// Una lista del súper: plantilla con lo de siempre y lo que suele costar.
struct ListaSuper: Decodable, Identifiable, Hashable {
    let id: Int
    let nombre: String
    let total: Double
    let articulos: [Articulo]
}

struct Balance: Decodable {
    let activos, pasivos, patrimonioNeto: Double
}

struct Inicio: Decodable {
    let hoy, mes: String
    let cifras: [Cifra]
    let avisos: [Aviso]
    let balance: Balance
    let metas: [Meta]
    let compras: Compras
    let ultimos: [Movimiento]
}

// MARK: El plan

struct TraspasoPedido: Decodable, Hashable {
    let origenId, destinoId: Int?
    let monto: Double
    let descripcion: String
}

/// Lo que ya se sabe de una compra o un gasto fijo, para abrir su registro.
struct RegistroPedido: Decodable, Hashable {
    let clave: String
    let monto: Double
    let cuentaId, categoriaId: Int?
    let necesidad, etiquetas: String
    var esCompra: Bool { clave.hasPrefix("planeado:") }
}

struct RenglonPlan: Decodable, Identifiable, Hashable {
    let id: String
    let clave: String?
    let concepto: String
    let monto, aPagar: Double
    let detalle, razon, seccion, accion: String
    let opciones: [String]
    let decision: String?
    let decididoAMano: Bool
    let parte: Double?
    let traspaso: TraspasoPedido?
    let registro: RegistroPedido?

    var hecho: Bool { seccion == "hecho" }
}

struct Fondo: Decodable, Identifiable, Hashable {
    let cuentaId: Int
    let cuenta: String
    let saldoHoy, retiro: Double
    let sePuede: Bool
    let limite, abono: Int
    var id: Int { cuentaId }
}

struct GastoPlaneado: Decodable, Identifiable, Hashable {
    let id: Int
    let concepto: String
    let monto: Double
    let fecha: String?
    let cuentaId: Int?
    let cuenta, origen: String?

    var detalle: String {
        [origen ?? "Gasto planeado", fecha.map { "el \(Fecha.corta($0))" } ?? "", cuenta.map { "con \($0)" } ?? ""]
            .filter { !$0.isEmpty }.joined(separator: " · ")
    }
}

/// Un deseo o algo de un proyecto que todavía no está en el plan.
struct PorComprar: Decodable, Identifiable, Hashable {
    let id: Int
    let nombre: String
    let costo: Double
    let proyecto: String
}

struct CuentaDeCompra: Decodable, Identifiable, Hashable {
    let cuentaId: Int
    let cuenta, tipo: String
    let saldo: Double
    var id: Int { cuentaId }
}

struct OpcionesDeCompra: Decodable {
    let listas: [ListaSuper]
    let deseos: [PorComprar]
    let cuentas: [CuentaDeCompra]
    let cuentaDelSuper, cuentaDeSiempre: Int?
}

struct ResumenMes: Decodable, Hashable {
    let empiezas, entra, aPagar, balance, pospones, intereses: Double
}

struct MesPlan: Decodable, Identifiable, Hashable {
    let mes, nombre: String
    let enCurso: Bool
    let cifras: [Cifra]
    let avisos: [Aviso]
    let renglones: [RenglonPlan]
    let hechos: Int
    let tieneDecisiones: Bool
    let fondos: [Fondo]
    let gastosPlaneados: [GastoPlaneado]
    let resumen: ResumenMes
    var id: String { mes }
    var corto: String { String(nombre.prefix(3)).capitalizandoInicial }
}

struct PasoFlujo: Decodable, Hashable {
    let fecha, concepto: String
    let entra, sale, saldo: Double
}

struct Cierre: Decodable {
    let nombre: String
    let efectivo, deudas, neto, intereses, fondo: Double
}

struct Plan: Decodable {
    let anio: Int
    let anios: [Int]
    let conLoRegistrado: Bool
    let meses: [MesPlan]
    let flujo: [PasoFlujo]
    let diaEnRojo: PasoFlujo?
    let cierre: Cierre?
}

// MARK: Cuentas

struct Cuenta: Decodable, Hashable {
    let id: Int?
    let nombre, tipo: String
    let esDeuda: Bool
    let saldo: Double
    let nota: String
    let alerta: Bool
    let verificadoEl: String?
    let serie: [Double]
}

struct GrupoCuentas: Decodable, Hashable {
    let nombre: String
    let subtotal: Double
    let cuentas: [Cuenta]
}

struct LadoBalance: Decodable, Hashable {
    let titulo: String
    let total: Double
    let grupos: [GrupoCuentas]
}

struct ResumenCuentas: Decodable {
    let activos, pasivos, patrimonioNeto, liquidos: Double
}

struct SeriesBalance: Decodable {
    let patrimonioNeto: [Double]
}

struct Descuadre: Decodable, Hashable {
    let cuenta, desde, hasta: String
    let diferencia: Double
}

struct CierreMensual: Decodable, Hashable {
    let periodo: String
    let patrimonioNeto: Double
}

struct Cuentas: Decodable {
    let resumen: ResumenCuentas
    let cierre: String
    let series: SeriesBalance
    let tienes, debes: LadoBalance
    let enCero: [Cuenta]
    let descuadres: [Descuadre]
    let evolucion: [CierreMensual]
}

// MARK: Análisis, presupuesto y fijos

struct Periodo: Decodable, Identifiable, Hashable {
    let clave, nombre: String
    var id: String { clave }
}

struct ResumenPeriodo: Decodable {
    let ingresos, gastos, ahorroInversion, tasaAhorro: Double
    let pctEsencial, pctDeseos, maxDeseos, gastosFijos, mesesFondo: Double
    let metaMesesFondo: Int
}

struct ComponenteScore: Decodable, Hashable {
    let componente: String
    let puntos, maximo: Double
}

struct MesTendencia: Decodable, Hashable {
    let periodo, etiqueta: String
    let ingresos, gastos, ahorroInversion: Double
}

struct GastoCategoria: Decodable, Hashable { let categoria: String; let gasto: Double }
struct GastoSubcategoria: Decodable, Hashable { let categoria: String; let subcategoria: String?; let gasto: Double }
struct GastoNombre: Decodable, Hashable { let nombre: String; let gasto: Double }
struct GastoDia: Decodable, Hashable { let dia: Int; let gasto: Double }

struct Fugas: Decodable {
    let microgastosMonto, microgastosCantidad, gastoNoPlaneado, deseosNoPlaneados: Double
}

struct Analisis: Decodable {
    let nombre: String
    let hayDatos: Bool
    let resumen: ResumenPeriodo
    let score: Int
    let scoreDesglose: [ComponenteScore]
    let accion: String
    let tendencia: [MesTendencia]
    let porCategoria: [GastoCategoria]
    let subcategorias: [GastoSubcategoria]
    let mezcla: [GastoNombre]
    let calendario: [GastoDia]
    let fugas: Fugas
}

struct LineaPresupuesto: Decodable, Hashable {
    let categoria: String
    let presupuestoActivo, gastoDelMes, disponible: Double
    let pctUsado: Double?
    let estado: String
}

struct Presupuesto: Decodable {
    let nombre: String
    let presupuesto, gasto: Double
    let lineas: [LineaPresupuesto]
}

struct GastoFijo: Decodable, Identifiable {
    let id: Int
    let servicio, clase, frecuencia: String
    let costoPorCobro, costoMensual: Double
    let proximoCobro, cuenta: String?
    let activa: Bool
}

struct IngresoFijo: Decodable, Identifiable {
    let id: Int
    let concepto: String
    let monto: Double
    let dia: Int
    let cuenta: String?
    let activo: Bool
}

struct DeudaFija: Decodable, Identifiable {
    let cuentaId: Int
    let cuenta: String
    let deuda: Double
    let pendiente: Double?
    let fechaLimite, estado, fuente: String?
    var id: Int { cuentaId }
}

struct ResumenFijos: Decodable { let costoMensual, fijosMensual, suscripcionesMensual: Double }

struct Fijos: Decodable {
    let resumen: ResumenFijos
    let gastos: [GastoFijo]
    let ingresos: [IngresoFijo]
    let deudas: [DeudaFija]
}
