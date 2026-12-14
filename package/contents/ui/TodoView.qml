import QtQuick
import QtQml.Models
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.plasma.components as PlasmaComponents3
import org.kde.plasma.extras as PlasmaExtras
import org.kde.kirigami as Kirigami
import "logic.js" as Logic

ColumnLayout {
    id: todo
    objectName: "todoView"

    required property var backend
    // Where new tasks go; "" means today's journal.
    property string targetPage: ""
    property bool showClosedByDefault: false

    property var tasks: []
    property var statuses: []
    property var priorities: []
    property bool loaded: false
    property string errorText: ""
    property bool stale: true
    // "open", "all", or a status choice's value (its id, or ident for built-ins).
    property var filterValue: showClosedByDefault ? "all" : "open"

    // Tag filter: a tag's id, ALL_TAGS or NO_TAG.
    readonly property int allTags: -1
    readonly property int noTag: -2
    property int tagFilterId: allTags
    property var tagSummary: []
    readonly property var tagFilterTag: {
        for (var i = 0; i < tagSummary.length; ++i) {
            if (tagSummary[i].id === tagFilterId)
                return tagSummary[i];
        }
        return null;
    }

    function setTagFilter(id) {
        tagFilterId = id;
    }

    function matchesTag(task) {
        if (tagFilterId === allTags)
            return true;
        var tags = task.tags || [];
        if (tagFilterId === noTag)
            return tags.length === 0;
        for (var i = 0; i < tags.length; ++i) {
            if (tags[i].id === tagFilterId)
                return true;
        }
        return false;
    }

    onTagFilterIdChanged: tagBox.currentIndex = Math.max(0, tagBox.indexOfValue(tagFilterId))
    onFilterValueChanged: filterBox.currentIndex = Math.max(0, filterBox.indexOfValue(filterValue))

    signal linkActivated(string link)

    spacing: Kirigami.Units.smallSpacing

    // The tasks the status and tag filters let through.
    readonly property var filteredTasks: {
        var out = [];
        for (var i = 0; i < tasks.length; ++i) {
            var t = tasks[i];
            var statusOk = filterValue === "open" ? !Logic.isClosed(t.status)
                    : filterValue === "all" ? true
                    : t.statusId === filterValue || t.status === filterValue;
            if (statusOk && matchesTag(t))
                out.push(t);
        }
        return out;
    }

    // ---- Calendar view --------------------------------------------------------
    // The same tasks on a month: clicking a day lists the tasks due that day
    // (or scheduled for it, if they have no due date). Clicking the TODO tab
    // again switches between list and calendar.
    property bool calendarMode: false
    property var selectedDay: Logic.startOfDay(new Date())
    property int shownYear: selectedDay.getFullYear()
    property int shownMonth: selectedDay.getMonth()
    readonly property var dayMarks: Logic.dayMarks(filteredTasks, new Date())

    function selectDay(date) {
        selectedDay = Logic.startOfDay(date);
        shownYear = selectedDay.getFullYear();
        shownMonth = selectedDay.getMonth();
    }

    function showMonth(offset) {
        var first = new Date(shownYear, shownMonth + offset, 1);
        shownYear = first.getFullYear();
        shownMonth = first.getMonth();
    }

    readonly property var visibleTasks: {
        if (!calendarMode)
            return filteredTasks;
        var out = [];
        for (var i = 0; i < filteredTasks.length; ++i) {
            if (Logic.sameDay(Logic.taskDay(filteredTasks[i]), selectedDay))
                out.push(filteredTasks[i]);
        }
        // All-day tasks first, then by the time in their title.
        out.sort(function (a, b) {
            return Logic.timeOrder(a.title) - Logic.timeOrder(b.title);
        });
        return out;
    }

    readonly property var filterModel: {
        var model = [
            { text: i18n("Open tasks"), value: "open" },
            { text: i18n("All tasks"), value: "all" }
        ];
        for (var i = 0; i < statuses.length; ++i)
            model.push({ text: Logic.plain(statuses[i].title), value: statuses[i].value });
        return model;
    }

    readonly property var tagModel: {
        var model = [
            { text: i18n("All tags"), value: allTags },
            { text: i18n("No tag"), value: noTag }
        ];
        for (var i = 0; i < tagSummary.length; ++i) {
            var t = tagSummary[i];
            model.push({ text: Logic.plain(i18nc("tag name and number of open tasks", "#%1 (%2)", t.title, t.open)), value: t.id });
        }
        return model;
    }

    function refresh() {
        stale = false;
        backend.call("tasks", { includeClosed: true }, function (ok, data, error) {
            if (!ok) {
                todo.errorText = error || "";
                return;
            }
            todo.errorText = "";
            // Choices come with every refresh, so ones you add appear here.
            // If Logseq couldn't list them this time, the helper sends only
            // the built-in ones: keep the full lists from before instead.
            var complete = data.choicesComplete !== false;
            if (complete || todo.statuses.length === 0)
                todo.statuses = data.statuses || [];
            if (complete || todo.priorities.length === 0)
                todo.priorities = data.priorities || [];
            todo.tagSummary = data.tags || [];
            // A remembered tag that no longer exists falls back to all tags.
            if (todo.tagFilterId >= 0 && todo.tagFilterTag === null)
                todo.tagFilterId = todo.allTags;
            todo.tasks = data.tasks;
            todo.loaded = true;
        });
    }

    // The KDE calendar is on for this graph: the date pickers offer a time
    // (written into the task's title). Off: no time, and titles stay as typed.
    property bool showTimes: false

    // The new task's priority (a choice from todo.priorities), or null.
    property var newPriority: null

    function addTask() {
        var text = newTask.text.trim();
        if (text.length === 0)
            return;
        var params = { text: text, page: targetPage };
        // With a tag filter active, new tasks get that tag (unless the text
        // already has it).
        if (tagFilterTag && !Logic.textHasTag(text, tagFilterTag.title))
            params.tags = [tagFilterTag.title];
        if (newPriority !== null)
            params.priority = newPriority.value;
        if (datePicker.selectedDate !== null)
            params[datePicker.kind] = datePicker.selectedDate.getTime();
        else if (calendarMode)
            params.deadline = selectedDay.getTime();  // due on the day you're looking at
        // A picked time goes into the title, where the KDE calendar reads it.
        var span = datePicker.selectedDate !== null ? datePicker.timeSpan : null;
        if (span !== null)
            params.text = Logic.withTime(params.text, span.start, span.end);
        backend.call("taskAdd", params, function (ok) {
            if (ok) {
                newTask.text = "";
                todo.newPriority = null;
                datePicker.selectedDate = null;
                datePicker.allDay = true;
                datePicker.startTime = "";
                datePicker.endTime = "";
            }
        });
    }

    // Adds a tag to the new task's text, where it works like a typed one.
    function insertTag(title) {
        var text = newTask.text;
        if (!Logic.textHasTag(text, title)) {
            var gap = text.length === 0 || /\s$/.test(text) ? "" : " ";
            newTask.text = text + gap + Logic.tagMarkup(title) + " ";
        }
        newTask.forceActiveFocus();
        newTask.cursorPosition = newTask.text.length;
    }

    // Quick add: the task, then its date, priority and tags, then add.
    RowLayout {
        Layout.fillWidth: true
        spacing: 0

        PlasmaComponents3.TextField {
            id: newTask
            objectName: "newTask"
            Layout.fillWidth: true
            Layout.rightMargin: Kirigami.Units.smallSpacing
            clearButtonShown: true
            placeholderText: Logic.plain(todo.calendarMode && datePicker.selectedDate === null
                             ? i18n("New task due %1…", todo.backend.formatDate(todo.selectedDay.getTime()))
                             : todo.tagFilterTag
                             ? (todo.targetPage.length > 0
                                ? i18n("New #%1 task on %2…", todo.tagFilterTag.title, todo.targetPage)
                                : i18n("New #%1 task in today's journal…", todo.tagFilterTag.title))
                             : (todo.targetPage.length > 0
                                ? i18n("New task on %1…", todo.targetPage)
                                : i18n("New task in today's journal…")))
            onAccepted: todo.addTask()
        }

        PlasmaComponents3.ToolButton {
            id: dateButton
            objectName: "dateButton"
            icon.name: "view-calendar"
            readonly property bool hasDate: datePicker.selectedDate !== null
            display: hasDate ? QQC2.AbstractButton.TextBesideIcon : QQC2.AbstractButton.IconOnly
            readonly property string dateText: hasDate ? todo.backend.formatDate(datePicker.selectedDate.getTime()) : ""
            text: !hasDate ? i18n("Set a date")
                  : datePicker.kind === "scheduled" ? i18n("Scheduled %1", dateText)
                  : datePicker.timeSpan !== null
                    ? i18n("Due %1, %2", dateText, Logic.formatSpan(datePicker.timeSpan.start, datePicker.timeSpan.end))
                  : i18n("Due %1", dateText)
            checked: hasDate
            onClicked: datePicker.open()
            QQC2.ToolTip.text: hasDate ? text : i18n("Set a due or scheduled date")
            QQC2.ToolTip.visible: hovered

            DatePickerPopup {
                id: datePicker
                backend: todo.backend
                showTimes: todo.showTimes
                y: parent.height
                x: Math.min(0, todo.width - width - dateButton.mapToItem(todo, 0, 0).x)
            }
        }

        PlasmaComponents3.ToolButton {
            id: priorityButton
            objectName: "priorityButton"
            text: todo.newPriority !== null
                  ? Logic.plain(i18nc("priority button with a priority chosen", "! %1", todo.newPriority.title))
                  : "!"
            font.bold: true
            checked: todo.newPriority !== null
            onClicked: newPriorityMenu.popup(priorityButton, 0, priorityButton.height)
            Accessible.name: i18n("Priority")
            QQC2.ToolTip.text: i18n("Priority")
            QQC2.ToolTip.visible: hovered
        }

        PlasmaComponents3.ToolButton {
            id: tagButton
            objectName: "tagButton"
            text: "#"
            font.bold: true
            onClicked: tagPicker.open()
            Accessible.name: i18n("Add a tag")
            QQC2.ToolTip.text: i18n("Add a tag")
            QQC2.ToolTip.visible: hovered

            TagPickerPopup {
                id: tagPicker
                tags: todo.tagSummary
                currentTagId: todo.tagFilterId
                y: parent.height
                x: Math.min(0, todo.width - width - tagButton.mapToItem(todo, 0, 0).x)
                onPicked: title => todo.insertTag(title)
            }
        }

        PlasmaComponents3.ToolButton {
            objectName: "addButton"
            icon.name: "list-add"
            display: QQC2.AbstractButton.IconOnly
            text: i18n("Add task")
            enabled: newTask.text.trim().length > 0
            onClicked: todo.addTask()
            QQC2.ToolTip.text: text
            QQC2.ToolTip.visible: hovered
        }
    }

    RowLayout {
        Layout.fillWidth: true

        PlasmaComponents3.ComboBox {
            id: filterBox
            Layout.fillWidth: true
            textRole: "text"
            valueRole: "value"
            model: todo.filterModel
            onActivated: todo.filterValue = currentValue
            // The model is rebuilt when statuses load; keep the selection.
            onModelChanged: currentIndex = Math.max(0, indexOfValue(todo.filterValue))
            Component.onCompleted: currentIndex = Math.max(0, indexOfValue(todo.filterValue))
        }

        PlasmaComponents3.ComboBox {
            id: tagBox
            objectName: "tagBox"
            Layout.fillWidth: true
            textRole: "text"
            valueRole: "value"
            model: todo.tagModel
            onActivated: todo.tagFilterId = currentValue
            onModelChanged: currentIndex = Math.max(0, indexOfValue(todo.tagFilterId))
            Component.onCompleted: currentIndex = Math.max(0, indexOfValue(todo.tagFilterId))
        }

        PlasmaComponents3.Label {
            text: i18np("%1 task", "%1 tasks", todo.visibleTasks.length)
            opacity: 0.7
        }
    }

    // The month, in calendar view.
    ColumnLayout {
        objectName: "todoCalendar"
        visible: todo.calendarMode
        Layout.fillWidth: true
        spacing: 0

        RowLayout {
            Layout.fillWidth: true

            PlasmaComponents3.ToolButton {
                icon.name: "go-previous"
                display: QQC2.AbstractButton.IconOnly
                text: i18n("Previous month")
                onClicked: todo.showMonth(-1)
                QQC2.ToolTip.text: text
                QQC2.ToolTip.visible: hovered
            }
            PlasmaComponents3.Label {
                objectName: "calendarMonthLabel"
                Layout.fillWidth: true
                horizontalAlignment: Text.AlignHCenter
                font.bold: true
                text: (todo.backend ? todo.backend.dateLocale : Qt.locale()).standaloneMonthName(todo.shownMonth, Locale.LongFormat) + " " + todo.shownYear
            }
            PlasmaComponents3.ToolButton {
                icon.name: "go-next"
                display: QQC2.AbstractButton.IconOnly
                text: i18n("Next month")
                onClicked: todo.showMonth(1)
                QQC2.ToolTip.text: text
                QQC2.ToolTip.visible: hovered
            }
            PlasmaComponents3.ToolButton {
                text: i18n("Today")
                onClicked: todo.selectDay(new Date())
            }
        }

        MonthGrid {
            objectName: "todoMonthGrid"
            Layout.fillWidth: true
            shownYear: todo.shownYear
            shownMonth: todo.shownMonth
            selectedDate: todo.selectedDay
            dateLocale: (todo.backend ? todo.backend.dateLocale : Qt.locale())
            marks: todo.dayMarks
            cellHeight: Kirigami.Units.gridUnit * 1.8
            onDayClicked: date => todo.selectDay(date)
        }

        PlasmaComponents3.Label {
            objectName: "calendarDayLabel"
            Layout.fillWidth: true
            Layout.topMargin: Kirigami.Units.smallSpacing
            font.bold: true
            elide: Text.ElideRight
            text: todo.selectedDay.toLocaleDateString((todo.backend ? todo.backend.dateLocale : Qt.locale()), Locale.LongFormat)
        }
    }

    Item {
        Layout.fillWidth: true
        Layout.fillHeight: true

        PlasmaComponents3.ScrollView {
            anchors.fill: parent

            ListView {
                id: list
                property var backend: todo.backend
                signal linkActivated(string link)
                onLinkActivated: link => todo.linkActivated(link)

                function openStatusMenu(task) {
                    statusMenu.task = task;
                    statusMenu.popup();
                }
                function setTagFilter(id) {
                    todo.setTagFilter(id);
                }
                function openPriorityMenu(task) {
                    priorityMenu.task = task;
                    priorityMenu.popup();
                }
                // Opens the date picker under the clicked due date.
                function openDueDatePicker(task, item) {
                    var pos = item.mapToItem(todo, 0, item.height);
                    dueDatePicker.task = task;
                    dueDatePicker.selectedDate = typeof task.deadline === "number"
                                                 ? new Date(task.deadline) : null;
                    dueDatePicker.setTimeFrom(task.title);
                    dueDatePicker.x = pos.x;
                    dueDatePicker.y = pos.y;
                    dueDatePicker.open();
                }

                clip: true
                boundsBehavior: Flickable.StopAtBounds
                model: todo.visibleTasks
                delegate: TaskDelegate {}
            }
        }

        PlasmaExtras.PlaceholderMessage {
            anchors.centerIn: parent
            width: parent.width - Kirigami.Units.gridUnit * 2
            visible: todo.visibleTasks.length === 0 && (todo.loaded || todo.errorText.length > 0)
            iconName: todo.errorText.length > 0 ? "dialog-error" : "checkmark"
            text: Logic.plain(todo.errorText.length > 0 ? i18n("Couldn't load tasks")
                  : todo.calendarMode ? i18n("Nothing due this day")
                  : todo.tagFilterTag && todo.filterValue === "open" ? i18n("Nothing left to do in #%1", todo.tagFilterTag.title)
                  : todo.filterValue === "open" && todo.tagFilterId === todo.allTags ? i18n("Nothing left to do")
                  : i18n("No tasks here"))
            explanation: Logic.plain(todo.errorText.length > 0 ? todo.errorText
                  : todo.calendarMode ? i18n("Tasks show on their due date, or on their scheduled date if they have no due date.")
                  : todo.filterValue === "open" ? i18n("Tasks tagged #Task anywhere in your graph show up here.") : "")
        }

        PlasmaComponents3.BusyIndicator {
            anchors.centerIn: parent
            visible: !todo.loaded && todo.errorText.length === 0 && todo.backend.busy
            running: visible
        }
    }

    PlasmaComponents3.Menu {
        id: statusMenu
        property var task: null

        Instantiator {
            model: todo.statuses
            delegate: PlasmaComponents3.MenuItem {
                required property var modelData
                text: Logic.plain(modelData.title)
                checkable: true
                checked: statusMenu.task !== null
                         && Logic.sameChoice(statusMenu.task.statusId, statusMenu.task.status, modelData)
                onTriggered: todo.backend.call("taskSet", { id: statusMenu.task.id, status: modelData.value })
            }
            onObjectAdded: (index, object) => statusMenu.insertItem(index, object)
            onObjectRemoved: (index, object) => statusMenu.removeItem(object)
        }
    }

    PlasmaComponents3.Menu {
        id: newPriorityMenu

        Instantiator {
            model: todo.priorities
            delegate: PlasmaComponents3.MenuItem {
                required property var modelData
                text: Logic.plain(modelData.title)
                checkable: true
                checked: todo.newPriority !== null && todo.newPriority.value === modelData.value
                onTriggered: todo.newPriority = modelData
            }
            onObjectAdded: (index, object) => newPriorityMenu.insertItem(index, object)
            onObjectRemoved: (index, object) => newPriorityMenu.removeItem(object)
        }

        PlasmaComponents3.MenuSeparator {}
        PlasmaComponents3.MenuItem {
            text: i18n("No priority")
            checkable: true
            checked: todo.newPriority === null
            onTriggered: todo.newPriority = null
        }
    }

    // Changing a task's due date. "No date" removes it.
    DatePickerPopup {
        id: dueDatePicker
        objectName: "dueDatePicker"
        property var task: null
        backend: todo.backend
        showKind: false
        showTimes: todo.showTimes
        onPicked: (date, time) => {
            if (task === null)
                return;
            var params = { id: task.id, deadline: date === null ? null : date.getTime() };
            // With the KDE calendar on, the picked time (or all day) goes into
            // the title. Removing the date leaves the title alone.
            if (showTimes && date !== null)
                params.time = time;
            todo.backend.call("taskSet", params);
        }
    }

    PlasmaComponents3.Menu {
        id: priorityMenu
        property var task: null

        function setPriority(value) {
            todo.backend.call("taskSet", { id: task.id, priority: value });
        }

        Instantiator {
            model: todo.priorities
            delegate: PlasmaComponents3.MenuItem {
                required property var modelData
                text: Logic.plain(modelData.title)
                checkable: true
                checked: priorityMenu.task !== null
                         && Logic.sameChoice(priorityMenu.task.priorityId, priorityMenu.task.priority, modelData)
                onTriggered: priorityMenu.setPriority(modelData.value)
            }
            onObjectAdded: (index, object) => priorityMenu.insertItem(index, object)
            onObjectRemoved: (index, object) => priorityMenu.removeItem(object)
        }

        PlasmaComponents3.MenuSeparator {}
        PlasmaComponents3.MenuItem {
            text: i18n("No priority")
            checkable: true
            checked: priorityMenu.task !== null && !priorityMenu.task.priority
                     && (priorityMenu.task.priorityId === null || priorityMenu.task.priorityId === undefined)
            onTriggered: priorityMenu.setPriority("")
        }
    }
}
