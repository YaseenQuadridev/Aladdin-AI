import QtQuick
import "."

Item {
    id: row
    property string text
    property string side
    property string button: ""
    property bool lit: false
    property bool last: false
    property bool exact: false
    property int key: 0  // width of the name, when the side stands right behind it
    signal pressed()
    height: 44
    Rectangle { width: parent.width; height: 1; color: Theme.line }
    Rectangle { visible: row.last; y: parent.height - 1; width: parent.width; height: 1; color: Theme.line }
    Rectangle { visible: row.key === 0; width: 7; height: 7; radius: 4; anchors.verticalCenter: parent.verticalCenter
                color: row.lit ? Theme.teal : "transparent"; border.color: row.lit ? Theme.teal : Theme.faint }
    Label { x: row.key ? 0 : 21; anchors.verticalCenter: parent.verticalCenter; text: row.text
            color: row.key ? Theme.soft : Theme.text }
    Label {
        x: row.key ? row.key : parent.width - width - (press.visible ? press.width + 12 : 0)
        width: row.key ? row.width - row.key : implicitWidth
        anchors.verticalCenter: parent.verticalCenter
        text: row.side; color: row.key ? Theme.text : Theme.soft
        font.family: row.exact ? Theme.mono : Theme.ui; font.pixelSize: row.exact ? 13 : 14
        wrapMode: Text.NoWrap; elide: Text.ElideRight
    }
    ActionButton { id: press; visible: row.button !== ""; text: row.button; implicitHeight: 28; leftPadding: 12; rightPadding: 12
                   anchors { right: parent.right; verticalCenter: parent.verticalCenter }
                   Accessible.name: row.button + ", " + row.text
                   onClicked: row.pressed() }
}
