// Copyright (C) 2026 Ejudge fork contributors.
// Modified by Artem Mirijanyan.
// Distributed under the GNU GPL, version 2 or any later version.

import AppKit
import WebKit

let application = NSApplication.shared
application.setActivationPolicy(.prohibited)
let view = WKWebView(frame: NSRect(x: 0, y: 0, width: 1440, height: 1000))
let window = NSWindow(contentRect: view.frame, styleMask: [.borderless], backing: .buffered, defer: false)
window.contentView = view
let header = try String(contentsOfFile: "ejudge/include/ejudge/new_server_proto.h", encoding: .utf8)
let expression = try NSRegularExpression(pattern: "NEW_SRV_ACTION_[A-Z0-9_]+")
let actions = expression.matches(in: header, range: NSRange(header.startIndex..., in: header)).map {
    String(header[Range($0.range, in: header)!])
}
let action = actions.firstIndex(of: "NEW_SRV_ACTION_VIEW_PROBLEM_SUBMIT")! + 1

class NavigationDelegate: NSObject, WKNavigationDelegate {
    var stage = 0
    var widthIndex = 0
    let widths = [320, 390, 768, 1024, 1440, 1920]

    func fail(_ message: String) {
        print("FAIL: " + message)
        exit(1)
    }

    func checkWidth() {
        if widthIndex == widths.count {
            print("PASS: native WebKit, 120 layouts, 1/2/7/30/100 tabs, 320–1920 px, 4 status styles; small status gap, no clipping or overlaps")
            exit(0)
        }
        let width = widths[widthIndex]
        view.setFrameSize(NSSize(width: width, height: 1000))
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.1) {
            view.evaluateJavaScript("""
                (() => {
                    if(innerWidth!=\(width))return 'Unexpected viewport '+innerWidth;
                    const ul=document.querySelector('#probNavTopList ul');
                    if(!ul)return 'Navigation missing';
                    const template=ul.firstElementChild.cloneNode(true);
                    for(const count of [1,2,7,30,100])for(const status of ['on','alarm','off','error']) {
                        ul.replaceChildren();
                        for(let i=0;i<count;++i) {
                            const li=template.cloneNode(true);
                            li.removeAttribute('id');li.className='';
                            if(i==count-1)li.id='nTopNavSelected';
                            li.querySelector('div').className=i==count-1?'nProbCurrent':['nProbEmpty','nProbOk','nProbBad','nProbTrans','nProbDisabled'][i%5];
                            li.querySelector('a').textContent=count>=30?'Task '+(i+1):String(i+1);
                            ul.appendChild(li);
                        }
                        const line=document.getElementById('statusLine');
                        line.className='server_status_'+status+' with-problem-navigation';
                        const nav=document.getElementById('probNavTopList').getBoundingClientRect();
                        const s=line.getBoundingClientRect(),boundary=ul.getBoundingClientRect();
                        const title=document.querySelector('#probNavTaskArea h2').getBoundingClientRect();
                        const cells=[...ul.querySelectorAll('li > div')].map(e=>e.getBoundingClientRect());
                        const label=innerWidth+'/'+count+'/'+status;
                        const gap=Math.min(...cells.map(r=>r.top))-s.bottom;
                        if(gap<1 || gap>6)return 'Status gap '+label;
                        if(title.top<nav.bottom || title.top-nav.bottom>32)return 'Content gap '+label;
                        if(cells.some(r=>r.left<boundary.left-.5 || r.right>Math.min(boundary.right,innerWidth)+.5 || r.top<s.bottom-.5 || r.bottom>nav.bottom+.5))return 'Clipping '+label;
                        if(cells.some((a,i)=>cells.slice(i+1).some(b=>Math.min(a.right,b.right)-Math.max(a.left,b.left)>1 && Math.min(a.bottom,b.bottom)-Math.max(a.top,b.top)>1)))return 'Overlap '+label;
                        if(count==100 && new Set(cells.map(r=>Math.round(r.top))).size<2)return 'No wrap '+label;
                    }
                    return 'OK';
                })()
                """) { result, error in
                guard error == nil, result as? String == "OK" else {
                    self.fail("WebKit layout at \(width): \(String(describing: result)), \(String(describing: error))")
                    return
                }
                self.widthIndex += 1
                self.checkWidth()
            }
        }
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        DispatchQueue.main.asyncAfter(deadline: .now() + 1) {
            if self.stage == 2 {
                self.checkWidth()
                return
            }
            let script: String
            if self.stage == 0 {
                script = "document.querySelector('[name=login]').value='ejudge';document.querySelector('[name=password]').value='ejudge';document.querySelector('[name=password]').form.querySelector('[type=submit]').click();'login'"
            } else {
                script = "var u=new URL(location.href);u.searchParams.set('action','\(action)');u.searchParams.set('prob_id','1');location.href=u.href;'open'"
            }
            self.stage += 1
            webView.evaluateJavaScript(script) { _, error in
                if error != nil { self.fail("Fixture navigation failed") }
            }
        }
    }
}

let delegate = NavigationDelegate()
view.navigationDelegate = delegate
view.load(URLRequest(url: URL(string: "http://localhost:18091/new-client?contest_id=1")!))
DispatchQueue.main.asyncAfter(deadline: .now() + 45) {
    print("FAIL: WebKit deadline expired")
    exit(1)
}
application.run()
