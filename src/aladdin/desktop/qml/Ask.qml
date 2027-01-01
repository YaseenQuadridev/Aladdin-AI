import QtQuick
import QtQuick.Controls.Basic
import "."

// One question. The safe answer has the focus, and keys pressed before it could be read do nothing.
FocusScope {
    id: ask
    readonly property var q: aladdin.question
    readonly property bool open: q.number > 0
    property bool ready: false
    readonly property int shown: q.number
    visible: open
    implicitHeight: open ? card.height : 0
    function answer(yes) {
        if (ready && open) q.reply(q.number, yes, q.wantsText ? field.text : "")
    }
    onShownChanged: {
        ready = false
        field.text = ""
        if (shown > 0) { quiet.restart(); ask.forceActiveFocus(); catcher.forceActiveFocus() }
    }
    // Ready only after a moment without any key.
    Timer { id: quiet; interval: 500
            onTriggered: { ask.ready = true; (ask.q.wantsText ? field : no).forceActiveFocus(Qt.TabFocusReason) } }
    Item { id: catcher; focus: true
           Keys.onPressed: event => { event.accepted = true; if (!ask.ready) quiet.restart() } }

    Rectangle {
        id: card
        width: parent.width
        height: column.height + 40
        radius: 5
        color: Theme.raised
        Accessible.role: Accessible.AlertMessage
        Accessible.name: title.text + ". " + ask.q.words + ". " + about.text
        Rectangle { width: 3; height: parent.height; color: Theme.gold }
        Column {
            id: column
            x: 24; y: 18; width: parent.width - 46; spacing: 12
            Label { id: title; width: parent.width; text: ask.q.title; font.pixelSize: 16; font.weight: Font.DemiBold }
            Rectangle {
                visible: ask.q.words !== ""
                width: parent.width; height: words.height + 20
                radius: 4; color: Theme.window; border.color: Theme.line
                Label { id: words; x: 14; y: 10; width: parent.width - 28; text: ask.q.words
                        font.family: Theme.mono; maximumLineCount: 8; elide: Text.ElideRight }
            }
            Label { id: about; visible: text !== ""; width: parent.width; text: ask.q.about; color: Theme.soft
                    lineHeight: 1.15; maximumLineCount: 14; elide: Text.ElideRight }
            TextField {
                id: field
                visible: ask.q.wantsText
                width: parent.width; height: 38
                leftPadding: 12
                color: Theme.text; font.family: Theme.ui; font.pixelSize: 15
                selectionColor: Theme.gold; selectedTextColor: Theme.goldInk
                Accessible.name: ask.q.title
                background: Rectangle { radius: 5; color: Theme.field; border.color: field.activeFocus ? Theme.unlit : Theme.line }
                Keys.onReturnPressed: event => { if (!event.isAutoRepeat && text.trim() !== "") ask.answer(true) }
            }
            Row {
                spacing: 10
                ActionButton { id: no; text: ask.q.no; onClicked: ask.answer(false)
                               Keys.onReturnPressed: event => { if (!event.isAutoRepeat) ask.answer(false) }
                               Keys.onEnterPressed: event => { if (!event.isAutoRepeat) ask.answer(false) } }
                ActionButton { id: yes; text: ask.q.yes; look: "main"; enabled: !ask.q.wantsText || field.text.trim() !== ""
                               onClicked: ask.answer(true)
                               Keys.onReturnPressed: event => { if (!event.isAutoRepeat) ask.answer(true) }
                               Keys.onEnterPressed: event => { if (!event.isAutoRepeat) ask.answer(true) } }
                Label { text: ask.q.note; font.pixelSize: 12; color: Theme.faint
                        anchors.verticalCenter: parent.verticalCenter; leftPadding: 6 }
            }
        }
    }
}
