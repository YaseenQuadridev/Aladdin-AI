import QtQuick
import QtQuick.Controls.Basic
import "."

Item {
    id: page
    property alias box: composer
    readonly property int column: Math.min(width, 884)

    ListView {
        id: list
        property bool follow: true
        width: page.column + 14
        anchors { top: parent.top; bottom: bottom_.top; bottomMargin: 14 }
        clip: true
        spacing: 16
        model: aladdin.talk
        boundsBehavior: Flickable.StopAtBounds
        ScrollBar.vertical: ScrollBar { policy: list.contentHeight > list.height ? ScrollBar.AlwaysOn : ScrollBar.AlwaysOff }
        // Stay at the newest words, unless the person scrolled up to read.
        onMovementEnded: follow = atYEnd
        // Web results with their summary can be higher than the page. Then their top counts.
        function showNewest() {
            const last = itemAtIndex(count - 1)
            if (last && last.links.length > 0 && last.height > height) positionViewAtIndex(count - 1, ListView.Beginning)
            else positionViewAtEnd()
        }
        onContentHeightChanged: if (follow) Qt.callLater(showNewest)
        onHeightChanged: if (follow) Qt.callLater(showNewest)
        onCountChanged: { follow = true; Qt.callLater(showNewest) }
        WheelHandler { onWheel: event => { if (event.angleDelta.y > 0) list.follow = false
                                           else Qt.callLater(() => list.follow = list.atYEnd) }
                       blocking: false }
        delegate: Item {
            id: row
            required property string who
            required property string body
            required property string note
            required property var bold
            required property var links
            required property int index
            readonly property bool working: who === "aladdin" && aladdin.busyPage === "talk" && aladdin.phase !== "listening" && index === list.count - 1
            width: page.column
            height: Math.max(under.visible ? under.y + under.height : 0, results.y + results.height, label.height + 8)

            Row {
                id: label
                y: 8
                spacing: 7
                Mark { visible: row.working; working: row.working }
                Label {
                    text: row.working ? ({writing: "Writing", stopping: "Stopping", searching: "Searching", reading: "Reading", speaking: "Speaking"})[aladdin.phase] ?? "Thinking"
                          : row.who === "you" ? "You" : row.who === "aladdin" ? "Aladdin" : ""
                    font.pixelSize: 12; color: Theme.faint; height: 20; verticalAlignment: Text.AlignVCenter
                }
            }
            Rectangle {
                id: words
                x: 84
                visible: row.body !== ""
                width: Math.min(measure.implicitWidth + 36, page.column - 84, 740)
                height: text_.height + (row.who === "aladdin" ? 27 : 16)
                radius: 7
                color: row.who === "you" ? Theme.line : row.who === "aladdin" ? Theme.raised : "transparent"
                border.width: row.who === "info" ? 1 : 0
                border.color: Theme.line
                Text {  // only to know how wide the words would be on one line
                    id: measure; visible: false; text: row.body; textFormat: Text.PlainText
                    font: text_.font
                }
                Said {
                    id: text_
                    textFormat: TextEdit.PlainText
                    book: row.who === "aladdin"
                    bold: row.bold
                    x: 17
                    y: row.who === "aladdin" ? 13 : 8
                    width: parent.width - 34
                    text: row.body
                    color: row.who === "info" ? Theme.soft : Theme.text
                    font.pixelSize: row.who === "aladdin" ? 17 : row.who === "you" ? 15 : 14
                }
            }
            Column {
                id: results
                x: 84; y: words.visible ? words.height + (row.links.length ? 10 : 0) : 0
                width: Math.min(page.column - 84, 740)
                Repeater {
                    model: row.links
                    AbstractButton {
                        id: link
                        required property var modelData
                        required property int index
                        width: results.width; height: 48
                        Accessible.role: Accessible.Link
                        Accessible.name: modelData.title + ", " + modelData.link
                        onClicked: aladdin.search.openLink(row.index, index)
                        background: Rectangle {
                            color: link.hovered ? Theme.field : "transparent"
                            border.width: link.visualFocus ? 2 : 0; border.color: Theme.text
                            Rectangle { width: parent.width; height: 1; color: Theme.line }
                            Rectangle { visible: link.index === row.links.length - 1; y: 47; width: parent.width; height: 1; color: Theme.line }
                        }
                        contentItem: Item {
                            Label { y: 5; width: 26; text: link.index + 1; color: Theme.gold; font.pixelSize: 13 }
                            Label { x: 26; y: 4; width: parent.width - 60; text: link.modelData.title; wrapMode: Text.NoWrap; elide: Text.ElideRight }
                            Label { x: 26; y: 25; width: parent.width - 60; text: link.modelData.link; font.pixelSize: 12; color: Theme.faint
                                    wrapMode: Text.NoWrap; elide: Text.ElideRight }
                            Icon { anchors { right: parent.right; verticalCenter: parent.verticalCenter } name: "link"; width: 16; height: 16; color: Theme.faint }
                        }
                    }
                }
            }
            Label {
                id: under
                visible: text !== ""
                x: 84; width: 740
                y: Math.max(results.y + results.height, words.visible ? 0 : 8) + 6
                text: row.working && aladdin.phase === "thinking" && row.body === ""
                      ? "" : row.note
                font.pixelSize: 12; color: Theme.faint
            }
        }
    }
    Label {
        visible: list.count === 0
        x: 0; y: 8
        text: "Nothing here yet. Type a message below."
        color: Theme.soft
    }

    Column {
        id: bottom_
        width: page.column
        anchors.bottom: parent.bottom
        z: 5
        spacing: 9
        Rectangle {
            visible: aladdin.state === "offline" || aladdin.state === "failed"
            width: parent.width
            height: problem.height + 36
            color: Theme.raised
            radius: 4
            Accessible.role: Accessible.AlertMessage
            Accessible.name: title.text + ". " + why.text
            Rectangle { width: 3; height: parent.height; color: Theme.red }
            Column {
                id: problem
                x: 25; y: 18; width: parent.width - 47; spacing: 6
                Label { id: title; font.pixelSize: 16; font.weight: Font.DemiBold
                        text: aladdin.state === "failed" ? "Aladdin could not start" : "The model is not answering" }
                Label { id: why; width: parent.width; color: Theme.soft
                        text: aladdin.state === "failed" ? aladdin.problem
                              : "The program that runs the model does not seem to be on. What you typed is still in the box below."
                                + (aladdin.online ? "" : " Aladdin checks again every few seconds.") }
                Item { width: 1; height: 4; visible: again.visible }
                ActionButton { id: again; visible: aladdin.state === "offline"; text: "Try again"; onClicked: aladdin.checkModel() }
            }
        }
        Composer {
            id: composer
            visible: aladdin.question.number === 0
            width: parent.width
            listRoom: bottom_.y + composer.y
            hint: aladdin.phase !== "" ? "Type your next message. You can send it when this answer is done."
                                       : "Type a message, or / for commands"
        }
        Label { text: "Answers can be wrong. Check what matters."; font.pixelSize: 12; color: Theme.faint }
    }
}
