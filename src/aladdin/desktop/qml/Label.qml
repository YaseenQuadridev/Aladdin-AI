import QtQuick
import "."

// Text is never read as HTML, so nothing in it can load a picture or a page.
Text {
    textFormat: Text.PlainText
    font.family: Theme.ui
    font.pixelSize: 14
    color: Theme.text
    wrapMode: Text.Wrap
}
