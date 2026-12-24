import Foundation
import Observation
import Security

/// Lo que puede salir mal al hablar con el servidor, dicho para quien lo lee.
enum ErrorDeAPI: LocalizedError {
    case sinConfigurar, tokenInvalido, sinConexion, direccionInvalida, inseguro
    case mensaje(String)

    var errorDescription: String? {
        switch self {
        case .sinConfigurar: "Falta configurar la conexión con tu servidor."
        case .tokenInvalido: "El servidor no reconoce el token. Revísalo en Más → Conexión."
        case .sinConexion: "No se pudo llegar al servidor. Revisa que esté corriendo y que Tailscale esté conectado en los dos aparatos."
        case .direccionInvalida: "La dirección del servidor no es válida."
        case .inseguro: "Usa la dirección con https:// que da el servidor."
        case .mensaje(let texto): texto
        }
    }
}

/// El token vive en el llavero, sólo en este teléfono y sólo desbloqueado.
enum Llavero {
    private static let consulta: [String: Any] = [
        kSecClass as String: kSecClassGenericPassword,
        kSecAttrService as String: "com.bargof.finanzas",
        kSecAttrAccount as String: "token",
    ]

    static func leer() -> String {
        var busqueda = consulta
        busqueda[kSecReturnData as String] = true
        var resultado: CFTypeRef?
        guard SecItemCopyMatching(busqueda as CFDictionary, &resultado) == errSecSuccess,
              let datos = resultado as? Data else { return "" }
        return String(decoding: datos, as: UTF8.self)
    }

    @discardableResult
    static func guardar(_ token: String) -> Bool {
        SecItemDelete(consulta as CFDictionary)
        guard !token.isEmpty else { return true }
        var nuevo = consulta
        nuevo[kSecValueData as String] = Data(token.utf8)
        nuevo[kSecAttrAccessible as String] = kSecAttrAccessibleWhenUnlockedThisDeviceOnly
        return SecItemAdd(nuevo as CFDictionary, nil) == errSecSuccess
    }
}

/// La conexión con el servidor y el aviso de que algo cambió.
@MainActor
@Observable
final class Servidor {
    private(set) var direccion: String
    private(set) var token: String
    /// Sube con cada escritura: las pantallas abiertas se vuelven a cargar.
    private(set) var version = 0
    private(set) var catalogos: Catalogos?

    @ObservationIgnored private let sesion: URLSession = {
        // Efímera: nada de lo que llega se guarda en el disco del teléfono.
        let configuracion = URLSessionConfiguration.ephemeral
        configuracion.timeoutIntervalForRequest = 20
        configuracion.waitsForConnectivity = false
        return URLSession(configuration: configuracion)
    }()

    init() {
        direccion = UserDefaults.standard.string(forKey: "servidor") ?? ""
        token = Llavero.leer()
        #if DEBUG
        // Para el simulador: SIMCTL_CHILD_FINANZAS_URL y …_TOKEN.
        let entorno = ProcessInfo.processInfo.environment
        if let url = entorno["FINANZAS_URL"], let secreto = entorno["FINANZAS_TOKEN"] {
            direccion = url
            token = secreto
        }
        #endif
    }

    var configurado: Bool { !direccion.isEmpty && !token.isEmpty }

    /// Prueba la conexión y, sólo si sirve, la guarda.
    func conectar(direccion nueva: String, token nuevo: String) async throws {
        let limpia = try Self.normalizar(nueva)
        let secreto = nuevo.trimmingCharacters(in: .whitespacesAndNewlines)
        let previa = (direccion, token)
        (direccion, token) = (limpia, secreto)
        do {
            catalogos = try await pedir("catalogos")
        } catch {
            (direccion, token) = previa
            throw error
        }
        UserDefaults.standard.set(limpia, forKey: "servidor")
        guard Llavero.guardar(secreto) else {
            throw ErrorDeAPI.mensaje("Conectó, pero el teléfono no dejó guardar el token.")
        }
        version += 1
    }

    func desconectar() {
        Llavero.guardar("")
        UserDefaults.standard.removeObject(forKey: "servidor")
        (direccion, token, catalogos) = ("", "", nil)
    }

