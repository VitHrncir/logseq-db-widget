import QtQuick
import org.kde.plasma.components as PlasmaComponents3
import org.kde.kirigami as Kirigami

// The dot between a task's status, priority and dates.
PlasmaComponents3.Label {
    verticalAlignment: Text.AlignVCenter
    font: Kirigami.Theme.smallFont
    color: Kirigami.Theme.disabledTextColor
    text: "·"
    Accessible.ignored: true
}
