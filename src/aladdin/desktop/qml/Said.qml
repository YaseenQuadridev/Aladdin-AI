import QtQuick
import "."

// Words that can be selected and copied. Always plain text; only the parts in "bold" are heavier.
TextEdit {
    id: said
    textFormat: TextEdit.PlainText
    property var bold: []
    property bool book: true
    property bool dressing: false
    function dressUp() {
        if (dressing || !book) return
        dressing = true
        aladdin.dress(textDocument, bold)
        dressing = false
    }
    readOnly: true
    selectByMouse: true
    wrapMode: TextEdit.Wrap
    color: Theme.text
    selectionColor: Theme.gold
    selectedTextColor: Theme.goldInk
    font.family: book ? Theme.book : Theme.ui
    font.pixelSize: book ? 17 : 14
    Accessible.name: text
    onTextChanged: dressUp()
    onBoldChanged: dressUp()
    Component.onCompleted: dressUp()
}
