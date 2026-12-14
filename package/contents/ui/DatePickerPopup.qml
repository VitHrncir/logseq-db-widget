import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.plasma.components as PlasmaComponents3
import org.kde.kirigami as Kirigami
import "logic.js" as Logic

// Picks a day: for a new task, its due or scheduled date; for an existing
// task, its due date. Weeks start on the day your region's date format uses.
QQC2.Popup {
    id: picker
    objectName: "datePicker"

    required property var backend
    // Local midnight of the chosen day, or null.
    property var selectedDate: null
    // "deadline" (shown as "Due") or "scheduled".
    property string kind: "deadline"
    // Offer the Due/Scheduled choice (off when changing a task's due date).
    property bool showKind: true
    // Offer a start and end time for a due date (with the KDE calendar on:
    // the time goes into the task's title, where the calendar reads it).
    // Picking a day then doesn't close the picker; "Set" does.
    property bool showTimes: false
    readonly property bool timesShown: showTimes && kind === "deadline"
    property bool allDay: true
    property string startTime: ""
    property string endTime: ""
    // The chosen time: null for all day, or { start: "HH:MM", end: "HH:MM" or "" }.
    readonly property var timeSpan: timesShown && !allDay && Logic.isTime(startTime)
                                    ? { start: Logic.padTime(startTime),
                                        end: Logic.isTime(endTime) ? Logic.padTime(endTime) : "" }
                                    : null
    readonly property bool timesValid: allDay || (Logic.isTime(startTime)
                                                  && (endTime.trim().length === 0 || Logic.isTime(endTime)))

    // A day was picked (a Date), or the date was cleared (null); time as timeSpan.
    signal picked(var date, var time)

    // Start from a task's title: its time, or all day.
    function setTimeFrom(title) {
        var found = Logic.findTime(title);
        allDay = found === null;
        startTime = found ? found.start : "";
        endTime = found ? found.end : "";
    }

    property int shownYear: new Date().getFullYear()
    property int shownMonth: new Date().getMonth()

    readonly property var dateLocale: backend && backend.systemTimeLocale.length > 0
                                  ? Qt.locale(backend.systemTimeLocale) : Qt.locale()

    padding: Kirigami.Units.smallSpacing * 2
    // Stay inside the widget's window.
    margins: 0

    function startOfDay(date) {
        return new Date(date.getFullYear(), date.getMonth(), date.getDate());
    }

    function sameDay(a, b) {
        return a !== null && b !== null && a.getFullYear() === b.getFullYear()
               && a.getMonth() === b.getMonth() && a.getDate() === b.getDate();
    }

    function choose(date) {
        selectedDate = startOfDay(date);
        if (!timesShown)
            apply();
    }

    function apply() {
        if (selectedDate === null || !timesValid)
            return;
        close();
        picked(selectedDate, timeSpan);
    }

    function chooseInDays(days) {
        var today = new Date();
        choose(new Date(today.getFullYear(), today.getMonth(), today.getDate() + days));
    }

    function clear() {
        selectedDate = null;
        close();
        picked(null, null);
    }

    function showMonth(offset) {
        var first = new Date(shownYear, shownMonth + offset, 1);
        shownYear = first.getFullYear();
        shownMonth = first.getMonth();
    }

    onAboutToShow: {
        var base = selectedDate || new Date();
        shownYear = base.getFullYear();
        shownMonth = base.getMonth();
    }

    // Six weeks from the week holding the 1st, starting on the locale's
    // first weekday (0 is Sunday, as in Date.getDay()).
    readonly property var days: {
        var first = new Date(shownYear, shownMonth, 1);
        var offset = (first.getDay() - dateLocale.firstDayOfWeek + 7) % 7;
        var out = [];
        for (var i = 0; i < 42; ++i)
            out.push(new Date(shownYear, shownMonth, 1 - offset + i));
        return out;
    }

    contentItem: ColumnLayout {
        spacing: Kirigami.Units.smallSpacing

        RowLayout {
            Layout.alignment: Qt.AlignHCenter
            visible: picker.showKind

            QQC2.RadioButton {
                objectName: "kindDue"
                text: i18n("Due date")
                checked: picker.kind === "deadline"
                onToggled: if (checked) picker.kind = "deadline"
            }
            QQC2.RadioButton {
                objectName: "kindScheduled"
                text: i18n("Scheduled")
                checked: picker.kind === "scheduled"
                onToggled: if (checked) picker.kind = "scheduled"
            }
        }

        RowLayout {
            Layout.fillWidth: true

            PlasmaComponents3.ToolButton {
                icon.name: "go-previous"
                display: QQC2.AbstractButton.IconOnly
                text: i18n("Previous month")
                onClicked: picker.showMonth(-1)
                QQC2.ToolTip.text: text
                QQC2.ToolTip.visible: hovered
            }
            PlasmaComponents3.Label {
                objectName: "monthLabel"
                Layout.fillWidth: true
                horizontalAlignment: Text.AlignHCenter
                font.bold: true
                text: picker.dateLocale.standaloneMonthName(picker.shownMonth, Locale.LongFormat) + " " + picker.shownYear
            }
            PlasmaComponents3.ToolButton {
                icon.name: "go-next"
                display: QQC2.AbstractButton.IconOnly
                text: i18n("Next month")
                onClicked: picker.showMonth(1)
                QQC2.ToolTip.text: text
                QQC2.ToolTip.visible: hovered
            }
        }

        GridLayout {
            columns: 7
            columnSpacing: 0
            rowSpacing: 0
            Layout.alignment: Qt.AlignHCenter

            Repeater {
                model: 7
                delegate: PlasmaComponents3.Label {
                    required property int index
                    Layout.fillWidth: true
                    horizontalAlignment: Text.AlignHCenter
                    opacity: 0.7
                    font: Kirigami.Theme.smallFont
                    text: picker.dateLocale.dayName((picker.dateLocale.firstDayOfWeek + index) % 7, Locale.ShortFormat)
                }
            }

            Repeater {
                model: picker.days
                delegate: PlasmaComponents3.ToolButton {
                    required property var modelData
                    readonly property bool inMonth: modelData.getMonth() === picker.shownMonth
                    readonly property bool isToday: picker.sameDay(modelData, new Date())
                    Layout.preferredWidth: Kirigami.Units.gridUnit * 2
                    Layout.preferredHeight: Kirigami.Units.gridUnit * 1.6
                    text: modelData.getDate()
                    opacity: inMonth ? 1 : 0.45
                    font.bold: isToday
                    font.underline: isToday
                    checkable: false
                    checked: picker.sameDay(modelData, picker.selectedDate)
                    onClicked: picker.choose(modelData)
                    Accessible.name: modelData.toLocaleDateString(picker.dateLocale, Locale.LongFormat)
                }
            }
        }

        RowLayout {
            Layout.alignment: Qt.AlignHCenter

            PlasmaComponents3.Button {
                text: i18n("Today")
                onClicked: picker.chooseInDays(0)
            }
            PlasmaComponents3.Button {
                text: i18n("Tomorrow")
                onClicked: picker.chooseInDays(1)
            }
            PlasmaComponents3.Button {
                text: i18n("In a week")
                onClicked: picker.chooseInDays(7)
            }
            PlasmaComponents3.ToolButton {
                visible: picker.selectedDate !== null
                icon.name: "edit-clear"
                display: QQC2.AbstractButton.IconOnly
                text: i18n("No date")
                onClicked: picker.clear()
                QQC2.ToolTip.text: text
                QQC2.ToolTip.visible: hovered
            }
        }

        // A start and end time (KDE calendar on); empty end: just a start.
        RowLayout {
            objectName: "timeRow"
            visible: picker.timesShown
            Layout.alignment: Qt.AlignHCenter

            QQC2.CheckBox {
                objectName: "allDayBox"
                text: i18n("All day")
                checked: picker.allDay
                onToggled: picker.allDay = checked
            }
            PlasmaComponents3.TextField {
                objectName: "startTimeField"
                enabled: !picker.allDay
                implicitWidth: Kirigami.Units.gridUnit * 3.5
                horizontalAlignment: Text.AlignHCenter
                placeholderText: i18nc("time format hint", "hh:mm")
                text: picker.startTime
                onTextEdited: picker.startTime = text
                onAccepted: picker.apply()
                Accessible.name: i18n("Start time")
            }
            PlasmaComponents3.Label {
                text: "\u2013"
                enabled: !picker.allDay
            }
            PlasmaComponents3.TextField {
                objectName: "endTimeField"
                enabled: !picker.allDay
                implicitWidth: Kirigami.Units.gridUnit * 3.5
                horizontalAlignment: Text.AlignHCenter
                placeholderText: i18nc("time format hint", "hh:mm")
                text: picker.endTime
                onTextEdited: picker.endTime = text
                onAccepted: picker.apply()
                Accessible.name: i18n("End time (optional)")
            }
        }

        PlasmaComponents3.Label {
            visible: picker.timesShown && !picker.timesValid
            Layout.alignment: Qt.AlignHCenter
            font: Kirigami.Theme.smallFont
            color: Kirigami.Theme.negativeTextColor
            text: i18n("Use 24-hour times, like 9:30 or 14:00.")
        }

        PlasmaComponents3.Button {
            objectName: "setDateButton"
            visible: picker.timesShown
            Layout.alignment: Qt.AlignHCenter
            text: i18n("Set")
            icon.name: "dialog-ok-apply"
            enabled: picker.selectedDate !== null && picker.timesValid
            onClicked: picker.apply()
        }
    }
}
