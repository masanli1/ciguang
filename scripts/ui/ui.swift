// 极简 UI 注入工具：click / drag / scroll / type / move
// 用法:
//   ui click  x y
//   ui drag   x1 y1 x2 y2 [steps] [duration_ms]
//   ui scroll x y dy
//   ui type   "text"
import Cocoa
import Vision

func pt(_ a: [String], _ i: Int) -> CGPoint {
    CGPoint(x: Double(a[i]) ?? 0, y: Double(a[i + 1]) ?? 0)
}

func mouse(_ type: CGEventType, _ p: CGPoint, _ button: CGMouseButton = .left) {
    let e = CGEvent(mouseEventSource: nil, mouseType: type,
                    mouseCursorPosition: p, mouseButton: button)
    e?.post(tap: .cghidEventTap)
    usleep(20000)
}

let args = CommandLine.arguments
guard args.count >= 2 else { print("usage"); exit(1) }

switch args[1] {
case "click":
    let p = pt(args, 2)
    mouse(.mouseMoved, p)
    mouse(.leftMouseDown, p)
    usleep(60000)
    mouse(.leftMouseUp, p)

case "move":
    mouse(.mouseMoved, pt(args, 2))

case "drag":
    // 模拟手指滑动：按下 -> 分步移动 -> 抬起
    let a = pt(args, 2)
    let b = pt(args, 4)
    let steps = args.count > 6 ? (Int(args[6]) ?? 24) : 24
    let durMs = args.count > 7 ? (Int(args[7]) ?? 500) : 500
    mouse(.mouseMoved, a)
    mouse(.leftMouseDown, a)
    let dt = useconds_t(Double(durMs) * 1000.0 / Double(steps))
    for i in 1...steps {
        let t = Double(i) / Double(steps)
        let p = CGPoint(x: a.x + (b.x - a.x) * t, y: a.y + (b.y - a.y) * t)
        mouse(.leftMouseDragged, p)
        usleep(dt)
    }
    usleep(120000)
    mouse(.leftMouseUp, b)

case "scroll":
    let p = pt(args, 2)
    let dy = Int32(args[4]) ?? 0
    mouse(.mouseMoved, p)
    if let e = CGEvent(scrollWheelEvent2Source: nil, units: .pixel,
                       wheelCount: 1, wheel1: dy, wheel2: 0, wheel3: 0) {
        e.location = p
        e.post(tap: .cghidEventTap)
    }

case "hscroll":
    // ui hscroll x y dx   （正=向右，负=向左）
    let p = pt(args, 2)
    let dx = Int32(args[4]) ?? 0
    mouse(.mouseMoved, p)
    if let e = CGEvent(scrollWheelEvent2Source: nil, units: .pixel,
                       wheelCount: 2, wheel1: 0, wheel2: dx, wheel3: 0) {
        e.location = p
        e.post(tap: .cghidEventTap)
    }

case "type":
    let text = args[2]
    for scalar in text.unicodeScalars {
        var ch = UniChar(scalar.value)
        if let down = CGEvent(keyboardEventSource: nil, virtualKey: 0, keyDown: true) {
            down.keyboardSetUnicodeString(stringLength: 1, unicodeString: &ch)
            down.post(tap: .cghidEventTap)
        }
        if let up = CGEvent(keyboardEventSource: nil, virtualKey: 0, keyDown: false) {
            up.keyboardSetUnicodeString(stringLength: 1, unicodeString: &ch)
            up.post(tap: .cghidEventTap)
        }
        usleep(15000)
    }

case "key":
    // 支持 enter / esc / tab / cmd+f 之类
    let map: [String: CGKeyCode] = [
        "enter": 36, "return": 36, "tab": 48, "space": 49, "esc": 53,
        "down": 125, "up": 126, "left": 123, "right": 124,
        "a": 0, "s": 1, "d": 2, "f": 3, "r": 15, "w": 13,
        "j": 38, "k": 40, "h": 4, "l": 37, "c": 8, "n": 45, "p": 35,
    ]
    let name = args.count > 2 ? args[2].lowercased() : "enter"
    guard let code = map[name] else { print("unknown key"); exit(1) }
    var flags: CGEventFlags = []
    if args.count > 3 {
        for mod in args[3].split(separator: "+") {
            switch mod {
            case "cmd": flags.insert(.maskCommand)
            case "alt", "opt": flags.insert(.maskAlternate)
            case "shift": flags.insert(.maskShift)
            default: break
            }
        }
    }
    if let d = CGEvent(keyboardEventSource: nil, virtualKey: code, keyDown: true) {
        d.flags = flags; d.post(tap: .cghidEventTap)
    }
    if let u = CGEvent(keyboardEventSource: nil, virtualKey: code, keyDown: false) {
        u.flags = flags; u.post(tap: .cghidEventTap)
    }

case "ocr":
    // ui ocr <imagePath> <originX> <originY> <scale>
    // 输出每行: x<TAB>y<TAB>w<TAB>h<TAB>text （屏幕坐标，点）
    guard args.count >= 6,
          let img = NSImage(contentsOfFile: args[2]),
          let cg = img.cgImage(forProposedRect: nil, context: nil, hints: nil) else {
        print("bad image"); exit(1)
    }
    let ox = Double(args[3]) ?? 0, oy = Double(args[4]) ?? 0
    let sc = Double(args[5]) ?? 2.0
    let W = Double(cg.width), H = Double(cg.height)
    let req = VNRecognizeTextRequest()
    req.recognitionLevel = .accurate
    req.recognitionLanguages = ["en-US", "zh-Hans"]
    req.usesLanguageCorrection = false
    let handler = VNImageRequestHandler(cgImage: cg, options: [:])
    try? handler.perform([req])
    for ob in (req.results ?? []) {
        guard let top = ob.topCandidates(1).first else { continue }
        let bb = ob.boundingBox
        let x = ox + (bb.minX * W) / sc
        let y = oy + ((1 - bb.maxY) * H) / sc
        let w = (bb.width * W) / sc
        let h = (bb.height * H) / sc
        print("\(x)\t\(y)\t\(w)\t\(h)\t\(top.string)")
    }

default:
    print("unknown command")
    exit(1)
}
