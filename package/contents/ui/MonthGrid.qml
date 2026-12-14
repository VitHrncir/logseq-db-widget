import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.plasma.components as PlasmaComponents3
import org.kde.kirigami as Kirigami
import "logic.js" as Logic

// Six weeks of days around a month, starting on the locale's first weekday.
// Used by the date pickers and by the TODO calendar view, where days with
// tasks get a mark under their number.
GridLayout {
    id: grid

    property int shownYear: new Date().getFullYear()
    property int shownMonth: new Date().getMonth()
    property var selectedDate: null
    property var dateLocale: Qt.locale()
    // Marks by Logic.dayKey(date): { count, overdue, open }. Empty: no marks.
    property var marks: ({})
    property real cellWidth: Kirigami.Units.gridUnit * 2
    property real cellHeight: Kirigami.Units.gridUnit * 1.6

    signal dayClicked(var date)

    columns: 7
    columnSpacing: 0
    rowSpacing: 0

    // Week view: one row of days from rangeStart (the week's first day).
    // Otherwise six weeks around shownMonth.
    property var rangeStart: null
    property int weeks: 6

    // 0 is Sunday, as in Date.getDay().
    readonly property var days: {
        var out = [];
        if (rangeStart !== null) {
            for (var d = 0; d < weeks * 7; ++d)
                out.push(new Date(rangeStart.getFullYear(), rangeStart.getMonth(), rangeStart.getDate() + d));
            return out;
        }
        var first = new Date(shownYear, shownMonth, 1);
        var offset = (first.getDay() - dateLocale.firstDayOfWeek + 7) % 7;
        for (var i = 0; i < 42; ++i)
            out.push(new Date(shownYear, shownMonth, 1 - offset + i));
        return out;
    }

    Repeater {
        model: 7
        delegate: PlasmaComponents3.Label {
            required property int index
            Layout.fillWidth: true
            horizontalAlignment: Text.AlignHCenter
            opacity: 0.7
            font: Kirigami.Theme.smallFont
            text: grid.dateLocale.dayName((grid.dateLocale.firstDayOfWeek + index) % 7, Locale.ShortFormat)
        }
    }

    Repeater {
        model: grid.days
        delegate: PlasmaComponents3.ToolButton {
            id: day
            required property var modelData
            readonly property bool inMonth: grid.rangeStart !== null || modelData.getMonth() === grid.shownMonth
            readonly property bool isToday: Logic.sameDay(modelData, new Date())
            readonly property var mark: grid.marks[Logic.dayKey(modelData)] || null
            Layout.preferredWidth: grid.cellWidth
            Layout.preferredHeight: grid.cellHeight
            Layout.fillWidth: true
            text: modelData.getDate()
            opacity: inMonth ? 1 : 0.45
            font.bold: isToday
            font.underline: isToday
            checkable: false
            checked: Logic.sameDay(modelData, grid.selectedDate)
            onClicked: grid.dayClicked(modelData)
            Accessible.name: modelData.toLocaleDateString(grid.dateLocale, Locale.LongFormat)
                             + (mark ? ", " + i18np("%1 task", "%1 tasks", mark.count) : "")

            // A dot for a day with tasks: red if one is overdue, hollow if
            // they're all done or canceled.
            Rectangle {
                objectName: "dayMark"
                visible: day.mark !== null
                width: Math.round(Kirigami.Units.smallSpacing * 1.5)
                height: width
                radius: width / 2
                anchors.horizontalCenter: parent.horizontalCenter
                anchors.bottom: parent.bottom
                anchors.bottomMargin: 1
                color: !day.mark ? "transparent"
                       : day.mark.overdue ? Kirigami.Theme.negativeTextColor
                       : day.mark.open > 0 ? Kirigami.Theme.highlightColor : "transparent"
                border.width: day.mark && day.mark.open === 0 ? 1 : 0
                border.color: Kirigami.Theme.disabledTextColor
            }
        }
    }
}
