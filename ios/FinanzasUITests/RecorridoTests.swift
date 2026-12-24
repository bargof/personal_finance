import XCTest

/// Recorre la app contra un servidor de prueba, tocando lo que se usa a diario.
///
/// Escribe movimientos: nunca la apuntes a la base real. Sin las dos
/// variables no corre.
///
///     TEST_RUNNER_FINANZAS_URL=http://127.0.0.1:8000 \
///     TEST_RUNNER_FINANZAS_TOKEN=… TEST_RUNNER_FINANZAS_FOTOS=/tmp/fotos \
///     xcodebuild test -project ios/Finanzas.xcodeproj -scheme Finanzas …
final class RecorridoTests: XCTestCase {
    private var app: XCUIApplication!
    private let espera: TimeInterval = 40

    override func setUpWithError() throws {
        continueAfterFailure = false
        let entorno = ProcessInfo.processInfo.environment
        guard let url = entorno["FINANZAS_URL"], let token = entorno["FINANZAS_TOKEN"] else {
            throw XCTSkip("Faltan FINANZAS_URL y FINANZAS_TOKEN de un servidor de prueba.")
        }
        app = XCUIApplication()
        app.launchEnvironment = ["FINANZAS_URL": url, "FINANZAS_TOKEN": token]
    }

    private func abrir(pantalla: String? = nil, pestana: String? = nil) {
        if let pantalla { app.launchEnvironment["FINANZAS_PANTALLA"] = pantalla }
        if let pestana { app.launchEnvironment["FINANZAS_PESTANA"] = pestana }
        app.launch()
    }

    private func ver(_ texto: String, _ archivo: StaticString = #filePath, _ linea: UInt = #line) {
        let elemento = app.descendants(matching: .any).matching(NSPredicate(format: "label CONTAINS %@", texto)).firstMatch
        XCTAssertTrue(elemento.waitForExistence(timeout: espera), "No apareció «\(texto)»", file: archivo, line: linea)
    }

    private func foto(_ nombre: String) {
        let imagen = XCUIScreen.main.screenshot()
        if let carpeta = ProcessInfo.processInfo.environment["FINANZAS_FOTOS"] {
            try? imagen.pngRepresentation.write(to: URL(fileURLWithPath: "\(carpeta)/\(nombre).png"))
        }
        let adjunto = XCTAttachment(screenshot: imagen)
        adjunto.name = nombre
        adjunto.lifetime = .keepAlways
        add(adjunto)
    }

    func testRegistrarBuscarYBorrar() {
        let marca = "Prueba \(Int.random(in: 1000...9999))"
        abrir(pestana: "movimientos")
        app.buttons["Registrar"].firstMatch.tap()

        let monto = app.textFields["Monto"]
        XCTAssertTrue(monto.waitForExistence(timeout: espera))
        monto.tap()
        monto.typeText("123.45")
        let descripcion = app.textFields["Descripción"]
        descripcion.tap()
        descripcion.typeText(marca)
        foto("registrar")
        app.buttons["Guardar"].tap()

        ver(marca)
        ver("$123.45")
        foto("movimientos")

        let fila = app.buttons.matching(NSPredicate(format: "label CONTAINS %@", marca)).firstMatch
        fila.tap()
        XCTAssertTrue(app.navigationBars["Corregir"].waitForExistence(timeout: espera))
        foto("corregir")
        app.buttons["Cancelar"].tap()

        fila.swipeLeft()
        app.buttons["Borrar"].firstMatch.tap()
        ver("No se puede deshacer")
        app.buttons.matching(identifier: "Borrar").allElementsBoundByIndex.last?.tap()
        XCTAssertTrue(fila.waitForNonExistence(timeout: espera), "No se borró")
    }

    func testPlanearTacharYQuitarUnGasto() {
        let marca = "Regalo \(Int.random(in: 1000...9999))"
        abrir(pestana: "plan")
        ver("Lo que toca")
        foto("plan")

        let planear = app.buttons["Planear un gasto"]
        for _ in 0..<8 where !planear.isHittable { app.swipeUp() }
        foto("plan-abajo")
        planear.tap()
        let concepto = app.textFields["Regalo, viaje…"]
        XCTAssertTrue(concepto.waitForExistence(timeout: espera))
        concepto.tap()
        concepto.typeText(marca)
        app.textFields["0.00"].tap()
        app.textFields["0.00"].typeText("50")
        app.buttons["Agregar"].tap()

        let casilla = app.buttons["Marcar \(marca)"]
        XCTAssertTrue(casilla.waitForExistence(timeout: espera))
        for _ in 0..<8 where !casilla.isHittable { app.swipeDown(velocity: .slow) }
        casilla.tap()
        XCTAssertTrue(app.buttons["Hecho: \(marca)"].waitForExistence(timeout: espera), "No se tachó")
        foto("plan-tachado")

        let quitar = app.buttons["Quitar \(marca)"]
        for _ in 0..<8 where !quitar.isHittable { app.swipeUp(velocity: .slow) }
        quitar.tap()
        XCTAssertTrue(quitar.waitForNonExistence(timeout: espera), "No se quitó")

        for _ in 0..<8 { app.swipeDown() }
        app.buttons.matching(NSPredicate(format: "label BEGINSWITH 'Cómo termina'")).firstMatch.tap()
        ver("Mes por mes")
        foto("plan-anio")
    }

    func testInicioYCuentas() {
        abrir()
        ver("Queda después de pagar")
        foto("inicio")
        app.buttons.matching(NSPredicate(format: "label CONTAINS 'Queda después de pagar'")).firstMatch.tap()
        ver("Con tu plan")
        foto("desglose")
        app.buttons["Listo"].tap()

        app.tabBars.buttons["Cuentas"].tap()
        ver("Patrimonio neto")
        foto("cuentas")
        app.swipeUp()
        foto("cuentas-abajo")
    }

    func testPantallasDeMas() {
        for (pantalla, texto) in [
            ("analisis", "Doce meses"), ("presupuesto", "Presupuesto"), ("fijos", "Lo que debes"),
            ("deseos", "Después del plan"), ("proyectos", "Proyectos"), ("conexion", "Tu servidor"),
        ] {
            abrir(pantalla: pantalla)
            ver(texto)
            foto(pantalla)
            if pantalla == "analisis" {
                app.swipeUp()
                foto("analisis-abajo")
            }
        }
    }
}
