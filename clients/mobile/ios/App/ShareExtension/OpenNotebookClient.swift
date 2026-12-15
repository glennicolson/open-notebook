import Foundation

enum ClientError: LocalizedError {
    case notConfigured
    case unauthorized
    case rateLimited(retryAfter: String?)
    case http(status: Int, detail: String?)
    case network(String)
    case invalidResponse
    case message(String)

    var errorDescription: String? {
        switch self {
        case .notConfigured:
            return "Open the Open Notebook app and connect it to your server first."
        case .unauthorized:
            return "The access key is missing, invalid or revoked. Open the Open Notebook app, then enter a key from Settings > Access keys in the web app."
        case let .rateLimited(retryAfter):
            if let retryAfter = retryAfter { return "Too many requests. Try again in \(retryAfter) seconds." }
            return "Too many requests. Try again shortly."
        case let .http(status, detail):
            if let detail = detail, !detail.isEmpty { return "The server returned HTTP \(status): \(detail)" }
            return "The server returned HTTP \(status)."
        case let .network(reason):
            return "Could not reach your Open Notebook server (\(reason))."
        case .invalidResponse:
            return "The server's answer could not be read."
        case let .message(text):
            return text
        }
    }
}

struct Notebook: Decodable {
    let id: String
    let name: String
    let archived: Bool?
    let sourceCount: Int?

    enum CodingKeys: String, CodingKey {
        case id, name, archived
        case sourceCount = "source_count"
    }
}

struct CaptureResult: Decodable {
    let sourceId: String?
    let status: String?
    let webPath: String?

    enum CodingKeys: String, CodingKey {
        case sourceId = "source_id"
        case status
        case webPath = "web_path"
    }
}

/// Minimal client for the endpoints the share extension needs.
struct OpenNotebookClient {
    let serverURL: String
    let accessKey: String?

    static func fromSharedStore() throws -> OpenNotebookClient {
        guard let server = SharedStore.serverURL() else { throw ClientError.notConfigured }
        return OpenNotebookClient(serverURL: server, accessKey: SharedStore.accessKey())
    }

    private func makeRequest(path: String, method: String, body: [String: Any]? = nil, timeout: TimeInterval) throws -> URLRequest {
        let base = serverURL.hasSuffix("/") ? String(serverURL.dropLast()) : serverURL
        guard let url = URL(string: base + path) else { throw ClientError.notConfigured }
        var request = URLRequest(url: url, timeoutInterval: timeout)
        request.httpMethod = method
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        if let key = accessKey, !key.isEmpty {
            request.setValue("Bearer \(key)", forHTTPHeaderField: "Authorization")
        }
        if let body = body {
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
            request.httpBody = try JSONSerialization.data(withJSONObject: body)
        }
        return request
    }

    private func send(_ request: URLRequest) async throws -> Data {
        let data: Data
        let response: URLResponse
        do {
            (data, response) = try await URLSession.shared.data(for: request)
        } catch {
            throw ClientError.network(error.localizedDescription)
        }
        guard let http = response as? HTTPURLResponse else { throw ClientError.invalidResponse }
        switch http.statusCode {
        case 200 ..< 300:
            return data
        case 401, 403:
            throw ClientError.unauthorized
        case 429:
            throw ClientError.rateLimited(retryAfter: http.value(forHTTPHeaderField: "Retry-After"))
        default:
            var detail: String?
            if let json = try? JSONSerialization.jsonObject(with: data) as? [String: Any] {
                detail = json["detail"] as? String
            }
            throw ClientError.http(status: http.statusCode, detail: detail)
        }
    }

    func notebooks() async throws -> [Notebook] {
        let request = try makeRequest(path: "/api/notebooks?archived=false&order_by=updated%20desc", method: "GET", timeout: 20)
        let data = try await send(request)
        do {
            return try JSONDecoder().decode([Notebook].self, from: data).filter { $0.archived != true }
        } catch {
            throw ClientError.invalidResponse
        }
    }

    func capture(notebookId: String, draft: CaptureDraft) async throws -> CaptureResult {
        let body = try ShareClassifier.captureBody(notebookId: notebookId, draft: draft)
        let request = try makeRequest(path: "/api/clients/capture", method: "POST", body: body, timeout: 60)
        let data = try await send(request)
        return (try? JSONDecoder().decode(CaptureResult.self, from: data)) ?? CaptureResult(sourceId: nil, status: nil, webPath: nil)
    }
}
