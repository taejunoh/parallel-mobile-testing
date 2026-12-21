import SwiftUI
import WatchConnectivity

final class Channel: NSObject, ObservableObject, WCSessionDelegate {
    @Published var ready = false
    @Published var received = ""
    @Published var sent = false
    @Published var failed = false

    override init() {
        super.init()
        guard WCSession.isSupported() else { return }
        WCSession.default.delegate = self
        WCSession.default.activate()
    }

    func send(_ token: String) {
        do {
            try WCSession.default.updateApplicationContext(["probe": token])
            sent = true
        } catch {
            failed = true
        }
    }

    func session(_ session: WCSession, activationDidCompleteWith state: WCSessionActivationState,
                 error: Error?) {
        DispatchQueue.main.async {
            self.ready = state == .activated && error == nil
            self.received = session.receivedApplicationContext["probe"] as? String ?? ""
        }
    }

    func session(_ session: WCSession, didReceiveApplicationContext context: [String: Any]) {
        DispatchQueue.main.async { self.received = context["probe"] as? String ?? "" }
    }

    #if os(iOS)
    func sessionDidBecomeInactive(_ session: WCSession) {}
    func sessionDidDeactivate(_ session: WCSession) { session.activate() }
    #endif
}

@main
struct Probe: App {
    @StateObject private var channel = Channel()
    private let token = ProcessInfo.processInfo.environment["PROBE_ID_TOKEN"] ?? ""

    var body: some Scene {
        WindowGroup {
            VStack {
                if token.isEmpty {
                    Text("Run the UI tests")
                } else if channel.failed {
                    Text("Send failed")
                } else if channel.sent {
                    Text("Queued")
                } else if !channel.ready {
                    Text("Connecting")
                } else {
                    #if os(watchOS)
                    if channel.received == "request:" + token {
                        Button("Reply") { channel.send("reply:" + token) }
                    } else {
                        Text("Waiting")
                    }
                    #else
                    if channel.received == "reply:" + token {
                        Text("Reply received")
                    } else {
                        Button("Send") { channel.send("request:" + token) }
                    }
                    #endif
                }
            }
        }
    }
}
