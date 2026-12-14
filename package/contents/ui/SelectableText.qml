import QtQuick
import QtQuick.Controls as QQC2
import org.kde.plasma.components as PlasmaComponents3
import org.kde.kirigami as Kirigami

// Read-only text you can select and copy: drag to select, Ctrl+C, or right-click
// for Copy (the selection, or all of it when nothing is selected). What's copied
// is the text as shown, so a command written as `code` comes without the
// backticks. Links still open with a click.
PlasmaComponents3.TextArea {
    id: area

    readOnly: true
    selectByMouse: true
    // Kept while the right-click menu is open; dropped when focus moves on.
    persistentSelection: true
    wrapMode: Text.Wrap
    textFormat: Text.MarkdownText
    background: null
    padding: 0
    leftPadding: 0
    rightPadding: 0
    topPadding: 0
    bottomPadding: 0
    color: Kirigami.Theme.textColor
    selectionColor: Kirigami.Theme.highlightColor
    selectedTextColor: Kirigami.Theme.highlightedTextColor
    activeFocusOnTab: false

    // The selection, or else all of the text, to the clipboard.
    function copyText() {
        if (selectedText.length > 0) {
            copy();
            return;
        }
        selectAll();
        copy();
        deselect();
    }

    onActiveFocusChanged: {
        if (!activeFocus && !copyMenu.opened)
            deselect();
    }

    HoverHandler {
        cursorShape: area.hoveredLink.length > 0 ? Qt.PointingHandCursor : Qt.IBeamCursor
    }

    TapHandler {
        acceptedButtons: Qt.RightButton
        onTapped: copyMenu.popup()
    }

    PlasmaComponents3.Menu {
        id: copyMenu

        PlasmaComponents3.MenuItem {
            text: area.selectedText.length > 0 ? i18n("Copy") : i18n("Copy all")
            icon.name: "edit-copy"
            onTriggered: area.copyText()
        }
        PlasmaComponents3.MenuItem {
            text: i18n("Select all")
            icon.name: "edit-select-all"
            onTriggered: {
                area.forceActiveFocus();
                area.selectAll();
            }
        }
        onClosed: {
            if (!area.activeFocus)
                area.deselect();
        }
    }
}
