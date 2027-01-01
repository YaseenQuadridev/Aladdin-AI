import QtQuick
import "."

Item {
    id: row
    property string text
    property string side: ""
    property bool working: false
    property bool last: false
    height: Math.max(40, words.height + 20)
    Rectangle { width: parent.width; height: 1; color: Theme.line }
    Rectangle { visible: row.last; y: parent.height - 1; width: parent.width; height: 1; color: Theme.line }
    Icon { visible: !row.working; y: 11; name: "done"; color: Theme.teal }
    Mark { visible: row.working; y: 10; working: row.working }
    Label { id: words; x: 32; y: 10; width: row.width - 48 - right.width; text: row.text }
    Label { id: right; anchors { right: parent.right; verticalCenter: parent.verticalCenter }
            text: row.side; font.pixelSize: 12; color: Theme.faint }
}
