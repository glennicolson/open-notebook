import UIKit
import UniformTypeIdentifiers

/// Share extension entry point (NSExtensionPrincipalClass).
///
/// Reads the link or text being shared, lets the user pick a notebook
/// (GET /api/notebooks) and adds it as a source (POST /api/clients/capture),
/// using the server URL and access key the app stored in the App Group.
class ShareViewController: UIViewController {
    private let picker = NotebookPickerViewController(style: .insetGrouped)

    override func viewDidLoad() {
        super.viewDidLoad()
        let nav = UINavigationController(rootViewController: picker)
        addChild(nav)
        nav.view.frame = view.bounds
        nav.view.autoresizingMask = [.flexibleWidth, .flexibleHeight]
        view.addSubview(nav.view)
        nav.didMove(toParent: self)

        picker.onCancel = { [weak self] in self?.cancel() }
        picker.onDone = { [weak self] in self?.finish() }

        Task { @MainActor in await self.start() }
    }

    @MainActor
    private func start() async {
        picker.showLoading("Reading what you shared…")
        do {
            let client = try OpenNotebookClient.fromSharedStore()
            let items = (extensionContext?.inputItems as? [NSExtensionItem]) ?? []
            let shared = await SharedItemLoader.load(from: items)
            guard let draft = ShareClassifier.classify(text: shared.text, subject: shared.subject, url: shared.url) else {
                picker.showMessage(shared.hadFile
                    ? "Files and images can't be added from the share sheet yet. Share a link or some text instead, or upload the file in the web app."
                    : "There is nothing to add. Share a link or some text.")
                return
            }
            picker.client = client
            picker.draft = draft
            picker.showLoading("Loading your notebooks…")
            picker.show(notebooks: try await client.notebooks())
        } catch {
            picker.showMessage(error.localizedDescription)
        }
    }

    private func cancel() {
        extensionContext?.cancelRequest(withError: NSError(domain: NSCocoaErrorDomain, code: NSUserCancelledError))
    }

    private func finish() {
        extensionContext?.completeRequest(returningItems: nil, completionHandler: nil)
    }
}

// MARK: - Reading the shared items

struct SharedItem {
    var text: String?
    var subject: String?
    var url: String?
    var hadFile = false
}

enum SharedItemLoader {
    static func load(from items: [NSExtensionItem]) async -> SharedItem {
        var result = SharedItem()
        var contentText: String?
        for item in items {
            if contentText == nil, let s = item.attributedContentText?.string,
               !s.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                contentText = s
            }
            for provider in item.attachments ?? [] {
                if provider.hasItemConformingToTypeIdentifier(UTType.url.identifier) {
                    guard result.url == nil, let value = await loadString(provider, type: UTType.url.identifier) else { continue }
                    if let url = URL(string: value), url.isFileURL {
                        result.hadFile = true
                    } else {
                        result.url = value
                    }
                } else if provider.hasItemConformingToTypeIdentifier(UTType.plainText.identifier) {
                    guard result.text == nil else { continue }
                    result.text = await loadString(provider, type: UTType.plainText.identifier)
                } else {
                    result.hadFile = true
                }
            }
        }
        // The share sheet's own text: a caption next to a link, or the text itself.
        if let contentText = contentText {
            if result.text == nil && result.url == nil {
                result.text = contentText
            } else {
                result.subject = contentText
            }
        }
        return result
    }

    private static func loadString(_ provider: NSItemProvider, type: String) async -> String? {
        await withCheckedContinuation { continuation in
            provider.loadItem(forTypeIdentifier: type, options: nil) { item, _ in
                let value: String?
                switch item {
                case let url as URL: value = url.absoluteString
                case let string as String: value = string
                case let attributed as NSAttributedString: value = attributed.string
                case let data as Data: value = String(data: data, encoding: .utf8)
                default: value = nil
                }
                continuation.resume(returning: value)
            }
        }
    }
}

// MARK: - Notebook picker

final class NotebookPickerViewController: UITableViewController {
    var client: OpenNotebookClient?
    var draft: CaptureDraft?
    var onCancel: (() -> Void)?
    var onDone: (() -> Void)?

    private var notebooks: [Notebook] = []
    private var sendingId: String?
    private var finished = false

