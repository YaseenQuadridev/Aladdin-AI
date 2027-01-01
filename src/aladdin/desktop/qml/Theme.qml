pragma Singleton
import QtQuick

// Every colour and typeface of the window, in one place.
QtObject {
    readonly property color window: "#0F1626"
    readonly property color side: "#0B111E"
    readonly property color raised: "#182238"
    readonly property color field: "#131C2F"
    readonly property color line: "#27334D"
    readonly property color text: "#EDE8DD"
    readonly property color soft: "#AAB3C5"
    readonly property color faint: "#8490A8"
    readonly property color gold: "#DDB66C"
    readonly property color goldInk: "#1B1406"
    readonly property color teal: "#55B9B2"
    readonly property color red: "#E57A68"
    readonly property color unlit: "#3A4868"

    readonly property string ui: "Segoe UI Variable Text"
    readonly property string heading: "Segoe UI Variable Display"
    readonly property string book: "Sitka Text"
    readonly property string mono: "Cascadia Mono"

    readonly property string arch: "M50 4C55 15 74 20 75 37C88 40 92 50 92 60V80C80 80 76 88 73 92C62 89 54 92 50 98C46 92 38 89 27 92C24 88 20 80 8 80V60C8 50 12 40 25 37C26 20 45 15 50 4Z"
    readonly property string star: "M50 32C52 50 55 54 71 58C55 62 52 66 50 84C48 66 45 62 29 58C45 54 48 50 50 32Z"
    readonly property var icons: ({
        home: "M3 9.5 10 3.5l7 6V16.5H12.5V12h-5v4.5H3z",
        talk: "M3 4h14v9.5H9L5.5 16.5v-3H3z",
        task: "M3 5.5 4.5 7 7 4M3 13l1.5 1.5L7 11.5M10 5.5h7M10 13h7",
        computer: "M2.5 4h15v9.5h-15zM7 16.5h6",
        memory: "M4 3.5h10.5a1.5 1.5 0 0 1 1.5 1.5v11.5H5.5A1.5 1.5 0 0 1 4 15zM7.5 7h5M4 14.5a1.5 1.5 0 0 1 1.5-1.5H16",
        models: "M10 3v9M6.5 8.8 10 12.3l3.5-3.5M3.5 13v3.5h13V13",
        system: "M3 6h8M15 6h2M3 14h2M9 14h8M15 6a2 2 0 1 1-4 0a2 2 0 1 1 4 0M9 14a2 2 0 1 1-4 0a2 2 0 1 1 4 0",
        lock: "M5 9h10v7.5H5zM7 9V6.5a3 3 0 0 1 6 0V9",
        mic: "M7.5 5a2.5 2.5 0 0 1 5 0v4a2.5 2.5 0 0 1-5 0zM4.5 9.5a5.5 5.5 0 0 0 11 0M10 15v2.5",
        stop: "M5.5 5.5h9v9h-9z",
        done: "M4.5 10.5 8.5 14.5 15.5 6",
        link: "M8 5H4.5v10.5H15V12M11 4h5v5M16 4 9.5 10.5"
    })
}
