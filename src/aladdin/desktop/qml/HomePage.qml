import QtQuick
import QtQuick.Controls.Basic
import "."

Item {
    id: page
    signal openTalk()
    signal openPage(string name)
    property alias box: composer
    readonly property bool wide: width > 860

    Column {
        id: left
        width: page.wide ? page.width - 336 : page.width
        y: 40
        Row {
            spacing: 14
            Image { source: "../images/mascot.png"; height: 52; width: 51; fillMode: Image.PreserveAspectFit
                    smooth: true; mipmap: true; Accessible.ignored: true }
            Label { text: "What can I do for you?"; font.family: Theme.heading; font.pixelSize: 34
                    font.weight: Font.DemiBold; anchors.verticalCenter: parent.verticalCenter
                    wrapMode: Text.NoWrap }
        }
        Item { width: 1; height: 2 }
        Label {
            width: parent.width
            color: Theme.soft
            text: aladdin.online ? "The chat model is an online service. What you type goes there once you allow it."
                                 : "What you type stays on this laptop, unless you approve a web search or a task in Chrome."
        }
        Item { width: 1; height: 24 }
        Composer {
            id: composer
            z: 5
            width: parent.width
            fieldHeight: 84
            listBelow: true
            listRoom: page.height - left.y - composer.y - composer.height
            onSent: typed => { if (now === "chat" && (typed === "" || !typed.trim().startsWith("/"))) page.openTalk() }
        }
        Item { width: 1; height: 40 }
        Label { text: "Pick up again"; font.weight: Font.DemiBold; visible: aladdin.asked > 0 || aladdin.task.state !== "" }
        Item { width: 1; height: 10; visible: aladdin.asked > 0 || aladdin.task.state !== "" }
        ListRow {
            visible: aladdin.asked > 0
            width: parent.width
            icon_: "talk"
            text: aladdin.firstQuestion
            side: aladdin.asked === 1 ? "1 message" : aladdin.asked + " messages"
            last: aladdin.task.state === ""
            onClicked: page.openTalk()
        }
        ListRow {
            visible: aladdin.task.state !== ""
            width: parent.width
            icon_: "task"
            text: aladdin.task.title
            side: ({working: "Working", paused: "Stopped", done: "Finished", ended: "Ended"})[aladdin.task.state] ?? ""
            last: true
            onClicked: page.openPage("task")
        }
        Item { width: 1; height: 10 }
        Label { text: "Conversations and tasks are forgotten when Aladdin closes."; font.pixelSize: 12; color: Theme.faint }
    }
    Column {
        visible: page.wide
        x: page.width - 292
        y: 129
        width: 292
        Repeater {
            model: [["Web search", aladdin.search.state === "on", "system"], ["Voice", aladdin.speech.state !== "off" && aladdin.speech.state !== "starting", "system"],
                    ["Computer control", aladdin.computer.on, "computer"]]
            AbstractButton {
                id: part
                required property var modelData
                onClicked: page.openPage(modelData[2])
                Accessible.name: modelData[0] + ", " + (modelData[1] ? "on" : "off")
                required property int index
                width: 292; height: 38
                Rectangle { width: parent.width; height: 1; color: Theme.line }
                Rectangle { visible: index === 2; y: 38; width: parent.width; height: 1; color: Theme.line }
                Rectangle { y: 16; width: 7; height: 7; radius: 4; color: part.modelData[1] ? Theme.teal : "transparent"
                            border.color: part.modelData[1] ? Theme.teal : Theme.faint }
                Rectangle { visible: part.visualFocus; anchors.fill: parent; color: "transparent"; border.width: 2; border.color: Theme.text }
                Label { x: 21; anchors.verticalCenter: parent.verticalCenter; text: part.modelData[0] }
                Label { anchors { right: parent.right; verticalCenter: parent.verticalCenter }
                        text: part.modelData[1] ? "On" : "Off"; font.pixelSize: 12; color: Theme.faint }
            }
        }
    }
}
