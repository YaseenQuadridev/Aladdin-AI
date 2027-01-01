import QtQuick
import QtQuick.Controls.Basic
import "."

Item {
    id: page
    property alias box: composer
    readonly property var t: aladdin.task
    readonly property bool empty: t.state === ""
    function clock(all) { return (all >= 60 ? Math.floor(all / 60) + " min " : "") + all % 60 + " s" }

    Flickable {
        id: flick
        anchors { left: parent.left; right: parent.right; top: parent.top; bottom: bottom_.top; bottomMargin: 14 }
        contentHeight: column.height
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        ScrollBar.vertical: ScrollBar {}
        Column {
            id: column
            width: Math.min(parent.width - 14, 884)
            Head {
                width: parent.width
                title: page.empty ? "Tasks" : page.t.title
                about: page.empty ? "Three agents plan, write and review an answer. This can take several minutes on this laptop."
                     : page.t.state === "working" ? "Working for " + page.clock(page.t.seconds) + ". Nothing in the answer is checked against a source."
                     : page.t.state === "paused" ? "Stopped after " + page.clock(page.t.seconds) + "."
                     : page.t.state === "done" ? "Finished in " + page.clock(page.t.seconds) + "."
                     : "Ended after " + page.clock(page.t.seconds) + "."
                button: page.t.state === "working" ? (aladdin.phase === "stopping" ? "Stopping" : "Stop")
                        : page.t.state === "paused" ? "Continue" : page.empty ? "" : "New task"
                look: page.t.state === "working" ? "stop" : page.t.state === "paused" ? "main" : "plain"
                onPressed: page.t.state === "working" ? aladdin.stop() : page.t.state === "paused" ? page.t.resume() : page.t.clear()
            }
            Item { width: 1; height: 30; visible: !page.empty }
            Row {
                visible: !page.empty
                width: parent.width
                Repeater {
                    model: page.t.agents
                    Item {
                        id: agent
                        required property var modelData
                        required property int index
                        readonly property string part: modelData.part
                        width: column.width / 3; height: 118
                        Mark { width: 40; height: 40; working: agent.part === "working"; finished: agent.part === "done"
                               unlit: agent.part === "waiting" }
                        Rectangle { visible: agent.index < 2; x: 54; y: 20; width: parent.width - 68; height: 1; color: Theme.line }
                        Label { y: 52; text: agent.modelData.name; font.pixelSize: 16; font.weight: Font.DemiBold }
                        Label { y: 74; text: agent.modelData.about; font.pixelSize: 12; color: Theme.faint; width: parent.width - 24
                                wrapMode: Text.NoWrap; elide: Text.ElideRight }
                        Label { y: 98; text: agent.modelData.now
                                color: agent.part === "working" ? Theme.gold : agent.part === "done" ? Theme.teal : Theme.faint }
                    }
                }
            }
            Item { width: 1; height: 28; visible: answer.visible }
            Rectangle {
                id: answer
                visible: page.t.answer !== ""
                readonly property var words: aladdin.formatted(page.t.answer)
                width: parent.width; height: said.height + 30
                radius: 7; color: Theme.raised
                Said { id: said; x: 18; y: 14; width: parent.width - 36; textFormat: TextEdit.PlainText
                       bold: answer.words.bold; text: answer.words.text }
            }
            Item { width: 1; height: 10; visible: note.visible }
            Label { id: note; visible: text !== ""; width: parent.width; text: page.t.note; color: Theme.soft }
            Item { width: 1; height: 28; visible: !page.empty }
            Label { text: "Steps"; font.weight: Font.DemiBold; visible: !page.empty }
            Item { width: 1; height: 10 }
            Repeater {
                model: page.t.steps
                StepRow { required property var modelData; required property int index
                          width: column.width; text: modelData.text; side: modelData.agent
                          last: page.t.state !== "working" && index === page.t.steps.length - 1 }
            }
            StepRow { visible: page.t.state === "working"; width: column.width; text: page.t.now; working: visible; last: true }
            Item { width: 1; height: 12 }
            Label { visible: !page.empty; text: page.t.counts; font.pixelSize: 12; color: Theme.faint }
        }
    }
    Column {
        id: bottom_
        width: Math.min(parent.width, 884)
        anchors.bottom: parent.bottom
        spacing: 9
        Composer { id: composer; visible: page.t.state !== "working"; width: parent.width; only: "task"
                   hint: "Describe a task, such as: compare three ways to learn touch typing" }
        Label { font.pixelSize: 12; color: Theme.faint
                text: page.t.state === "working" ? "Aladdin works on one thing at a time. You can send a message when this task is done or stopped."
                                                 : "Tasks are forgotten when Aladdin closes." }
    }
}