    override func viewDidLoad() {
        super.viewDidLoad()
        title = "Add to Open Notebook"
        navigationItem.leftBarButtonItem = UIBarButtonItem(
            barButtonSystemItem: .cancel, target: self, action: #selector(cancelTapped))
        tableView.register(UITableViewCell.self, forCellReuseIdentifier: "notebook")
    }

    @objc private func cancelTapped() {
        onCancel?()
    }

    // MARK: States

    func showLoading(_ text: String) {
        notebooks = []
        let spinner = UIActivityIndicatorView(style: .medium)
        spinner.startAnimating()
        let label = makeLabel(text)
        let stack = UIStackView(arrangedSubviews: [spinner, label])
        stack.axis = .vertical
        stack.spacing = 12
        tableView.backgroundView = centered(stack)
        tableView.reloadData()
    }

    func showMessage(_ text: String) {
        notebooks = []
        tableView.backgroundView = centered(makeLabel(text))
        tableView.reloadData()
    }

    func show(notebooks list: [Notebook]) {
        // The notebook used last time comes first.
        let last = SharedStore.lastNotebookId
        notebooks = list.sorted { a, b in (a.id == last ? 0 : 1) < (b.id == last ? 0 : 1) }
        tableView.backgroundView = notebooks.isEmpty
            ? centered(makeLabel("You have no notebooks yet. Create one in Open Notebook first."))
            : nil
        tableView.reloadData()
    }

    private func makeLabel(_ text: String) -> UILabel {
        let label = UILabel()
        label.text = text
        label.numberOfLines = 0
        label.textAlignment = .center
        label.textColor = .secondaryLabel
        label.font = .preferredFont(forTextStyle: .body)
        return label
    }

    private func centered(_ content: UIView) -> UIView {
        let container = UIView()
        content.translatesAutoresizingMaskIntoConstraints = false
        container.addSubview(content)
        NSLayoutConstraint.activate([
            content.centerYAnchor.constraint(equalTo: container.centerYAnchor),
            content.leadingAnchor.constraint(equalTo: container.layoutMarginsGuide.leadingAnchor, constant: 16),
            content.trailingAnchor.constraint(equalTo: container.layoutMarginsGuide.trailingAnchor, constant: -16),
        ])
        return container
    }

    // MARK: Table

    override func numberOfSections(in tableView: UITableView) -> Int {
        notebooks.isEmpty ? 0 : 2
    }

    override func tableView(_ tableView: UITableView, numberOfRowsInSection section: Int) -> Int {
        section == 0 ? 1 : notebooks.count
    }

    override func tableView(_ tableView: UITableView, titleForHeaderInSection section: Int) -> String? {
        section == 0 ? "Sharing" : "Choose a notebook"
    }

    override func tableView(_ tableView: UITableView, cellForRowAt indexPath: IndexPath) -> UITableViewCell {
        let cell = tableView.dequeueReusableCell(withIdentifier: "notebook", for: indexPath)
        var content = UIListContentConfiguration.subtitleCell()
        if indexPath.section == 0 {
            switch draft {
            case let .url(url, title):
                content.text = title ?? url
                content.secondaryText = title == nil ? "Link" : "Link · \(url)"
                content.image = UIImage(systemName: "link")
            case let .text(text, title, _):
                content.text = title ?? String(text.prefix(120))
                content.secondaryText = "Text · \(text.count) characters"
                content.image = UIImage(systemName: "text.quote")
            case .none:
                content.text = ""
            }
            content.textProperties.numberOfLines = 2
            content.secondaryTextProperties.numberOfLines = 1
            cell.selectionStyle = .none
            cell.accessoryView = nil
            cell.accessoryType = .none
        } else {
            let notebook = notebooks[indexPath.row]
            content.text = notebook.name
            if let count = notebook.sourceCount {
                content.secondaryText = count == 1 ? "1 source" : "\(count) sources"
            }
            content.image = UIImage(systemName: "book.closed")
            cell.selectionStyle = .default
            if notebook.id == sendingId {
                let spinner = UIActivityIndicatorView(style: .medium)
                spinner.startAnimating()
                cell.accessoryView = spinner
            } else {
                cell.accessoryView = nil
                cell.accessoryType = finished && notebook.id == SharedStore.lastNotebookId ? .checkmark : .none
            }
        }
        cell.contentConfiguration = content
        return cell
    }

    override func tableView(_ tableView: UITableView, didSelectRowAt indexPath: IndexPath) {
        tableView.deselectRow(at: indexPath, animated: true)
        guard indexPath.section == 1, sendingId == nil, !finished,
              let client = client, let draft = draft else { return }
        let notebook = notebooks[indexPath.row]
        sendingId = notebook.id
        tableView.reloadData()

        Task { @MainActor in
            do {
                _ = try await client.capture(notebookId: notebook.id, draft: draft)
                SharedStore.lastNotebookId = notebook.id
                sendingId = nil
                finished = true
                tableView.reloadData()
                title = "Added"
                navigationItem.prompt = "Added to \(notebook.name). Processing continues on your server."
                try? await Task.sleep(nanoseconds: 1_200_000_000)
                onDone?()
            } catch {
                sendingId = nil
                tableView.reloadData()
                let alert = UIAlertController(
                    title: "Couldn't add it", message: error.localizedDescription, preferredStyle: .alert)
                alert.addAction(UIAlertAction(title: "OK", style: .default))
                present(alert, animated: true)
            }
        }
    }
}
