import QtQuick
import QtQuick.Shapes
import "."

Item {
    id: icon
    property string name
    property color color: Theme.soft
    implicitWidth: 18
    implicitHeight: 18
    Shape {
        width: 20; height: 20
        scale: icon.width / 20
        transformOrigin: Item.TopLeft
        preferredRendererType: Shape.CurveRenderer
        ShapePath {
            strokeColor: icon.color
            strokeWidth: 1.5
            fillColor: "transparent"
            capStyle: ShapePath.RoundCap
            joinStyle: ShapePath.RoundJoin
            PathSvg { path: Theme.icons[icon.name] ?? "" }
        }
    }
}
