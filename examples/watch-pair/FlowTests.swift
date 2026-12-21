import XCTest

class ProbeFlow: XCTestCase {
    func start() throws -> XCUIApplication {
        continueAfterFailure = false
        let id = try XCTUnwrap(Bundle(for: ProbeFlow.self).object(forInfoDictionaryKey: "PMT_RUN_ID") as? String)
        XCTAssertFalse(id.isEmpty)
        XCTAssertFalse(id.contains("$"))
        let app = XCUIApplication()
        app.launchEnvironment["PROBE_ID_TOKEN"] = id
        app.launch()
        return app
    }

    func queue(_ title: String) throws {
        let app = try start()
        let button = app.buttons[title]
        XCTAssertTrue(button.waitForExistence(timeout: 60))
        button.tap()
        XCTAssertTrue(app.staticTexts["Queued"].waitForExistence(timeout: 10))
    }
}

#if os(watchOS)
final class WatchFlow: ProbeFlow {
    func testReady() throws {
        let app = try start()
        XCTAssertTrue(app.staticTexts["Waiting"].waitForExistence(timeout: 30))
    }

    func testReceiveAndReply() throws { try queue("Reply") }
}
#else
final class PhoneFlow: ProbeFlow {
    func testReady() throws {
        let app = try start()
        XCTAssertTrue(app.buttons["Send"].waitForExistence(timeout: 30))
    }

    func testSend() throws { try queue("Send") }
    func testVerifyReply() throws {
        let app = try start()
        XCTAssertTrue(app.staticTexts["Reply received"].waitForExistence(timeout: 60))
    }
}
#endif
