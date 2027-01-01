import QtQuick
import QtQuick.Controls.Basic
import "."

AbstractButton {
    id: row
    property string icon_
    property string side
    property bool last: false
    height: 46
    Accessible.name: text + ", " + side
    background: Rectangle {
        color: row.hovered ? Theme.field : "transparent"
        border.width: row.visualFocus ? 2 : 0
        border.color: Theme.text
        Rectangle { width: parent.width; height: 1; color: Theme.line }
        Rectangle { visible: row.last; y: parent.height - 1; width: parent.width; height: 1; color: Theme.line }
    }
    contentItem: Item {
        Icon { anchors.verticalCenter: parent.verticalCenter; name: row.icon_ }
        Label { x: 32; width: parent.width - 48 - right.width; anchors.verticalCenter: parent.verticalCenter
                text: row.text.replace(/\s+/g, " "); wrapMode: Text.NoWrap; elide: Text.ElideRight }
        Label { id: right; anchors { right: parent.right; verticalCenter: parent.verticalCenter }
                text: row.side; font.pixelSize: 12; color: Theme.faint }
    }
}
