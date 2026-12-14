import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import org.kde.kcmutils as KCM
import "logic.js" as Logic

KCM.SimpleKCM {
    id: page

    property alias cfg_graphName: graphField.text
    property alias cfg_cliPath: cliField.text
    property alias cfg_appImagePath: appImageField.text
    property alias cfg_pythonCommand: pythonField.text
    property alias cfg_refreshMinutes: refreshSpin.value
    property alias cfg_showCompletedTasks: showClosed.checked
    property alias cfg_backgroundSync: backgroundSyncBox.checked
    property string cfg_dateFormat: "system"
    property string cfg_todoView: "list"
    property string cfg_calendarSpan: "month"
    property alias cfg_customDateFormat: customDateField.text

    // Plasma sets cfg_ values after the page is created, so follow them.
    onCfg_dateFormatChanged: dateFormatBox.currentIndex = Math.max(0, dateFormatBox.indexOfValue(cfg_dateFormat))
    onCfg_todoViewChanged: todoViewBox.currentIndex = Math.max(0, todoViewBox.indexOfValue(cfg_todoView))
    onCfg_calendarSpanChanged: calendarSpanBox.currentIndex = Math.max(0, calendarSpanBox.indexOfValue(cfg_calendarSpan))

    property var detectedGraphs: []
    property string detectStatus: ""

    function detect() {
        detectStatus = i18n("Looking for graphs…");
        probe.call("graphs", {}, function (ok, data, error) {
            if (!ok) {
                page.detectStatus = error;
                page.detectedGraphs = [];
                return;
            }
            page.detectedGraphs = data.graphs;
            page.detectStatus = data.graphs.length > 0
                ? i18np("Found %1 graph.", "Found %1 graphs.", data.graphs.length)
                : i18n("The CLI found no DB graphs under ~/logseq/graphs.");
        });
    }

    // Uses the CLI and Python settings as currently typed, before applying.
    Backend {
        id: probe
        cliPath: cliField.text
        appImagePath: appImageField.text
        pythonCommand: pythonField.text || "python3"
    }

    Kirigami.FormLayout {
        RowLayout {
            Kirigami.FormData.label: i18n("Graph:")

            QQC2.TextField {
                id: graphField
                Layout.fillWidth: true
                placeholderText: i18n("CLI's current graph")
            }
            QQC2.Button {
                text: i18n("Detect")
                icon.name: "search"
                enabled: !probe.busy
                onClicked: page.detect()
            }
        }

        QQC2.ComboBox {
            visible: page.detectedGraphs.length > 0
            model: page.detectedGraphs
            displayText: i18n("Choose a detected graph…")
            onActivated: graphField.text = currentText
        }

        QQC2.Label {
            visible: page.detectStatus.length > 0
            Layout.maximumWidth: Kirigami.Units.gridUnit * 22
            wrapMode: Text.Wrap
            text: page.detectStatus
            opacity: 0.8
        }

        Kirigami.Separator {
            Kirigami.FormData.isSection: true
        }

        QQC2.TextField {
            id: appImageField
            Kirigami.FormData.label: i18n("Logseq AppImage:")
            Layout.fillWidth: true
            placeholderText: i18n("Automatic")
        }

        QQC2.Label {
            Layout.maximumWidth: Kirigami.Units.gridUnit * 22
            wrapMode: Text.Wrap
            opacity: 0.8
            text: i18n("Found automatically from the launcher Logseq installs in ~/.local/bin, or in ~/AppImages, ~/Applications and ~/Downloads. The widget unpacks one copy per Logseq version into ~/.cache/logseq-db-widget.")
        }

        QQC2.TextField {
            id: cliField
            Kirigami.FormData.label: i18n("Other logseq CLI:")
            Layout.fillWidth: true
            placeholderText: i18n("Only for non-AppImage installs")
        }

        QQC2.TextField {
            id: pythonField
            Kirigami.FormData.label: i18n("Python command:")
            Layout.fillWidth: true
            placeholderText: "python3"
        }

        Kirigami.Separator {
            Kirigami.FormData.isSection: true
        }

        QQC2.SpinBox {
            id: refreshSpin
            Kirigami.FormData.label: i18n("Refresh every:")
            from: 1
            to: 120
            textFromValue: (value, locale) => i18np("%1 minute", "%1 minutes", value)
            valueFromText: (text, locale) => parseInt(text) || 5
        }

        QQC2.CheckBox {
            id: backgroundSyncBox
            Kirigami.FormData.label: i18n("Logseq Sync:")
            text: i18n("Keep syncing while Logseq Desktop is closed")
        }

        QQC2.Label {
            Layout.maximumWidth: Kirigami.Units.gridUnit * 22
            wrapMode: Text.Wrap
            opacity: 0.8
            text: backgroundSyncBox.checked
                  ? i18n("Changes from your other devices appear here even when Logseq is closed. It uses Logseq Desktop's sign-in (see the README). Trade-off: Logseq's database process then stays running, and it accepts unauthenticated connections from this computer.")
                  : i18n("When Logseq Desktop is closed, the widget stops its own database process shortly after you stop using it. Changes from other devices arrive the next time you open Logseq.")
        }

        QQC2.CheckBox {
            id: showClosed
            Kirigami.FormData.label: i18n("TODO list:")
            text: i18n("Show completed and canceled tasks by default")
        }

        QQC2.ComboBox {
            id: todoViewBox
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
            Kirigami.FormData.label: i18n("Calendar shows:")
            textRole: "text"
            valueRole: "value"
            model: [
                { text: i18n("One day, hour by hour"), value: "day" },
                { text: i18n("One week, day by day"), value: "week" },
                { text: i18n("One month"), value: "month" }
            ]
            Component.onCompleted: currentIndex = Math.max(0, indexOfValue(page.cfg_calendarSpan))
            onActivated: page.cfg_calendarSpan = currentValue
        }

        QQC2.ComboBox {
            id: dateFormatBox
            Kirigami.FormData.label: i18n("Due dates:")
            textRole: "text"
            valueRole: "value"
            model: Logic.dateFormatOptions(i18n("Like the system (Region & Language settings)"),
                                           i18n("Custom pattern"))
            Component.onCompleted: currentIndex = Math.max(0, indexOfValue(page.cfg_dateFormat))
            onActivated: page.cfg_dateFormat = currentValue
        }

        QQC2.TextField {
            id: customDateField
            visible: dateFormatBox.currentValue === "custom"
            placeholderText: "d. M. yyyy"
        }

        QQC2.Label {
            visible: customDateField.visible
            Layout.fillWidth: true
            Layout.maximumWidth: Kirigami.Units.gridUnit * 22
            wrapMode: Text.WordWrap
            font: Kirigami.Theme.smallFont
            opacity: 0.8
            textFormat: Text.PlainText
            text: i18n("Looks like: %1. Use d or dd for the day, M, MM, MMM or MMMM for the month, yy or yyyy for the year, and ddd or dddd for the weekday.",
                       Qt.formatDate(new Date(2026, 10, 18), Logic.datePattern("custom", customDateField.text)))
        }
    }
}
