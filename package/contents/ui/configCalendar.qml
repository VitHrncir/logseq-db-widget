import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import org.kde.kcmutils as KCM

KCM.SimpleKCM {
    id: page

    // The calendar view in the TODO tab.
    property string cfg_todoView: "list"
    property string cfg_calendarSpan: "month"
    property int cfg_calendarFirstDay: -1
    property string cfg_calendarWeekDays: "0123456"
    property int cfg_calendarDayStart: 8
    property int cfg_calendarDayEnd: 18
    onCfg_todoViewChanged: todoViewBox.currentIndex = Math.max(0, todoViewBox.indexOfValue(cfg_todoView))
    onCfg_calendarSpanChanged: calendarSpanBox.currentIndex = Math.max(0, calendarSpanBox.indexOfValue(cfg_calendarSpan))
    onCfg_calendarFirstDayChanged: firstDayBox.currentIndex = Math.max(0, firstDayBox.indexOfValue(cfg_calendarFirstDay))

    // The region's date locale (KDE's Region & Language "Time" format),
    // from the helper; until it answers, Qt's.
    property string regionLocale: ""
    readonly property var dateLocale: regionLocale.length > 0 ? Qt.locale(regionLocale) : Qt.locale()
    readonly property int firstDay: cfg_calendarFirstDay >= 0 && cfg_calendarFirstDay <= 6
                                    ? cfg_calendarFirstDay : dateLocale.firstDayOfWeek
    // The seven days from the first one, as Date.getDay() numbers.
    readonly property var weekOrder: [0, 1, 2, 3, 4, 5, 6].map(function (i) { return (page.firstDay + i) % 7; })

    function dayShown(day) {
        return cfg_calendarWeekDays.indexOf(String(day)) !== -1;
    }

    function setDayShown(day, on) {
        var days = "";
        for (var d = 0; d < 7; ++d) {
            if (d === day ? on : dayShown(d))
                days += d;
        }
        cfg_calendarWeekDays = days;
    }

    function hourText(hour) {
        return (hour < 10 ? "0" : "") + hour + ":00";
    }

    // The calendar sync to KDE (Akonadi).
    property alias cfg_calendarSync: enableBox.checked
    property var cfg_calendarGraphs: []
    // Read only, to find the graphs (Plasma saves only the page you're on).
    property string cfg_graphName: ""
    property string cfg_cliPath: ""
    property string cfg_appImagePath: ""
    property string cfg_pythonCommand: ""

    property var detectedGraphs: []
    property string detectStatus: ""
    readonly property string calendarFile: "~/.local/share/logseq-db-widget/logseq-tasks.ics"

    // Every graph found, plus any picked earlier that isn't found now (so it
    // can still be unticked).
    readonly property var shownGraphs: {
        var list = detectedGraphs.slice();
        var picked = cfg_calendarGraphs || [];
        for (var i = 0; i < picked.length; ++i) {
            if (list.indexOf(picked[i]) === -1)
                list.push(picked[i]);
        }
        return list;
    }

    function isPicked(graph) {
        return (cfg_calendarGraphs || []).indexOf(graph) !== -1;
    }

    function setPicked(graph, on) {
        var list = (cfg_calendarGraphs || []).slice();
        var i = list.indexOf(graph);
        if (on && i === -1)
            list.push(graph);
        if (!on && i !== -1)
            list.splice(i, 1);
        cfg_calendarGraphs = list;
    }

    function detect() {
        detectStatus = i18n("Looking for graphs…");
        probe.call("graphs", {}, function (ok, data, error) {
            if (!ok) {
                page.detectStatus = error;
                return;
            }
            page.detectedGraphs = data.graphs;
            page.detectStatus = data.graphs.length > 0 ? ""
                : i18n("The CLI found no DB graphs under ~/logseq/graphs.");
        });
    }

    // Plasma sets the cfg_ values after the page is created.
    Component.onCompleted: {
        probe.call("ping", {}, function (ok, data) {
            if (ok)
                page.regionLocale = data.timeLocale || "";
        });
        Qt.callLater(detect);
    }

    Backend {
        id: probe
        cliPath: page.cfg_cliPath
        appImagePath: page.cfg_appImagePath
        pythonCommand: page.cfg_pythonCommand || "python3"
    }

    Kirigami.FormLayout {
        Item {
            Kirigami.FormData.isSection: true
            Kirigami.FormData.label: i18n("Calendar view")
        }

        QQC2.ComboBox {
            id: todoViewBox
            objectName: "todoViewBox"
            Kirigami.FormData.label: i18n("TODO opens as:")
            textRole: "text"
            valueRole: "value"
            model: [
                { text: i18n("List"), value: "list" },
                { text: i18n("Calendar"), value: "calendar" },
                { text: i18n("The view used last"), value: "last" }
            ]
            Component.onCompleted: currentIndex = Math.max(0, indexOfValue(page.cfg_todoView))
            onActivated: page.cfg_todoView = currentValue
        }

        QQC2.Label {
            Layout.maximumWidth: Kirigami.Units.gridUnit * 22
            wrapMode: Text.Wrap
            opacity: 0.8
            text: i18n("Click the TODO tab again to switch between the list and the calendar.")
        }

        QQC2.ComboBox {
            id: calendarSpanBox
            objectName: "calendarSpanBox"
            Kirigami.FormData.label: i18n("Calendar shows:")
            textRole: "text"
            valueRole: "value"
            model: [
                { text: i18n("One day, hour by hour"), value: "day" },
                { text: i18n("One week, a column per day"), value: "week" },
                { text: i18n("One month"), value: "month" }
            ]
            Component.onCompleted: currentIndex = Math.max(0, indexOfValue(page.cfg_calendarSpan))
            onActivated: page.cfg_calendarSpan = currentValue
        }

        QQC2.ComboBox {
            id: firstDayBox
            objectName: "firstDayBox"
            Kirigami.FormData.label: i18n("Weeks start on:")
            textRole: "text"
            valueRole: "value"
            model: {
                var region = page.dateLocale.firstDayOfWeek;
                var out = [{ text: i18n("Same as the region (%1)", page.dateLocale.dayName(region, Locale.LongFormat)),
                             value: -1 }];
                for (var i = 0; i < 7; ++i) {
                    var day = (region + i) % 7;
                    out.push({ text: page.dateLocale.dayName(day, Locale.LongFormat), value: day });
                }
                return out;
            }
            onModelChanged: currentIndex = Math.max(0, indexOfValue(page.cfg_calendarFirstDay))
            Component.onCompleted: currentIndex = Math.max(0, indexOfValue(page.cfg_calendarFirstDay))
            onActivated: page.cfg_calendarFirstDay = currentValue
        }

        Flow {
            objectName: "weekDayBoxes"
            Kirigami.FormData.label: i18n("Days in the week view:")
            Layout.maximumWidth: Kirigami.Units.gridUnit * 22
            Layout.fillWidth: true
            spacing: Kirigami.Units.smallSpacing

            Repeater {
                model: page.weekOrder
                delegate: QQC2.CheckBox {
                    required property int modelData
                    text: page.dateLocale.dayName(modelData, Locale.ShortFormat)
                    checked: page.dayShown(modelData)
                    // At least one day stays.
                    enabled: !checked || page.cfg_calendarWeekDays.length > 1
                    onToggled: page.setDayShown(modelData, checked)
                    QQC2.ToolTip.text: page.dateLocale.dayName(modelData, Locale.LongFormat)
                    QQC2.ToolTip.visible: hovered
                }
            }
        }

        RowLayout {
            Kirigami.FormData.label: i18n("Hours in the day and week views:")
            spacing: Kirigami.Units.smallSpacing

            QQC2.SpinBox {
                id: dayStartBox
                objectName: "dayStartBox"
                from: 0
                to: Math.min(23, page.cfg_calendarDayEnd)
                value: page.cfg_calendarDayStart
                textFromValue: (value, locale) => page.hourText(value)
                valueFromText: (text, locale) => parseInt(text, 10)
                onValueModified: page.cfg_calendarDayStart = value
                Accessible.name: i18n("From")
            }
            QQC2.Label {
                text: i18nc("between two hours: 08:00 to 18:00", "to")
            }
            QQC2.SpinBox {
                id: dayEndBox
                objectName: "dayEndBox"
                from: page.cfg_calendarDayStart
                to: 23
                value: page.cfg_calendarDayEnd
                textFromValue: (value, locale) => page.hourText(value)
                valueFromText: (text, locale) => parseInt(text, 10)
                onValueModified: page.cfg_calendarDayEnd = value
                Accessible.name: i18n("To")
            }
        }

        QQC2.Label {
            Layout.maximumWidth: Kirigami.Units.gridUnit * 22
            wrapMode: Text.Wrap
            opacity: 0.8
            text: i18n("Both hours are shown: 07:00 to 15:00 runs to the end of the 15:00 hour. A task's time is the time in its title (\"08:30 - 11:30\" covers those hours). Tasks earlier or later than these hours get a band of their own.")
        }

        Item {
            Kirigami.FormData.isSection: true
            Kirigami.FormData.label: i18n("KDE calendar sync (Akonadi)")
        }

        QQC2.CheckBox {
            id: enableBox
            Kirigami.FormData.label: i18n("KDE calendar:")
            text: i18n("Show tasks with a due date in the calendar")
            onToggled: {
                // A sensible start: this widget's own graph.
                if (checked && (page.cfg_calendarGraphs || []).length === 0 && page.cfg_graphName)
                    page.setPicked(page.cfg_graphName, true);
            }
        }

        QQC2.Label {
            Layout.maximumWidth: Kirigami.Units.gridUnit * 22
            wrapMode: Text.Wrap
            opacity: 0.8
            text: i18n("Tasks without a due date are left out. Changes go one way, from Logseq to the calendar: change tasks in Logseq or in this widget.")
        }

        ColumnLayout {
            Kirigami.FormData.label: i18n("Graphs:")
            enabled: enableBox.checked
            spacing: 0

            Repeater {
                model: page.shownGraphs
                delegate: QQC2.CheckBox {
                    required property string modelData
                    text: modelData
                    checked: page.isPicked(modelData)
                    onToggled: page.setPicked(modelData, checked)
                }
            }

            QQC2.Label {
                visible: page.detectStatus.length > 0
                Layout.maximumWidth: Kirigami.Units.gridUnit * 22
                wrapMode: Text.Wrap
                opacity: 0.8
                text: page.detectStatus
            }

            QQC2.Button {
                visible: page.detectStatus.length > 0 && !probe.busy
                text: i18n("Look again")
                icon.name: "view-refresh"
                onClicked: page.detect()
            }
        }

        Kirigami.Separator {
            Kirigami.FormData.isSection: true
        }

        QQC2.Label {
            Kirigami.FormData.label: i18n("Setting up KDE:")
            Layout.maximumWidth: Kirigami.Units.gridUnit * 22
            wrapMode: Text.Wrap
            textFormat: Text.PlainText
            text: i18n("The tasks are written to %1, and KDE needs to be told about it once:\n\n1. In Merkuro Calendar or KOrganizer, add a calendar of the type \"iCal Calendar File\", choose that file, and tick \"Read-only\". Leave \"Monitor file for changes\" on.\n\n2. In the clock's settings, on the Calendar page, turn on \"Calendar Events\" and tick the new calendar.\n\nThis needs KDE's calendar service (Akonadi). If those options are missing, install it with: sudo dnf install kdepim-runtime kdepim-addons merkuro", page.calendarFile)
        }
    }
}
