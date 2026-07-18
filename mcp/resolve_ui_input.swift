import AppKit
import CoreGraphics
import Foundation

private enum ExitCode: Int32 {
    case invalidArguments = 2
    case resolveNotFrontmost = 3
    case accessibilityUnavailable = 4
    case eventCreationFailed = 5
    case pointOutsideDisplays = 6
}

private func fail(_ message: String, _ code: ExitCode) -> Never {
    FileHandle.standardError.write(Data((message + "\n").utf8))
    exit(code.rawValue)
}

private func parseCoordinate(_ value: String) -> CGFloat {
    guard let parsed = Double(value), parsed.isFinite, abs(parsed) <= 100_000 else {
        fail("Coordinates must be finite numbers in the supported desktop range.", .invalidArguments)
    }
    return CGFloat(parsed)
}

private func activeDisplayBounds() -> [CGRect] {
    var count: UInt32 = 0
    guard CGGetActiveDisplayList(0, nil, &count) == .success, count > 0 else {
        return []
    }
    var displays = [CGDirectDisplayID](repeating: 0, count: Int(count))
    guard CGGetActiveDisplayList(count, &displays, &count) == .success else {
        return []
    }
    return displays.prefix(Int(count)).map(CGDisplayBounds)
}

private func pointIsOnDisplay(_ point: CGPoint, bounds: [CGRect]) -> Bool {
    bounds.contains { rect in
        point.x >= rect.minX && point.x < rect.maxX &&
        point.y >= rect.minY && point.y < rect.maxY
    }
}

private func requireResolveFrontmost() {
    let frontmost = NSWorkspace.shared.frontmostApplication
    let processName = frontmost?.localizedName
    let executableName = frontmost?.executableURL?.lastPathComponent
    guard processName == "Resolve" || executableName == "Resolve" else {
        fail("DaVinci Resolve is no longer the frontmost application.", .resolveNotFrontmost)
    }
}

private func requirePostEventAccess() {
    guard CGPreflightPostEventAccess() else {
        fail(
            "Accessibility permission is required to post guarded pointer events.",
            .accessibilityUnavailable
        )
    }
}

private func makeMouseEvent(
    source: CGEventSource,
    type: CGEventType,
    point: CGPoint,
    clickState: Int64 = 1
) -> CGEvent {
    guard let event = CGEvent(
        mouseEventSource: source,
        mouseType: type,
        mouseCursorPosition: point,
        mouseButton: .left
    ) else {
        fail("CoreGraphics could not create a pointer event.", .eventCreationFailed)
    }
    event.setIntegerValueField(.mouseEventClickState, value: clickState)
    return event
}

private func post(_ event: CGEvent) {
    event.post(tap: .cghidEventTap)
}

private func movePointer(_ point: CGPoint, source: CGEventSource) {
    post(makeMouseEvent(source: source, type: .mouseMoved, point: point))
    Thread.sleep(forTimeInterval: 0.025)
}

private func click(_ point: CGPoint, count: Int, source: CGEventSource) {
    movePointer(point, source: source)
    for index in 1...count {
        let clickState: Int64 = Int64(index)
        post(makeMouseEvent(source: source, type: .leftMouseDown, point: point, clickState: clickState))
        Thread.sleep(forTimeInterval: 0.035)
        post(makeMouseEvent(source: source, type: .leftMouseUp, point: point, clickState: clickState))
        if index < count {
            Thread.sleep(forTimeInterval: 0.095)
        }
    }
}

private func drag(_ start: CGPoint, _ end: CGPoint, source: CGEventSource) {
    let steps = 24
    let stepDelay = 0.32 / Double(steps)
    movePointer(start, source: source)
    post(makeMouseEvent(source: source, type: .leftMouseDown, point: start))
    Thread.sleep(forTimeInterval: 0.045)
    for step in 1...steps {
        let progress = CGFloat(step) / CGFloat(steps)
        let point = CGPoint(
            x: start.x + ((end.x - start.x) * progress),
            y: start.y + ((end.y - start.y) * progress)
        )
        post(makeMouseEvent(source: source, type: .leftMouseDragged, point: point))
        Thread.sleep(forTimeInterval: stepDelay)
    }
    post(makeMouseEvent(source: source, type: .leftMouseUp, point: end))
}

let arguments = Array(CommandLine.arguments.dropFirst())
guard let operation = arguments.first, operation == "click" || operation == "drag" else {
    fail("Operation must be exactly 'click' or 'drag'.", .invalidArguments)
}

let displayBounds = activeDisplayBounds()
guard !displayBounds.isEmpty else {
    fail("No active display bounds were available.", .pointOutsideDisplays)
}

requireResolveFrontmost()
requirePostEventAccess()

guard let source = CGEventSource(stateID: .hidSystemState) else {
    fail("CoreGraphics could not create an event source.", .eventCreationFailed)
}

if operation == "click" {
    guard arguments.count == 4,
          let count = Int(arguments[3]),
          count == 1 || count == 2 else {
        fail("Click requires x, y, and a click count of 1 or 2.", .invalidArguments)
    }
    let point = CGPoint(x: parseCoordinate(arguments[1]), y: parseCoordinate(arguments[2]))
    guard pointIsOnDisplay(point, bounds: displayBounds) else {
        fail("The click point is outside all active displays.", .pointOutsideDisplays)
    }
    click(point, count: count, source: source)
} else {
    guard arguments.count == 5 else {
        fail("Drag requires start x, start y, end x, and end y.", .invalidArguments)
    }
    let start = CGPoint(x: parseCoordinate(arguments[1]), y: parseCoordinate(arguments[2]))
    let end = CGPoint(x: parseCoordinate(arguments[3]), y: parseCoordinate(arguments[4]))
    guard pointIsOnDisplay(start, bounds: displayBounds),
          pointIsOnDisplay(end, bounds: displayBounds) else {
        fail("Both drag endpoints must be inside an active display.", .pointOutsideDisplays)
    }
    drag(start, end, source: source)
}

print("ok")
