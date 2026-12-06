// Copyright (C) 2026 Ejudge fork contributors.
// Modified by Artem Mirijanyan.
// Distributed under the GNU GPL, version 2 or any later version.

import AppKit
import WebKit

let application = NSApplication.shared
application.setActivationPolicy(.prohibited)
let view = WKWebView(frame: NSRect(x: 0, y: 0, width: 1500, height: 750))
let window = NSWindow(contentRect: view.frame, styleMask: [.borderless], backing: .buffered, defer: false)
window.contentView = view

class LoginDelegate: NSObject, WKNavigationDelegate {
    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        DispatchQueue.main.asyncAfter(deadline: .now() + 1) {
            webView.evaluateJavaScript("getComputedStyle(document.getElementById('container')).backgroundColor") { result, error in
                guard error == nil, result as? String == "rgb(253, 253, 253)" else {
                    print("FAIL: WebKit login background", String(describing: error))
                    exit(1)
                }
                webView.takeSnapshot(with: nil) { image, error in
                    guard let data = image?.tiffRepresentation,
                          let png = NSBitmapImageRep(data: data)?.representation(using: .png, properties: [:]) else {
                        print("FAIL: WebKit snapshot", String(describing: error))
                        exit(1)
                    }
                    do {
                        try png.write(to: URL(fileURLWithPath: "/private/tmp/ejudge-statement-review/login-webkit.png"))
                        print("PASS: native WebKit login has an opaque background; snapshot saved")
                        exit(0)
                    } catch {
                        print("FAIL: WebKit snapshot write")
                        exit(1)
                    }
                }
            }
        }
    }
}
let delegate = LoginDelegate()
view.navigationDelegate = delegate
view.load(URLRequest(url: URL(string: "http://localhost:18091/new-client?contest_id=3")!))
DispatchQueue.main.asyncAfter(deadline: .now() + 30) {
    print("FAIL: WebKit deadline expired")
    exit(1)
}
application.run()
