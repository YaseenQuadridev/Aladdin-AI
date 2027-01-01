import QtQuick
import QtQuick.Controls.Basic
import "."

AbstractButton {
    id: item
    property string icon_
    property bool current: false
    property bool locked: false
    property bool busy: false
    width: parent ? parent.width : 180
    height: 36
    Accessible.role: Accessible.PageTab
    Accessible.name: text + (locked ? ", locked" : "")
    Accessible.selected: current
    background: Rectangle {
        radius: 5
        color: item.current || item.hovered ? Theme.raised : "transparent"
        opacity: item.current ? 1 : 0.7
        border.width: item.visualFocus ? 2 : 0
        border.color: Theme.text
    }
    contentItem: Item {
        Rectangle { visible: item.current; width: 2; height: 16; y: 10; color: Theme.gold }
        Icon { x: 12; y: 9; name: item.icon_; color: item.current ? Theme.text : Theme.soft }
        Label { x: 42; anchors.verticalCenter: parent.verticalCenter; text: item.text
                color: item.current ? Theme.text : Theme.soft }
        Icon { visible: item.locked; width: 15; height: 15; name: "lock"; color: Theme.faint
               anchors { right: parent.right; rightMargin: 12; verticalCenter: parent.verticalCenter } }
        Rectangle { visible: item.busy; width: 7; height: 7; radius: 4; color: Theme.teal
               anchors { right: parent.right; rightMargin: 14; verticalCenter: parent.verticalCenter } }
    }
}
