import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import org.kde.kcmutils as KCM

KCM.SimpleKCM {
    id: page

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
    Component.onCompleted: Qt.callLater(detect)

    Backend {
        id: probe
        cliPath: page.cfg_cliPath
        appImagePath: page.cfg_appImagePath
        pythonCommand: page.cfg_pythonCommand || "python3"
    }

    Kirigami.FormLayout {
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
