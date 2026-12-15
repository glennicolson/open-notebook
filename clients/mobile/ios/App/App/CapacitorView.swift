import SwiftUI
import Capacitor

// Open Notebook: hosts MainViewController (CAPBridgeViewController subclass that
// registers the local SharedConfig plugin) instead of the stock controller.
public struct CapacitorView: UIViewControllerRepresentable {
    public func makeUIViewController(context: Context) -> CAPBridgeViewController {
        MainViewController()
    }

    public func updateUIViewController(_ vc: CAPBridgeViewController, context: Context) {}
}
