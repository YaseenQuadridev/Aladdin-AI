import QtQuick
import QtQuick.Shapes
import "."

Item {
    Column {
        y: 26; width: Math.min(parent.width, 720)
        Item {
            width: 72; height: 72
            Mark { width: 72; height: 72; empty: true }
            Icon { x: 21; y: 20; width: 30; height: 30; name: "lock"; color: Theme.gold }
        }
        Item { width: 1; height: 18 }
        Label { text: "Memory is locked"; font.family: Theme.heading; font.pixelSize: 26; font.weight: Font.DemiBold }
        Item { width: 1; height: 8 }
        Label { width: parent.width; font.family: Theme.book; font.pixelSize: 17; color: Theme.soft; lineHeight: 1.25
                text: "Aladdin cannot yet check that it is really you. Until it can, it keeps nothing about you and opens none of your private files." }
        Item { width: 1; height: 30 }
        Repeater {
            model: [["Things to remember", "Aladdin does not save or read any memory."],
                    ["Your documents", "Searching them is locked. Nothing is read."],
                    ["Tools", "Reading and writing files for you is turned off."]]
            Item {
                required property var modelData
                required property int index
                width: parent.width; height: 44
                Rectangle { width: parent.width; height: 1; color: Theme.line }
                Rectangle { visible: index === 2; y: 43; width: parent.width; height: 1; color: Theme.line }
                Label { anchors.verticalCenter: parent.verticalCenter; text: modelData[0] }
                Label { x: 184; anchors.verticalCenter: parent.verticalCenter; text: modelData[1]; color: Theme.soft }
                Label { anchors { right: parent.right; verticalCenter: parent.verticalCenter } text: "Locked"; font.pixelSize: 12; color: Theme.faint }
            }
        }
        Item { width: 1; height: 14 }
        Label { text: "This changes only after you decide how Aladdin should recognise you."; font.pixelSize: 12; color: Theme.faint }
    }
}
