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
    // The same tasks by date. Clicking the TODO tab again switches between
    // list and calendar. calendarSpan (a setting) picks one month (pick a day
    // to see its tasks), one week (a column per day, hour by hour) or one day
    // (all-day tasks, then hour by hour). A task's hour is the time in its
    // title; it sits on its due date, or its scheduled date if it has none.
    property bool calendarMode: false
    property string calendarSpan: "month"
    property var selectedDay: Logic.startOfDay(new Date())
    property int shownYear: selectedDay.getFullYear()
    property int shownMonth: selectedDay.getMonth()
    readonly property var dateLocale: backend ? backend.dateLocale : Qt.locale()
    readonly property var dayMarks: Logic.dayMarks(filteredTasks, new Date())
    readonly property int firstDayOfWeek: backend ? backend.firstDayOfWeek : dateLocale.firstDayOfWeek
    // Settings: the days in the week view (day numbers, 0 is Sunday) and the
    // hours in the week and day views (both shown: 7 and 15 is 07:00 to the
    // end of the 15:00 hour).
    property string weekDays: "0123456"
    property int dayStart: 8
    property int dayEnd: 18
    readonly property var hours: ({ start: dayStart, end: dayEnd })
    readonly property var weekDaysShown: Logic.shownWeekDays(selectedDay, firstDayOfWeek, weekDays)
    readonly property var hourRange: Logic.hourRange(hours)
    // The days in the day or week view, and their tasks on the hours shown.
    readonly property var timelineDays: calendarSpan === "day" ? [selectedDay] : weekDaysShown
    readonly property var timeline: Logic.timelines(filteredTasks, timelineDays, hours)
    // The views' own switch; the setting follows it.
    signal spanRequested(string span)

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

    // Previous / next: a month, a week or a day.
    function step(direction) {
        if (calendarSpan === "week")
            selectDay(Logic.addDays(selectedDay, 7 * direction));
        else if (calendarSpan === "day")
            selectDay(Logic.addDays(selectedDay, direction));
        else
            showMonth(direction);
    }

    readonly property string periodTitle: {
        if (calendarSpan === "day")
            return selectedDay.toLocaleDateString(dateLocale, Locale.LongFormat);
        if (calendarSpan === "week") {
            var first = weekDaysShown[0], last = weekDaysShown[weekDaysShown.length - 1];
            return i18nc("first and last day of a week", "%1 - %2",
                         first.toLocaleDateString(dateLocale, "d MMM"),
                         last.toLocaleDateString(dateLocale, "d MMM yyyy"));
        }
        return dateLocale.standaloneMonthName(shownMonth, Locale.LongFormat) + " " + shownYear;
    }

    readonly property var listTasks: Logic.listedTasks(filteredTasks, calendarMode ? "calendar" : "list",
                                                       calendarSpan, selectedDay)

    readonly property var visibleTasks: {
        if (!calendarMode || calendarSpan === "month")
            return listTasks;
        var out = [];
        for (var d = 0; d < timelineDays.length; ++d)
            out = out.concat(Logic.tasksOnDay(filteredTasks, timelineDays[d]));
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

    // The month, week or day, in calendar view.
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
                text: todo.calendarSpan === "day" ? i18n("Previous day")
                      : todo.calendarSpan === "week" ? i18n("Previous week") : i18n("Previous month")
                onClicked: todo.step(-1)
                QQC2.ToolTip.text: text
                QQC2.ToolTip.visible: hovered
            }
            PlasmaComponents3.Label {
                objectName: "calendarMonthLabel"
                Layout.fillWidth: true
                horizontalAlignment: Text.AlignHCenter
                font.bold: true
                elide: Text.ElideRight
                text: todo.periodTitle
            }
            PlasmaComponents3.ToolButton {
                icon.name: "go-next"
                display: QQC2.AbstractButton.IconOnly
                text: todo.calendarSpan === "day" ? i18n("Next day")
                      : todo.calendarSpan === "week" ? i18n("Next week") : i18n("Next month")
                onClicked: todo.step(1)
                QQC2.ToolTip.text: text
                QQC2.ToolTip.visible: hovered
            }
            // Day, week or month.
            Repeater {
                model: [
                    { value: "day", icon: "view-calendar-day", text: i18n("One day, hour by hour") },
                    { value: "week", icon: "view-calendar-week", text: i18n("One week, hour by hour") },
                    { value: "month", icon: "view-calendar-month", text: i18n("One month") }
                ]
                delegate: PlasmaComponents3.ToolButton {
                    required property var modelData
                    objectName: "span-" + modelData.value
                    icon.name: modelData.icon
                    display: QQC2.AbstractButton.IconOnly
                    text: modelData.text
                    checkable: true
                    checked: todo.calendarSpan === modelData.value
                    onClicked: {
                        checked = Qt.binding(() => todo.calendarSpan === modelData.value);
                        todo.spanRequested(modelData.value);
                    }
                    QQC2.ToolTip.text: text
                    QQC2.ToolTip.visible: hovered
                }
            }
            PlasmaComponents3.ToolButton {
                text: i18n("Today")
                onClicked: todo.selectDay(new Date())
            }
        }

        MonthGrid {
            objectName: "todoMonthGrid"
            visible: todo.calendarSpan === "month"
            Layout.fillWidth: true
            shownYear: todo.shownYear
            shownMonth: todo.shownMonth
            selectedDate: todo.selectedDay
            dateLocale: todo.dateLocale
            firstDayOfWeek: todo.firstDayOfWeek
            marks: todo.dayMarks
            cellHeight: Kirigami.Units.gridUnit * 1.5
            onDayClicked: date => todo.selectDay(date)
        }

        PlasmaComponents3.Label {
            objectName: "calendarDayLabel"
            visible: todo.calendarSpan === "month"
            Layout.fillWidth: true
            Layout.topMargin: Kirigami.Units.smallSpacing
            font.bold: true
            elide: Text.ElideRight
            text: todo.selectedDay.toLocaleDateString(todo.dateLocale, Locale.LongFormat)
        }
    }

    Item {
        Layout.fillWidth: true
        Layout.fillHeight: true
        // Room for a few tasks even under the month, so nothing is drawn
        // over the calendar when the popup is small.
        Layout.minimumHeight: Kirigami.Units.gridUnit * 5
        clip: true

        PlasmaComponents3.ScrollView {
            anchors.fill: parent
            visible: !todo.calendarMode || todo.calendarSpan === "month"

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
                model: todo.listTasks
                delegate: TaskDelegate {}
            }
        }

        // Calendar day and week: a column per day, hour by hour. A task is a
        // card in its priority's colour covering its time ("08:30 - 11:30"
        // from half past eight to half past eleven; a single time half an
        // hour), side by side where tasks overlap. All-day tasks, and tasks
        // before or after the hours shown, get bands of their own. Clicking
        // a card opens the whole task.
        ColumnLayout {
            id: weekView
            objectName: "weekView"
            anchors.fill: parent
            visible: todo.calendarMode && todo.calendarSpan !== "month"
            spacing: 0

            readonly property real hourWidth: Kirigami.Units.gridUnit * 2.5
            readonly property real hourHeight: Kirigami.Units.gridUnit * 2.5
            readonly property real columnWidth: Math.max(Kirigami.Units.gridUnit * 1.5,
                (weekScroll.availableWidth - hourWidth) / Math.max(1, todo.timelineDays.length))
            readonly property color lineColor: Qt.rgba(Kirigami.Theme.textColor.r, Kirigami.Theme.textColor.g,
                                                       Kirigami.Theme.textColor.b, 0.15)
            // All-day, earlier and later bands only when a day has such tasks.
            readonly property var sections: {
                var out = [];
                if (todo.timeline.allDay)
                    out.push("allDay");
                if (todo.timeline.earlier)
                    out.push("earlier");
                out.push("hours");
                if (todo.timeline.later)
                    out.push("later");
                return out;
            }

            // The days' names (the day view has its date in the title).
            Row {
                Layout.fillWidth: true
                visible: todo.calendarSpan === "week"

                Item {
                    width: weekView.hourWidth
                    height: 1
                }
                Repeater {
                    model: todo.timelineDays
                    delegate: PlasmaComponents3.ToolButton {
                        objectName: "weekDayHeader"
                        required property var modelData
                        readonly property bool isToday: Logic.sameDay(modelData, new Date())
                        width: weekView.columnWidth
                        text: todo.dateLocale.dayName(modelData.getDay(), Locale.ShortFormat) + " " + modelData.getDate()
                        font.bold: isToday
                        font.underline: isToday
                        checked: Logic.sameDay(modelData, todo.selectedDay)
                        onClicked: todo.selectDay(modelData)
                        Accessible.name: modelData.toLocaleDateString(todo.dateLocale, Locale.LongFormat)
                        QQC2.ToolTip.text: Accessible.name
                        QQC2.ToolTip.visible: hovered
                    }
                }
            }

            PlasmaComponents3.ScrollView {
                id: weekScroll
                Layout.fillWidth: true
                Layout.fillHeight: true
                contentWidth: availableWidth

                Item {
                    width: weekScroll.availableWidth
                    implicitHeight: sectionColumn.implicitHeight
                    height: implicitHeight

                    // Today's column, and the lines between days.
                    Repeater {
                        model: todo.timelineDays
                        delegate: Item {
                            required property var modelData
                            required property int index
                            x: weekView.hourWidth + index * weekView.columnWidth
                            width: weekView.columnWidth
                            height: parent.height
                            Rectangle {
                                anchors.fill: parent
                                visible: todo.calendarSpan === "week" && Logic.sameDay(parent.modelData, new Date())
                                color: Kirigami.Theme.highlightColor
                                opacity: 0.08
                            }
                            Rectangle {
                                width: 1
                                height: parent.height
                                color: weekView.lineColor
                            }
                        }
                    }

                    Column {
                        id: sectionColumn
                        width: parent.width

                        Repeater {
                            model: weekView.sections
                            delegate: Loader {
                                id: section
                                required property string modelData
                                width: sectionColumn.width
                                sourceComponent: modelData === "hours" ? hourGrid : band

                                // The hours shown, with each day's timed tasks.
                                Component {
                                    id: hourGrid
                                    Item {
                                        objectName: "hourGrid"
                                        height: todo.hourRange.count * weekView.hourHeight

                                        Repeater {
                                            model: todo.hourRange.count
                                            delegate: Item {
                                                required property int index
                                                y: index * weekView.hourHeight
                                                width: parent.width
                                                height: weekView.hourHeight
                                                Rectangle {
                                                    width: parent.width
                                                    height: 1
                                                    color: weekView.lineColor
                                                }
                                                PlasmaComponents3.Label {
                                                    objectName: "hourLabel"
                                                    y: Kirigami.Units.smallSpacing / 2
                                                    font.pointSize: Kirigami.Theme.smallFont.pointSize
                                                    opacity: 0.7
                                                    text: Logic.hourText(todo.hourRange.start + parent.index)
                                                }
                                            }
                                        }
                                        Repeater {
                                            model: todo.timeline.days
                                            delegate: Item {
                                                required property var modelData
                                                required property int index
                                                x: weekView.hourWidth + index * weekView.columnWidth
                                                width: weekView.columnWidth
                                                height: parent.height

                                                Repeater {
                                                    model: parent.modelData.items
                                                    delegate: TaskCard {
                                                        required property var modelData
                                                        readonly property real laneWidth: (weekView.columnWidth - 4) / modelData.lanes
                                                        task: modelData.task
                                                        maxLines: 1000
                                                        x: 2 + modelData.lane * laneWidth
                                                        width: laneWidth - (modelData.lanes > 1 ? 1 : 0)
                                                        y: modelData.top * weekView.hourHeight + 1
                                                        height: Math.max(Kirigami.Units.gridUnit * 0.9,
                                                                         modelData.height * weekView.hourHeight - 2)
                                                        onExpand: (task, card) => todo.expandTask(task, card)
                                                    }
                                                }
                                            }
                                        }
                                    }
                                }

                                // All-day tasks, or tasks before or after the hours shown.
                                Component {
                                    id: band
                                    Item {
                                        objectName: "timelineBand"
                                        height: Math.max(Kirigami.Units.gridUnit * 1.5,
                                                         bandCells.implicitHeight + Kirigami.Units.smallSpacing)

                                        Rectangle {
                                            width: parent.width
                                            height: 1
                                            color: weekView.lineColor
                                        }
                                        PlasmaComponents3.Label {
                                            objectName: "bandLabel"
                                            width: weekView.hourWidth - Kirigami.Units.smallSpacing
                                            y: Kirigami.Units.smallSpacing / 2
                                            font.pointSize: Kirigami.Theme.smallFont.pointSize
                                            wrapMode: Text.Wrap
                                            opacity: 0.7
                                            text: section.modelData === "allDay" ? i18n("All day")
                                                  : section.modelData === "earlier"
                                                    ? i18nc("tasks before the hours shown", "Earlier")
                                                    : i18nc("tasks after the hours shown", "Later")
                                        }
                                        Row {
                                            id: bandCells
                                            x: weekView.hourWidth
                                            y: Kirigami.Units.smallSpacing / 2
                                            Repeater {
                                                model: todo.timeline.days
                                                delegate: Column {
                                                    required property var modelData
                                                    width: weekView.columnWidth
                                                    // Row skips empty items; this keeps empty days in place.
                                                    height: Math.max(1, implicitHeight)
                                                    leftPadding: 2
                                                    rightPadding: 2
                                                    spacing: 2
                                                    Repeater {
                                                        model: parent.modelData[section.modelData]
                                                        delegate: TaskCard {
                                                            required property var modelData
                                                            task: modelData
                                                            width: weekView.columnWidth - 4
                                                            onExpand: (task, card) => todo.expandTask(task, card)
                                                        }
                                                    }
                                                }
                                            }
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }

        // Calendar month: a short line (the month already takes the space).
        PlasmaComponents3.Label {
            objectName: "dayEmptyLabel"
            anchors.top: parent.top
            anchors.horizontalCenter: parent.horizontalCenter
            anchors.topMargin: Kirigami.Units.smallSpacing
            visible: todo.calendarMode && todo.calendarSpan === "month" && todo.visibleTasks.length === 0
                     && todo.loaded && todo.errorText.length === 0
            opacity: 0.7
            text: i18n("Nothing due this day")
        }

        PlasmaExtras.PlaceholderMessage {
            anchors.centerIn: parent
            width: parent.width - Kirigami.Units.gridUnit * 2
            visible: todo.visibleTasks.length === 0 && (todo.loaded || todo.errorText.length > 0)
                     && (!todo.calendarMode || todo.errorText.length > 0)
            iconName: todo.errorText.length > 0 ? "dialog-error" : "checkmark"
            text: Logic.plain(todo.errorText.length > 0 ? i18n("Couldn't load tasks")
                  : todo.tagFilterTag && todo.filterValue === "open" ? i18n("Nothing left to do in #%1", todo.tagFilterTag.title)
                  : todo.filterValue === "open" && todo.tagFilterId === todo.allTags ? i18n("Nothing left to do")
                  : i18n("No tasks here"))
            explanation: Logic.plain(todo.errorText.length > 0 ? todo.errorText
                  : todo.filterValue === "open" ? i18n("Tasks tagged #Task anywhere in your graph show up here.") : "")
        }

        PlasmaComponents3.BusyIndicator {
            anchors.centerIn: parent
            visible: !todo.loaded && todo.errorText.length === 0 && todo.backend.busy
            running: visible
        }
    }

    // A week view card opened: the whole task, as in the list.
    function expandTask(task, item) {
        expandPopup.taskId = task.id;
        expandPopup.anchorY = item.mapToItem(todo, 0, item.height).y;
        expandPopup.open();
    }

    QQC2.Popup {
        id: expandPopup
        objectName: "taskExpandPopup"
        property var taskId: null
        property real anchorY: 0
        // Looked up again after every refresh, so changes show at once.
        readonly property var task: {
            for (var i = 0; i < todo.tasks.length; ++i) {
                if (todo.tasks[i].id === taskId)
                    return todo.tasks[i];
            }
            return null;
        }
        onTaskChanged: {
            if (task === null && opened)
                close();
        }
        width: Math.min(todo.width, Kirigami.Units.gridUnit * 24)
        x: (todo.width - width) / 2
        y: Math.max(0, Math.min(anchorY, todo.height - height))
        padding: Kirigami.Units.smallSpacing
        margins: 0
        closePolicy: QQC2.Popup.CloseOnEscape | QQC2.Popup.CloseOnPressOutside
        onClosed: taskId = null

        contentItem: Loader {
            active: expandPopup.task !== null
            sourceComponent: TaskDelegate {
                objectName: "expandedTask"
                modelData: expandPopup.task
                index: 0
                listView: list
                width: expandPopup.availableWidth
            }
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
