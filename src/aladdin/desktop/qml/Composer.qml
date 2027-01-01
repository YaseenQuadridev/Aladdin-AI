import QtQuick
import QtQuick.Controls.Basic
import "."

// The one message box. Typing / opens the list of commands. Choosing one only fills the box.
Item {
    id: box
    property alias text: field.text
    property string hint: "Type a message"
    property int fieldHeight: 52
    property bool listBelow: false
    property real listRoom: 500  // the space the list may take above or below the box
    property var found: []
    property bool closed: false
    property string mode: "chat"
    property string only: ""  // a page for one thing has no choice of modes
    property bool blocked: false
    readonly property string now: only !== "" ? only : mode
    readonly property bool listening: only === "" && (aladdin.speech.state === "listening" || aladdin.speech.state === "writing")
    readonly property bool listOpen: found.length > 0 && !closed
    readonly property bool canSend: field.text.trim() !== "" && aladdin.phase === "" && aladdin.question.number === 0
                                    && (!blocked || field.text.trim().startsWith("/"))
                                    && (aladdin.state === "ready"
                                        || field.text.trim().startsWith("/") && aladdin.state === "offline")
    signal sent(string typed)

    implicitHeight: frame.height
    function focusBox() { field.forceActiveFocus(); field.cursorPosition = field.length }
    function showCommands() { field.text = "/"; focusBox() }
    function submit() {
        if (!canSend) return
        const typed = field.text
        const first = ({chat: "", web: "/web ", task: "/task ", computer: "/do "})[now]
        field.text = ""
        if (aladdin.send(typed.trim().startsWith("/") ? typed : first + typed)) sent(typed)
        else { field.text = typed; focusBox() }
    }
    function take(name, more) {
        field.text = name + (more !== "" ? " " : "")
        closed = true
        focusBox()
    }

    Rectangle {
        visible: box.listening
        width: parent.width
        height: frame.height
        radius: 7
        color: Theme.field
        border.color: Theme.red
        onVisibleChanged: if (visible) ok.forceActiveFocus(); else if (box.visible) box.focusBox()
        Rectangle { x: 20; anchors.verticalCenter: parent.verticalCenter; width: 11; height: 11; radius: 6; color: Theme.red }
        Column {
            x: 47; anchors.verticalCenter: parent.verticalCenter; spacing: 2
            Label { font.pixelSize: 16; font.weight: Font.DemiBold
                    text: aladdin.speech.state === "writing" ? "Writing it down"
                          : "Listening, " + Math.floor(aladdin.speech.seconds / 60) + ":" + String(aladdin.speech.seconds % 60).padStart(2, "0") }
            Label { text: "Up to 10 minutes. The sound stays on this laptop and is not saved."; font.pixelSize: 12; color: Theme.faint }
        }
        Row {
            anchors { right: parent.right; rightMargin: 18; verticalCenter: parent.verticalCenter }
            spacing: 12
            enabled: aladdin.speech.state === "listening"
            ActionButton { text: "Throw away"; onClicked: aladdin.speech.throwAway() }
            ActionButton { id: ok; text: "Done"; look: "main"; onClicked: aladdin.speech.done()
                           Keys.onReturnPressed: aladdin.speech.done() }
        }
    }

    Rectangle {
        id: frame
        visible: !box.listening
        width: parent.width
        height: Math.max(box.fieldHeight, Math.min(scroll.contentHeight, 180)) + 44
        radius: 7
        color: Theme.field
        border.color: field.activeFocus ? Theme.unlit : Theme.line

        ScrollView {
            id: scroll
            x: 6; y: 3
            width: parent.width - 12
            height: parent.height - 46
            ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
            TextArea {
                id: field
                textFormat: TextEdit.PlainText
                wrapMode: TextEdit.Wrap
                leftPadding: 12; rightPadding: 12; topPadding: 12; bottomPadding: 6
                color: Theme.text
                selectionColor: Theme.gold
                selectedTextColor: Theme.goldInk
                placeholderText: box.hint
                placeholderTextColor: Theme.faint
                font.family: Theme.ui
                font.pixelSize: 15
                background: null
                Accessible.name: "Message"
                onTextChanged: {
                    const was = box.found.map(one => one.name).join()
                    box.found = aladdin.commandsFor(text)
                    if (box.found.map(one => one.name).join() !== was) list.currentIndex = 0
                    if (text === "/" || text === "") box.closed = false
                }
                Keys.onPressed: event => {
                    const enter = event.key === Qt.Key_Return || event.key === Qt.Key_Enter
                    if (box.listOpen) {
                        event.accepted = true
                        const one = box.found[list.currentIndex]
                        if (event.key === Qt.Key_Down) list.incrementCurrentIndex()
                        else if (event.key === Qt.Key_Up) list.decrementCurrentIndex()
                        else if (event.key === Qt.Key_Escape) box.closed = true
                        else if (enter || event.key === Qt.Key_Tab) box.take(one.name, one.more)
                        else event.accepted = false
                    } else if (enter && !(event.modifiers & Qt.ShiftModifier)) {
                        event.accepted = true
                        if (!event.isAutoRepeat) box.submit()
                    } else if (event.key === Qt.Key_Tab) {
                        event.accepted = true
                        nextItemInFocusChain(true).forceActiveFocus(Qt.TabFocusReason)
                    }
                }
            }
        }
        Row {
            visible: box.only === ""
            x: 8
            anchors { bottom: parent.bottom; bottomMargin: 8 }
            spacing: 2
            Repeater {
                model: [["chat", "Chat"], ["web", "Web search"], ["task", "Task"], ["computer", "Computer"]]
                AbstractButton {
                    id: tab
                    required property var modelData
                    readonly property bool chosen: box.mode === modelData[0]
                    width: mode.width + 20; height: 32
                    Accessible.role: Accessible.RadioButton
                    Accessible.name: modelData[1]
                    Accessible.checked: chosen
                    onClicked: { box.mode = modelData[0]; box.focusBox() }
                    Label { id: mode; x: 10; y: 6; text: tab.modelData[1]; font.pixelSize: 13
                            color: tab.chosen || tab.hovered ? Theme.text : Theme.soft }
                    Rectangle { visible: tab.chosen; width: parent.width; height: 2; y: 30; color: Theme.gold }
                    Rectangle { visible: tab.visualFocus; anchors.fill: parent; radius: 5; color: "transparent"
                                border.width: 2; border.color: Theme.text }
                }
            }
        }
        AbstractButton {
            id: mic
            visible: box.only === ""
            width: 32; height: 32
            anchors { right: go.left; rightMargin: 8; verticalCenter: go.verticalCenter }
            enabled: aladdin.phase === "" && aladdin.state === "ready" && aladdin.question.number === 0
                     && (aladdin.speech.state === "off" || aladdin.speech.state === "on")
            opacity: enabled ? 1 : 0.45
            Accessible.name: tip.text
            onClicked: { if (aladdin.speech.state === "on") box.sent(""); aladdin.speech.listen() }
            background: Rectangle { radius: 5; color: mic.hovered ? Theme.raised : "transparent"
                                    border.width: mic.visualFocus ? 2 : 0; border.color: Theme.text }
            contentItem: Item { Icon { anchors.centerIn: parent; width: 19; height: 19; name: "mic"
                                       color: aladdin.speech.state === "on" ? Theme.gold : Theme.soft } }
            Rectangle {
                visible: mic.hovered || aladdin.speech.state === "starting"
                width: tip.width + 20; height: 28; radius: 5; color: Theme.side; border.color: Theme.line
                x: 32 - width; y: -34
                Label { id: tip; x: 10; anchors.verticalCenter: parent.verticalCenter; font.pixelSize: 12; wrapMode: Text.NoWrap
                        text: aladdin.speech.state === "off" ? "Turn voice on" : aladdin.speech.state === "starting" ? "Turning voice on" : "Press to talk" }
            }
        }
        ActionButton {
            id: go
            anchors { right: parent.right; rightMargin: 10; bottom: parent.bottom; bottomMargin: 10 }
            readonly property bool running: aladdin.phase !== ""
            look: running ? "stop" : "main"
            icon_: running ? "stop" : ""
            text: running ? (aladdin.phase === "stopping" ? "Stopping" : aladdin.phase === "speaking" ? "Stop reading" : "Stop")
                  : ({chat: "Send", web: "Search", task: "Start", computer: "Start"})[box.now]
            enabled: running ? aladdin.phase !== "stopping" : box.canSend
            onClicked: running ? aladdin.stop() : box.submit()
        }
    }

    Rectangle {
        visible: box.listOpen
        z: 10
        width: parent.width
        height: list.height + 46
        y: box.listBelow ? frame.height + 8 : -height - 8
        radius: 7
        color: Theme.side
        border.color: Theme.line
        ListView {
            id: list
            x: 6; y: 6
            width: parent.width - 12
            height: Math.min(contentHeight, Math.max(102, box.listRoom - 54))
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            model: box.found
            highlightMoveDuration: 0
            delegate: AbstractButton {
                id: row
                required property var modelData
                required property int index
                readonly property bool current: ListView.isCurrentItem
                width: list.width
                height: 34
                focusPolicy: Qt.NoFocus
                Accessible.name: modelData.name + ", " + modelData.about
                onClicked: box.take(modelData.name, modelData.more)
                onHoveredChanged: if (hovered) list.currentIndex = index
                background: Rectangle { radius: 5; color: row.current ? Theme.raised : "transparent"
                    Rectangle { visible: row.current; width: 2; height: 16; y: 9; color: Theme.gold } }
                contentItem: Item {
                    Label { x: 12; anchors.verticalCenter: parent.verticalCenter; text: row.modelData.name
                            font.family: Theme.mono; font.pixelSize: 13
                            color: row.modelData.works ? Theme.gold : Theme.faint }
                    Label { x: 122; anchors.verticalCenter: parent.verticalCenter; text: row.modelData.about
                            width: parent.width - 122 - side.width - 24; wrapMode: Text.NoWrap; elide: Text.ElideRight
                            color: !row.modelData.works ? Theme.faint : row.current ? Theme.text : Theme.soft }
                    Label { id: side; anchors { right: parent.right; rightMargin: 12; verticalCenter: parent.verticalCenter }
                            text: row.modelData.works ? row.modelData.more
                                  : "Locked"
                            font.pixelSize: 12; color: Theme.faint }
                }
            }
        }
        Rectangle { x: 6; width: parent.width - 12; height: 1; y: list.height + 10; color: Theme.line }
        Label {
            x: 18; y: list.height + 18
            text: "Up and Down to move, Enter to put it in the box, Esc to close. Nothing starts until you send it."
            font.pixelSize: 12; color: Theme.faint
        }
    }
}
