import QtQuick
import QtQuick.Controls as QQC2
import org.kde.plasma.components as PlasmaComponents3
import org.kde.kirigami as Kirigami
import "logic.js" as Logic

// A task in the week view's narrow day columns: its title on a card in the
// colour of its priority (as tall as its time in the timeline, where it is
// given a height). Clicking it opens the full task (status,
// priority, due date, tags) in a popup.
Rectangle {
    id: card
    objectName: "taskCard"

    required property var task
    // Lines of title shown; the timeline sets a height instead, and the
    // title is cut where the card ends.
    property int maxLines: 3
    signal expand(var task, var card)

    readonly property bool closed: Logic.isClosed(task.status)
    readonly property string tone: Logic.priorityTone(Logic.priorityKey(task.priority))
    readonly property color toneColor: tone === "negative" ? Kirigami.Theme.negativeTextColor
                                       : tone === "neutral" ? Kirigami.Theme.neutralTextColor
                                       : tone === "disabled" ? Kirigami.Theme.disabledTextColor
                                       : tone === "text" ? Kirigami.Theme.textColor
                                       : Kirigami.Theme.disabledTextColor

    implicitHeight: title.implicitHeight + Kirigami.Units.smallSpacing * 2
    radius: Kirigami.Units.smallSpacing
    color: Qt.rgba(toneColor.r, toneColor.g, toneColor.b, area.containsMouse ? 0.35 : (tone === "" ? 0.12 : 0.22))
    border.width: 1
    border.color: Qt.rgba(toneColor.r, toneColor.g, toneColor.b, 0.6)
    clip: true
    opacity: closed ? 0.5 : 1

    PlasmaComponents3.Label {
        id: title
        anchors.fill: parent
        anchors.margins: Kirigami.Units.smallSpacing
        textFormat: Text.PlainText
        text: card.task.title
        font.pointSize: Kirigami.Theme.smallFont.pointSize
        font.strikeout: Logic.isDone(card.task.status)
        wrapMode: Text.Wrap
        elide: Text.ElideRight
        maximumLineCount: card.maxLines
    }

    MouseArea {
        id: area
        anchors.fill: parent
        hoverEnabled: true
        cursorShape: Qt.PointingHandCursor
        onClicked: card.expand(card.task, card)
    }

    Accessible.role: Accessible.Button
    Accessible.name: task.title
    QQC2.ToolTip.text: task.title
    QQC2.ToolTip.visible: area.containsMouse && title.truncated
}
