import QtQuick
import QtQuick.Controls.Basic
import "."

Item {
    id: page
    property alias box: composer
    readonly property var c: aladdin.computer
    readonly property bool working: c.state === "working"

    Flickable {
        anchors { left: parent.left; right: parent.right; top: parent.top; bottom: bottom_.top; bottomMargin: 14 }
        contentHeight: column.height
        onContentHeightChanged: if (page.working) contentY = Math.max(0, contentHeight - height)
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        ScrollBar.vertical: ScrollBar {}
        Column {
            id: column
            width: Math.min(parent.width - 14, 884)
            Head {
                width: parent.width
                title: page.c.state === "" ? "Computer" : page.c.title
                about: page.c.state === "" ? "Aladdin can use Chrome and your Windows apps for a task you type."
                     : aladdin.question.number > 0 && page.working ? "Aladdin is waiting for your answer."
                     : page.working ? "Working. Stay near the laptop."
                     : page.c.state === "done" ? "Finished." : "Not finished."
                keys: page.working
                button: page.working ? (aladdin.phase === "stopping" ? "Stopping" : "Stop") : ""
                look: "stop"
                onPressed: aladdin.stop()
            }
            Item { width: 1; height: 22; visible: answer.visible }
            Rectangle {
                id: answer
                visible: page.c.answer !== ""
                readonly property var words: aladdin.formatted(page.c.answer)
                width: parent.width; height: said.height + 30
                radius: 7; color: Theme.raised
                Said { id: said; x: 18; y: 14; width: parent.width - 36; textFormat: TextEdit.PlainText
                       bold: answer.words.bold; text: answer.words.text }
            }
            Item { width: 1; height: 10; visible: note.visible }
            Label { id: note; visible: text !== ""; width: parent.width; text: page.c.note; color: Theme.soft }
            Item { width: 1; height: 26 }
            Label { text: "What happened"; font.weight: Font.DemiBold; visible: page.c.steps.length > 0 }
            Item { width: 1; height: 10 }
            Repeater {
                model: page.c.steps
                StepRow { required property string modelData; required property int index
                          width: column.width; text: modelData
                          last: !page.working && index === page.c.steps.length - 1 }
            }
            StepRow { visible: page.working; width: column.width; working: visible; last: true
                      text: aladdin.question.number > 0 ? "Waiting for you" : "Looking at the screen" }
            Item { width: 1; height: 22; visible: page.c.sources.length > 0 }
            Label { text: "From"; font.weight: Font.DemiBold; visible: page.c.sources.length > 0 }
            Repeater { model: page.c.sources
                       Label { required property string modelData; width: column.width; topPadding: 6; text: modelData
                               color: Theme.soft; font.pixelSize: 13; elide: Text.ElideRight; wrapMode: Text.NoWrap } }
        }
    }
    Column {
        id: bottom_
        width: Math.min(parent.width, 884)
        anchors.bottom: parent.bottom
        spacing: 12
        Composer { id: composer; visible: !page.working && aladdin.question.number === 0; width: parent.width; only: "computer"
                   blocked: !page.c.on
                   hint: page.c.on ? "Type a task, such as: open Calculator and work out 25 times 4" : "Turn computer control on first" }
        Item {
            width: parent.width; height: 44
            Rectangle { width: parent.width; height: 1; color: Theme.line }
            Rectangle { y: 22; width: 7; height: 7; radius: 4; color: page.c.on ? Theme.teal : "transparent"
                        border.color: page.c.on ? Theme.teal : Theme.faint }
            Label { id: state_; x: 21; y: 16; text: page.c.on ? "Computer control is on until Aladdin closes" : "Computer control is off" }
            Label { x: state_.x + state_.width + 14; y: 18; width: toggle.x - x - 10; wrapMode: Text.NoWrap; elide: Text.ElideRight
                    font.pixelSize: 12; color: Theme.faint
                    text: "Sending, buying, deleting, installing and signing in stay with you." }
            ActionButton { id: toggle; anchors.right: parent.right; y: 10; text: page.c.on ? "Turn off" : "Turn on"
                           look: page.c.on ? "plain" : "main"
                           enabled: aladdin.phase === "" && aladdin.question.number === 0 && aladdin.state !== "starting"
                           onClicked: page.c.switch() }
        }
    }
}
