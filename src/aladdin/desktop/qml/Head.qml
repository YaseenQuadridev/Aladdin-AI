import QtQuick
import "."

Item {
    id: head
    property string title
    property string about
    property string button: ""
    property string look: "plain"
    property bool keys: false
    signal pressed()
    height: column.height
    Column {
        id: column
        width: parent.width - side.width - 30
        spacing: 4
        Label { text: head.title; width: parent.width; font.family: Theme.heading; font.pixelSize: 26; font.weight: Font.DemiBold
                maximumLineCount: 2; elide: Text.ElideRight }
        Label { text: head.about; color: Theme.soft; width: parent.width }
    }
    Row {
        id: side
        anchors.right: parent.right
        y: 3; spacing: 16
        Label { visible: head.keys; text: "Ctrl+Alt+Q stops it from anywhere"; font.pixelSize: 12; color: Theme.faint
                anchors.verticalCenter: parent.verticalCenter }
        ActionButton { visible: head.button !== ""; text: head.button; look: head.look; icon_: head.look === "stop" ? "stop" : ""
                       enabled: aladdin.phase !== "stopping"; onClicked: head.pressed() }
    }
}
