import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.plasma.components as PlasmaComponents3
import org.kde.kirigami as Kirigami
import "logic.js" as Logic

// Adds a tag to a new task: type one (new or existing), or pick one of the
// tags that have tasks. The tag being viewed comes first, then the rest
// alphabetically.
QQC2.Popup {
    id: picker
    objectName: "tagPicker"

    // Tag summary from the TODO list: { id, title, open, total }.
    property var tags: []
    property int currentTagId: -1

    signal picked(string title)

    readonly property var shownTags: Logic.pickerTags(tags, currentTagId, filter.text)

    padding: Kirigami.Units.smallSpacing * 2
    // Stay inside the widget's window.
    margins: 0
    width: Kirigami.Units.gridUnit * 14

    function pick(title) {
        picked(title);
        close();
    }

    // Enter: the typed tag, spelled like an existing one if it matches.
    function pickTyped() {
        var name = filter.text.trim().replace(/^#/, "").trim();
        if (name.length === 0)
            return;
        for (var i = 0; i < tags.length; ++i) {
            if (tags[i].title.toLowerCase() === name.toLowerCase()) {
                name = tags[i].title;
                break;
            }
        }
        pick(name);
    }

    onAboutToShow: filter.text = ""
    onOpened: filter.forceActiveFocus()

    contentItem: ColumnLayout {
        spacing: Kirigami.Units.smallSpacing

        PlasmaComponents3.TextField {
            id: filter
            objectName: "tagFilterField"
            Layout.fillWidth: true
            placeholderText: i18n("Type a tag, or pick one…")
            onAccepted: picker.pickTyped()
        }

        ListView {
            id: tagList
            objectName: "tagList"
            Layout.fillWidth: true
            Layout.preferredHeight: Math.min(count, 8) * Kirigami.Units.gridUnit * 1.8
            visible: count > 0
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            model: picker.shownTags
            delegate: QQC2.ItemDelegate {
                required property var modelData
                width: ListView.view.width
                height: Kirigami.Units.gridUnit * 1.8
                text: Logic.plain("#" + modelData.title)
                font.bold: modelData.id === picker.currentTagId
                onClicked: picker.pick(modelData.title)
            }
        }

        PlasmaComponents3.Label {
            visible: tagList.count === 0
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            opacity: 0.7
            text: filter.text.trim().length > 0
                  ? Logic.plain(i18n("Press Enter to add %1 as a new tag.", Logic.tagMarkup(filter.text.trim())))
                  : i18n("No tags on tasks yet. Type one to add it.")
        }
    }
}
