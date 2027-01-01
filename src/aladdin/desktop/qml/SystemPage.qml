import QtQuick
import QtQuick.Controls.Basic
import "."

Flickable {
    id: page
    readonly property int half: (width - 60) / 2
    readonly property var web: aladdin.search
    readonly property var voice: aladdin.speech
    readonly property var control: aladdin.computer
    contentHeight: column.height
    clip: true
    boundsBehavior: Flickable.StopAtBounds
    ScrollBar.vertical: ScrollBar {}
    Column {
        id: column
        width: page.width - 14
        Head { width: parent.width; title: "System"; about: "What is running now, and the settings Aladdin started with." }
        Item { width: 1; height: 26 }
        Row {
            spacing: 46
            Column {
                width: page.half
                Label { text: "Running now"; font.weight: Font.DemiBold }
                Item { width: 1; height: 10 }
                StatusRow { width: parent.width; text: "Chat model"; lit: aladdin.state === "ready"
                            side: ({ready: "Ready", starting: "Starting", offline: "Not answering", failed: "Could not start"})[aladdin.state] }
                StatusRow { width: parent.width; text: "Web search"; lit: page.web.state === "on"
                            side: page.web.state === "on" ? "On" : page.web.state === "off" ? "Off" : "One moment"
                            button: page.web.state === "on" ? "Turn off" : page.web.state === "off" ? "Turn on" : ""
                            onPressed: page.web.switch() }
                StatusRow { width: parent.width; text: "Voice"; lit: page.voice.state !== "off" && page.voice.state !== "starting"
                            side: page.voice.state === "off" ? "Off" : page.voice.state === "starting" ? "Starting" : "On"
                            button: page.voice.state === "off" ? "Turn on" : page.voice.state === "on" ? "Turn off" : ""
                            onPressed: page.voice.switch() }
                StatusRow { width: parent.width; text: "Computer control"; lit: page.control.on; side: page.control.on ? "On" : "Off"
                            button: aladdin.phase !== "" ? "" : page.control.on ? "Turn off" : "Turn on"
                            onPressed: page.control.switch() }
                StatusRow { width: parent.width; text: "Online services"; lit: aladdin.services > 0; last: true
                            side: aladdin.services === 0 ? "None allowed" : aladdin.services + " allowed"
                            button: aladdin.services > 0 && aladdin.phase === "" ? "Turn off" : ""
                            onPressed: aladdin.turnOffServices() }
                Item { width: 1; height: 28 }
                Label { text: "Activity log"; font.weight: Font.DemiBold }
                Label { topPadding: 8; width: parent.width; color: Theme.soft
                        text: (aladdin.unknownActions === 0 ? "Every past action has a known result."
                               : aladdin.unknownActions + " past actions have no known result. They may or may not have run.")
                              + " The log never holds your messages." }
            }
            Column {
                width: page.half
                Label { text: "Settings"; font.weight: Font.DemiBold }
                Item { width: 1; height: 10 }
                Repeater {
                    model: aladdin.settings
                    StatusRow { required property var modelData; required property int index
                                width: page.half; key: 200; text: modelData.name; side: modelData.value; exact: modelData.exact
                                last: index === aladdin.settings.length - 1 }
                }
                Label { topPadding: 12; width: parent.width; font.pixelSize: 12; color: Theme.faint
                        text: "These are shown only. They come from config.yaml, which the app does not change." }
            }
        }
    }
}