    /// Acepta «mi-mac.tailnet.ts.net:8443» y le pone https; http sólo para
    /// esta misma máquina, porque el token iría a la vista.
    static func normalizar(_ texto: String) throws -> String {
        var limpio = texto.trimmingCharacters(in: .whitespacesAndNewlines)
        while limpio.hasSuffix("/") { limpio.removeLast() }
        if !limpio.contains("://") { limpio = "https://" + limpio }
        guard let url = URL(string: limpio), let host = url.host(), !host.isEmpty else {
            throw ErrorDeAPI.direccionInvalida
        }
        guard url.scheme == "https" || ["localhost", "127.0.0.1"].contains(host) else {
            throw ErrorDeAPI.inseguro
        }
        return limpio
    }

    func refrescarCatalogos() async throws {
        catalogos = try await pedir("catalogos")
    }

    // MARK: Peticiones

    func pedir<T: Decodable>(_ ruta: String, _ parametros: [String: String?] = [:]) async throws -> T {
        try Self.decodificar(await enviar("GET", ruta, parametros: parametros))
    }

    /// Una escritura; al terminar, avisa a las pantallas.
    @discardableResult
    func escribir<T: Decodable>(
        _ metodo: String, _ ruta: String, _ cuerpo: [String: Any?] = [:], clave: String? = nil
    ) async throws -> T {
        let respuesta: T = try Self.decodificar(await enviar(metodo, ruta, cuerpo: cuerpo, clave: clave))
        version += 1
        return respuesta
    }

    func borrar(_ ruta: String) async throws {
        _ = try await enviar("DELETE", ruta)
        version += 1
    }

    private func enviar(
        _ metodo: String, _ ruta: String, parametros: [String: String?] = [:],
        cuerpo: [String: Any?]? = nil, clave: String? = nil
    ) async throws -> Data {
        guard configurado else { throw ErrorDeAPI.sinConfigurar }
        guard var partes = URLComponents(string: "\(direccion)/api/\(ruta)") else {
            throw ErrorDeAPI.direccionInvalida
        }
        let usados = parametros.compactMap { nombre, valor in valor.map { URLQueryItem(name: nombre, value: $0) } }
        if !usados.isEmpty { partes.queryItems = usados }
        // URLComponents deja pasar «+», que el servidor leería como espacio.
        partes.percentEncodedQuery = partes.percentEncodedQuery?.replacingOccurrences(of: "+", with: "%2B")
        guard let url = partes.url else { throw ErrorDeAPI.direccionInvalida }

        var peticion = URLRequest(url: url)
        peticion.httpMethod = metodo
        peticion.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        if let clave { peticion.setValue(clave, forHTTPHeaderField: "Idempotency-Key") }
        if let cuerpo {
            peticion.setValue("application/json", forHTTPHeaderField: "Content-Type")
            peticion.httpBody = try JSONSerialization.data(withJSONObject: cuerpo.mapValues { $0 ?? NSNull() })
        }

        let datos: Data, respuesta: URLResponse
        do {
            (datos, respuesta) = try await sesion.data(for: peticion)
        } catch let error as URLError where error.code == .cancelled {
            throw CancellationError()
        } catch is URLError {
            throw ErrorDeAPI.sinConexion
        }
        let codigo = (respuesta as? HTTPURLResponse)?.statusCode ?? 0
        switch codigo {
        case 200..<300: return datos
        case 401: throw ErrorDeAPI.tokenInvalido
        case 502, 503, 504: throw ErrorDeAPI.sinConexion
        default:
            let detalle = (try? JSONDecoder().decode([String: String].self, from: datos))?["detail"]
            throw ErrorDeAPI.mensaje(detalle ?? "El servidor respondió con un error (\(codigo)).")
        }
    }

    private static func decodificar<T: Decodable>(_ datos: Data) throws -> T {
        let decodificador = JSONDecoder()
        decodificador.keyDecodingStrategy = .convertFromSnakeCase
        do {
            return try decodificador.decode(T.self, from: datos)
        } catch {
            #if DEBUG
            print("No se pudo leer \(T.self): \(error)")
            #endif
            throw ErrorDeAPI.mensaje("La app no entendió la respuesta. Puede que el servidor tenga otra versión.")
        }
    }
}
