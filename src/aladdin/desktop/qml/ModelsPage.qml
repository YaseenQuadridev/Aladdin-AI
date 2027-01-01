import QtQuick
import QtQuick.Controls.Basic
import "."

Flickable {
    id: page
    readonly property var m: aladdin.library
    readonly property int half: (width - 60) / 2
    contentHeight: column.height
    clip: true
    boundsBehavior: Flickable.StopAtBounds
    ScrollBar.vertical: ScrollBar {}
    onVisibleChanged: if (visible) m.look()
    Column {
        id: column
        width: page.width - 14
        Head { width: parent.width; title: "Models"; about: "The local AI on this laptop, and more that you can download." }
        Item { width: 1; height: 26 }
        Row {
            spacing: 46
            Column {
                width: page.half
                Label { text: "On this laptop"; font.weight: Font.DemiBold }
                Item { width: 1; height: 10 }
                Repeater {
                    model: page.m.installed
                    Item {
                        required property var modelData
                        width: page.half; height: 58
                        Rectangle { width: parent.width; height: 1; color: Theme.line }
                        Rectangle { y: 26; width: 7; height: 7; radius: 4; color: modelData.used ? Theme.teal : "transparent"
                                    border.color: modelData.used ? Theme.teal : Theme.faint }
                        Label { x: 21; y: 10; width: parent.width - 100; text: modelData.name; font.family: Theme.mono; font.pixelSize: 13
                                wrapMode: Text.NoWrap; elide: Text.ElideRight }
                        Label { x: 21; y: 31; text: modelData.use; font.pixelSize: 12; color: Theme.faint }
                        Label { anchors { right: parent.right; verticalCenter: parent.verticalCenter } text: modelData.size; color: Theme.soft }
                    }
                }
                Rectangle { width: parent.width; height: 1; color: Theme.line }
                Label { visible: page.m.installed.length === 0; topPadding: 14; color: Theme.soft; width: parent.width
                        text: "No models can be shown, because Ollama does not answer." }
            }
            Column {
                width: page.half
                Label { text: "Download more"; font.weight: Font.DemiBold }
                Item { width: 1; height: 10 }
                Repeater {
                    model: page.m.offers
                    Item {
                        id: offer
                        required property var modelData
                        width: page.half; height: 58
                        Rectangle { width: parent.width; height: 1; color: Theme.line }
                        Label { y: 9; text: offer.modelData.title }
                        Label { visible: !offer.modelData.loading; y: 31; text: offer.modelData.name; font.family: Theme.mono
                                font.pixelSize: 12; color: Theme.faint }
                        Rectangle { visible: offer.modelData.loading; y: 32; width: get.x - 20; height: 4; radius: 2; color: Theme.line
                                    Rectangle { width: parent.width * page.m.part; height: 4; radius: 2; color: Theme.gold } }
                        Label { visible: offer.modelData.loading; y: 38; text: page.m.progress; font.pixelSize: 11; color: Theme.faint }
                        Label { visible: !offer.modelData.loading; anchors { right: get.left; rightMargin: 14; verticalCenter: parent.verticalCenter }
                                text: offer.modelData.size; color: Theme.soft }
                        ActionButton { id: get; anchors { right: parent.right; verticalCenter: parent.verticalCenter }
                            text: offer.modelData.loading ? "Stop" : "Download"
                            look: offer.modelData.loading ? "stop" : "plain"; icon_: offer.modelData.loading ? "stop" : ""
                            enabled: offer.modelData.loading || (!page.m.busy && aladdin.question.number === 0 && aladdin.state === "ready")
                            Accessible.name: text + ", " + offer.modelData.title
                            onClicked: offer.modelData.loading ? page.m.stop() : page.m.download(offer.modelData.name) }
                    }
                }
                Rectangle { width: parent.width; height: 1; color: Theme.line }
            }
        }
        Item { width: 1; height: 18 }
        Label { visible: text !== ""; text: page.m.note; width: parent.width; bottomPadding: 10 }
        Label { text: page.m.room; font.pixelSize: 12; color: Theme.faint }
        Label { text: "A new model is not used until you choose it in config.yaml."; font.pixelSize: 12; color: Theme.faint }
    }
}
