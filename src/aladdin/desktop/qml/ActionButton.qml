import QtQuick
import QtQuick.Controls.Basic
import "."

Button {
    id: button
    property string look: "plain"  // plain, main or stop
    property string icon_: ""
    readonly property color ink: look === "main" ? Theme.goldInk
                                 : look === "stop" ? Theme.red : Theme.text
    implicitHeight: 32
    leftPadding: 15
    rightPadding: 15
    opacity: enabled ? 1 : 0.45
    Accessible.name: text
    contentItem: Row {
        spacing: 8
        Icon {
            visible: button.icon_ !== ""
            name: button.icon_
            color: button.ink
            anchors.verticalCenter: parent.verticalCenter
        }
        Label {
            text: button.text
            color: button.ink
            font.pixelSize: 13
            font.weight: button.look === "main" ? Font.DemiBold : Font.Normal
            wrapMode: Text.NoWrap
            anchors.verticalCenter: parent.verticalCenter
        }
    }
    background: Rectangle {
        radius: 5
        color: button.look === "main" ? (button.hovered ? Qt.lighter(Theme.gold, 1.08) : Theme.gold)
               : button.look === "stop" ? (button.hovered ? Theme.raised : "transparent")
               : (button.hovered ? Theme.line : Theme.raised)
        border.color: button.look === "main" ? Theme.gold
                      : button.look === "stop" ? Theme.red : Theme.line
        Rectangle {
            anchors.fill: parent
            anchors.margins: -4
            radius: 9
            color: "transparent"
            border.width: 2
            border.color: Theme.text
            visible: button.visualFocus
        }
    }
}
