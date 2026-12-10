import QtQuick

// Keeps the KDE calendar file up to date with tasks that have a due date.
// Like SyncKeeper, it lives in main.qml, which Plasma always creates, so the
// calendar is kept current even if the widget's view was never opened.
Item {
    id: keeper
    visible: false

    required property var backend
    // Several widgets can share the calendar file; each says which graphs it
    // wants under its own name.
    property string instanceId: ""
    property bool syncEnabled: false
    property var graphs: []
    property int intervalMinutes: 5
    property int startDelaySeconds: 20
    property string _lastError: ""

    function update() {
        // Sent even when it's off, so that turning it off takes this widget's
        // graphs out of the file (the helper runs no Logseq command then).
        backend.call("calendar", {
            instance: instanceId,
            enabled: syncEnabled,
            graphs: syncEnabled ? graphs : []
        }, function (ok, data, error) {
            if (ok && data && data.errors) {
                var failed = Object.keys(data.errors);
                if (failed.length > 0) {
                    ok = false;
                    error = i18n("%1: %2", failed.join(", "), data.errors[failed[0]]);
                }
            }
            if (ok) {
                keeper._lastError = "";
                return;
            }
            // Report a failure once, not on every cycle.
            if (error !== keeper._lastError) {
                keeper._lastError = error;
                keeper.backend.notice(i18n("Calendar: %1", error));
            }
        });
    }

    // Settings changed: apply them shortly (once, however many changed).
    onSyncEnabledChanged: soon.restart()
    onGraphsChanged: soon.restart()

    Timer {
        id: soon
        interval: 2000
        onTriggered: keeper.update()
    }

    Timer {
        // Shortly after login, once Plasma has settled.
        interval: keeper.startDelaySeconds * 1000
        running: true
        onTriggered: keeper.update()
    }

    Timer {
        interval: Math.max(1, keeper.intervalMinutes) * 60 * 1000
        repeat: true
        running: keeper.syncEnabled
        onTriggered: keeper.update()
    }

    // A task was changed in the widget (marked done, say).
    Connections {
        target: keeper.backend
        function onChanged() {
            if (keeper.syncEnabled)
                soon.restart();
        }
    }
}
