import QtQuick
import QtQuick.Shapes
import "."

// The frame of the logo. It draws itself while Aladdin works.
Item {
    id: mark
    property bool working: false
    property bool finished: false
    property bool unlit: false
    property bool empty: false
    property real part: 1
    implicitWidth: 20
    implicitHeight: 20
    // Eight small steps a second: the model needs the processor more than this does.
    Timer {
        interval: 125
        repeat: true
        running: mark.working && aladdin.moves && mark.visible
        onTriggered: mark.part = mark.part >= 1 ? 0.08 : mark.part + 0.08
        onRunningChanged: if (!running) mark.part = 1
    }
    Shape {
        width: 100; height: 100
        scale: mark.width / 100
        transformOrigin: Item.TopLeft
        preferredRendererType: Shape.CurveRenderer
        ShapePath {
            strokeColor: Theme.unlit; strokeWidth: mark.width > 30 ? 4.5 : 7; fillColor: "transparent"
            PathSvg { path: Theme.arch }
        }
        ShapePath {
            strokeColor: mark.finished ? Theme.teal : mark.unlit ? "transparent" : Theme.gold
            strokeWidth: mark.width > 30 ? 4.5 : 7; fillColor: "transparent"
            trim.end: Math.min(1, mark.part)
            PathSvg { path: Theme.arch }
        }
        ShapePath {
            strokeColor: "transparent"
            fillColor: mark.finished || mark.unlit || mark.empty ? "transparent" : Theme.gold
            PathSvg { path: Theme.star }
        }
        ShapePath {
            strokeColor: mark.finished ? Theme.teal : "transparent"; strokeWidth: 6; fillColor: "transparent"
            PathSvg { path: "M32 58 45 71 69 43" }
        }
    }
}
