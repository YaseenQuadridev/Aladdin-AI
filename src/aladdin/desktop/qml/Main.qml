import QtQuick
import QtQuick.Controls.Basic
import "."

Window {
    id: window
    property string page: "home"
    function go(name) {
        page = name
        if (name === "home") home.box.focusBox()
        else if (name === "talk") talk.box.focusBox()
        else if (name === "task") task.box.focusBox()
        else if (name === "computer") computer.box.focusBox()
    }

    title: "Aladdin"
    width: 1240
    height: 764
    minimumWidth: 860
    minimumHeight: 600
    color: Theme.window
    visible: false
    onVisibilityChanged: aladdin.setShown(visibility !== Window.Minimized && visibility !== Window.Hidden)
    Component.onCompleted: home.box.focusBox()

    Connections {
        target: aladdin
        function onDraftBack(page, text) {
            const box = ({talk: talk, task: task, computer: computer})[page].box
            if (box.text === "") box.text = text
            window.go(page)
        }
        function onPageAsked(page) { window.go(page) }
        function onAttentionAsked() { if (!window.active) window.alert(0) }
        function onHelpAsked() { window.go("talk"); talk.box.showCommands() }
        function onCloseAsked() { window.close() }
    }

    Connections {
        target: aladdin.question
        function onAsked() { if (!window.active) window.alert(0) }
    }

    Rectangle {
        id: side
        width: 204
        height: parent.height
        color: Theme.side
        Rectangle { anchors.right: parent.right; width: 1; height: parent.height; color: Theme.line }
        Column {
            x: 12; y: 18; width: 180; spacing: 2
            Repeater {
                model: [["home", "Home", "home"], ["talk", "Conversation", "talk"], ["task", "Tasks", "task"],
                        ["computer", "Computer", "computer"], ["memory", "Memory", "memory"],
                        ["models", "Models", "models"], ["system", "System", "system"]]
                NavItem {
                    required property var modelData
                    text: modelData[1]
                    icon_: modelData[2]
                    current: window.page === modelData[0]
                    locked: modelData[0] === "memory"
                    busy: modelData[0] === aladdin.busyPage || (modelData[0] === "models" && aladdin.library.busy)
                    onClicked: window.go(modelData[0])
                }
            }
        }
        Column {
            x: 12; width: 180; anchors { bottom: parent.bottom; bottomMargin: 16 }
            Rectangle { width: parent.width; height: 1; color: Theme.line }
            Item { width: 1; height: 12 }
            Row {
                x: 12; spacing: 8
                Rectangle {
                    width: 7; height: 7; radius: 4; anchors.verticalCenter: parent.verticalCenter
                    color: aladdin.state === "ready" ? Theme.teal : aladdin.state === "starting" ? "transparent" : Theme.red
                    border.color: aladdin.state === "starting" ? Theme.faint : color
                }
                Label { font.pixelSize: 12; color: Theme.soft
                        text: ({ready: "Model ready", starting: "Starting", offline: "Model not answering", failed: "Could not start"})[aladdin.state] }
            }
            Label { x: 12; width: 160; font.pixelSize: 12; color: Theme.faint; elide: Text.ElideRight; wrapMode: Text.NoWrap
                    text: aladdin.state === "offline" ? "Checking every few seconds"
                          : aladdin.model === "" ? "" : aladdin.model + (aladdin.online ? ", online" : " on this laptop") }
        }
    }

    Item {
        id: room
        anchors { left: side.right; right: parent.right; top: parent.top; bottom: ask.open ? ask.top : parent.bottom
                  leftMargin: 56; rightMargin: 56; topMargin: 34; bottomMargin: 24 }
        HomePage { id: home; anchors.fill: parent; visible: window.page === "home"; onOpenTalk: window.go("talk"); onOpenPage: name => window.go(name) }
        TalkPage { id: talk; anchors.fill: parent; visible: window.page === "talk" }
        TaskPage { id: task; anchors.fill: parent; visible: window.page === "task" }
        ComputerPage { id: computer; anchors.fill: parent; visible: window.page === "computer" }
        MemoryPage { anchors.fill: parent; visible: window.page === "memory" }
        ModelsPage { anchors.fill: parent; visible: window.page === "models" }
        SystemPage { anchors.fill: parent; visible: window.page === "system" }
    }
    Ask {
        id: ask
        z: 20
        anchors { left: room.left; bottom: parent.bottom; bottomMargin: 24 }
        width: Math.min(room.width, 884)
        height: implicitHeight
        onOpenChanged: if (!open && ({talk: 1, home: 1, computer: 1})[window.page]) window.go(window.page)
    }
}
