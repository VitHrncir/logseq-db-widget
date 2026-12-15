#!/usr/bin/env python3
"""
Headless integration test for the widget's QML.

Loads the real FullRepresentation.qml (and everything it uses) in a Qt Quick
engine with stand-in KDE modules from ./stubs. The stand-in DataSource really
runs commands through bash like Plasma's executable engine, so the full path is
exercised: QML -> Backend.qml -> logseq_helper.py -> fake `logseq` CLI.

Any QML warning or error coming from the widget's own files fails the test.

Run:  QT_QPA_PLATFORM=offscreen python3 tests/qml/run_ui_test.py
Needs: pip install PySide6-Essentials
"""
import json
import os
import urllib.parse
import stat
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "Basic")

from PySide6.QtCore import (QObject, QProcess, QUrl, QTimer, Signal, Slot, Property, QDate, QDateTime, QTime,
                            QMetaObject, Q_ARG, Q_RETURN_ARG, qInstallMessageHandler, QtMsgType)
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine, qmlRegisterType, QJSValue
from PySide6.QtQuick import QQuickWindow

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
UI_DIR = os.path.join(ROOT, "package", "contents", "ui")
sys.path.insert(0, os.path.join(ROOT, "tests"))
from test_helper import FAKE_CLI  # noqa: E402


class DataSource(QObject):
    """Minimal stand-in for Plasma5Support's executable DataSource."""
    engine_available = True  # tests flip this to simulate a missing engine
    history = []             # every command string Plasma would be asked to run
    newData = Signal(str, "QVariantMap")
    engineChanged = Signal()
    connectedSourcesChanged = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._engine = ""
        self._sources = []
        self._procs = {}
        self._done = []

    def _get_engine(self):
        return self._engine

    def _set_engine(self, value):
        self._engine = value
        self.engineChanged.emit()

    engine = Property(str, _get_engine, _set_engine, notify=engineChanged)

    def _get_sources(self):
        return self._sources

    def _set_sources(self, value):
        self._sources = list(value)
        self.connectedSourcesChanged.emit()

    connectedSources = Property("QVariantList", _get_sources, _set_sources,
                                notify=connectedSourcesChanged)

    def _get_valid(self):
        return DataSource.engine_available and self._engine == "executable"

    valid = Property(bool, _get_valid, constant=True)

    @Slot(str)
    def connectSource(self, source):
        DataSource.history.append(source)
        proc = QProcess(self)
        self._procs[source] = proc

        def done(code, _status, source=source, proc=proc):
            out = bytes(proc.readAllStandardOutput()).decode()
            err = bytes(proc.readAllStandardError()).decode()
            self.newData.emit(source, {"stdout": out, "stderr": err, "exit code": code})
            self._done.append(proc)  # keep alive; Plasma owns these in the real thing

        proc.finished.connect(done)
        proc.start("bash", ["-c", source])

    @Slot(str)
    def disconnectSource(self, source):
        self._procs.pop(source, None)


class Localizer(QObject):
    """Stand-in for KLocalizedContext: i18n()/i18np() with %1 substitution."""

    @staticmethod
    def _fill(text, args):
        for i, a in enumerate(args, 1):
            text = text.replace("%%%d" % i, str(a))
        return text

    @Slot(str, result=str)
    @Slot(str, "QVariant", result=str)
    @Slot(str, "QVariant", "QVariant", result=str)
    def i18n(self, text, *args):
        return self._fill(text, args)

    @Slot(str, str, result=str)
    @Slot(str, str, "QVariant", result=str)
    @Slot(str, str, "QVariant", "QVariant", result=str)
    def i18nc(self, context, text, *args):
        return self._fill(text, args)

    @Slot(str, str, "QVariant", result=str)
    def i18np(self, singular, plural, n):
        return self._fill(singular if n == 1 else plural, [n])


HARNESS = """
import QtQuick
import QtQuick.Window
import org.kde.plasma.plasmoid
import "%s" as UI

Window {
    width: 480; height: 720; visible: true
    QtObject { id: fakeItem; property bool expanded: true; property string detectedGraph: "" }
    UI.Backend {
        id: logseqBackend; objectName: "backend"; cliPath: harnessCli
        graph: Plasmoid.configuration.graphName || fakeItem.detectedGraph   // as in main.qml
        firstDaySetting: Plasmoid.configuration.calendarFirstDay
    }
    UI.FullRepresentation { objectName: "full"; anchors.fill: parent; backend: logseqBackend; plasmoidItem: fakeItem }
    QtObject { objectName: "plasmoidConfig"; property QtObject config: Plasmoid.configuration }
    UI.SyncKeeper { objectName: "keeper"; backend: logseqBackend; active: false; startDelaySeconds: 1 }
    UI.CalendarKeeper { objectName: "calendarKeeper"; backend: logseqBackend; instanceId: "ui-test"; startDelaySeconds: 3600 }
}
"""


class Runner:
    def __init__(self):
        self.app = QGuiApplication(sys.argv)
        self.problems = []
        self.tmp = tempfile.mkdtemp()
        self.log = os.path.join(self.tmp, "cli.log")
        open(self.log, "w").close()
        cli = os.path.join(self.tmp, "logseq")
        with open(cli, "w") as f:
            f.write(FAKE_CLI)
        os.chmod(cli, os.stat(cli).st_mode | stat.S_IEXEC)
        os.environ["FAKE_LOG"] = self.log
        os.environ["LOGSEQ_WIDGET_PROC"] = tempfile.mkdtemp()  # no Logseq Desktop "running"
        os.environ["LOGSEQ_WIDGET_GRAPHS"] = tempfile.mkdtemp()  # no real graph folders
        os.environ["XDG_CACHE_HOME"] = tempfile.mkdtemp()  # nor the real widget's cache
        os.environ["XDG_DATA_HOME"] = tempfile.mkdtemp()  # nor the real calendar file
        os.environ["FAKE_MODE"] = "normal"

        qInstallMessageHandler(self.on_message)
        qmlRegisterType(DataSource, "org.kde.plasma.plasma5support", 1, 0, "DataSource")

        self.engine = QQmlApplicationEngine()
        self.engine.addImportPath(os.path.join(HERE, "stubs"))
        self.localizer = Localizer()
        self.engine.rootContext().setContextObject(self.localizer)
        self.engine.rootContext().setContextProperty("harnessCli", cli)

        harness = os.path.join(self.tmp, "Harness.qml")
        with open(harness, "w") as f:
            f.write(HARNESS % QUrl.fromLocalFile(UI_DIR).toString())
        self.engine.load(QUrl.fromLocalFile(harness))
        if not self.engine.rootObjects():
            raise SystemExit("Harness failed to load:\n" + "\n".join(self.problems))
        self.root = self.engine.rootObjects()[0]
        self.backend = self.root.findChild(QObject, "backend")

    def on_message(self, mode, context, message):
        if message.startswith("Logseq widget"):
            return  # the widget's own diagnostics, written on purpose
        text = "%s (%s:%s)" % (message, context.file, context.line)
        if mode in (QtMsgType.QtWarningMsg, QtMsgType.QtCriticalMsg, QtMsgType.QtFatalMsg):
            if "package/contents/ui" in (context.file or "") or "package/contents/ui" in message:
                self.problems.append(text)
            elif "Harness.qml" in (context.file or ""):
                self.problems.append(text)

    def find(self, name):
        obj = self.root.findChild(QObject, name)
        assert obj is not None, "object %r not found" % name
        return obj

    def wait_idle(self, timeout=20):
        """Pump the event loop until the backend queue is empty and stays empty."""
        deadline = time.time() + timeout
        quiet_since = None
        while time.time() < deadline:
            self.app.processEvents()
            if self.backend.property("pendingCount") == 0:
                quiet_since = quiet_since or time.time()
                if time.time() - quiet_since > 0.4:
                    return
            else:
                quiet_since = None
            time.sleep(0.01)
        raise AssertionError("backend did not go idle")

    def shot(self, name):
        out = os.environ.get("SHOT_DIR")
        if out:
            for _ in range(10):
                self.app.processEvents()
                time.sleep(0.02)
            QQuickWindow.grabWindow(self.root).save(os.path.join(out, name + ".png"))

    def fresh_log(self):
        """Empty the CLI call log and the fake CLI's state (tags, stopped processes)."""
        open(self.log, "w").close()
        for suffix in (".tags", ".stopped", ".stopped-sync", ".synced", ".started"):
            if os.path.exists(self.log + suffix):
                os.remove(self.log + suffix)

    def raw_calls(self):
        """CLI invocations, with --flag=value expanded to --flag value."""
        with open(self.log) as f:
            return [json.loads(line)["norm"] for line in f if line.strip()]

    def calls(self):
        """CLI invocations with the global --output/--graph flags removed."""
        out = []
        with open(self.log) as f:
            for line in f:
                if not line.strip():
                    continue
                args, rest, i = json.loads(line)["norm"], [], 0
                while i < len(args):
                    if args[i] in ("--output", "--graph", "--timeout-ms", "--root-dir", "--config"):
                        i += 2
                        continue
                    rest.append(args[i])
                    i += 1
                out.append(rest)
        return out

    def invoke(self, obj, method, *args):
        QMetaObject.invokeMethod(obj, method, *[Q_ARG("QVariant", a) for a in args])


def prop(obj, name):
    value = obj.property(name)
    return value.toVariant() if isinstance(value, QJSValue) else value


def main():
    r = Runner()
    checks = []

    def check(name, cond, detail=""):
        checks.append((name, bool(cond), detail))

    # 1. Startup: journal loads, graph name gets detected.
    r.wait_idle()
    journal = r.find("journalView")
    blocks = prop(journal, "blocks")
    check("journal loads blocks", len(blocks) == 2, blocks)
    check("journal title", journal.property("title") == "Oct 7th, 2026", journal.property("title"))
    check("journal open-in-Logseq url uses detected graph",
          journal.property("openUrl") == "logseq://graph/work?page=Oct%207th%2C%202026",
          journal.property("openUrl"))
    lv = [c for c in journal.findChildren(QObject) if c.metaObject().className().startswith("QQuickListView")]
    check("journal list instantiates delegates", lv and lv[0].property("count") == 2,
          lv and lv[0].property("count"))

    r.shot("journal")

    # 2. TODO tab.
    tabs = r.find("tabs")
    tabs.setProperty("currentIndex", 1)
    r.wait_idle()
    todo = r.find("todoView")
    visible = prop(todo, "visibleTasks")
    check("todo shows open tasks in priority order", [t["id"] for t in visible] == [3, 4, 1],
          [t["id"] for t in visible])
    check("todo statuses loaded, yours included",
          [s["title"] for s in prop(todo, "statuses")] == ["Todo", "Doing", "Waiting", "Done"],
          prop(todo, "statuses"))
    check("todo priorities loaded, yours included",
          [p["title"] for p in prop(todo, "priorities")] == ["Low", "High", "Idea"],
          prop(todo, "priorities"))
    todo.setProperty("filterValue", "all")
    r.app.processEvents()
    check("todo 'all' filter includes done", len(prop(todo, "visibleTasks")) == 4)
    todo.setProperty("filterValue", "logseq.property/status.done")
    r.app.processEvents()
    check("todo status filter", [t["id"] for t in prop(todo, "visibleTasks")] == [2])
    todo.setProperty("filterValue", "open")
    r.app.processEvents()

    # Tags.
    tag_box = r.find("tagBox")
    check("tag summary loaded", [t["title"] for t in prop(todo, "tagSummary")] == ["shopping", "work"],
          prop(todo, "tagSummary"))
    check("tag dropdown lists all, none and each tag", tag_box.property("count") == 4,
          tag_box.property("count"))
    todo.setProperty("tagFilterId", 50)  # work
    r.app.processEvents()
    check("filter by tag", [t["id"] for t in prop(todo, "visibleTasks")] == [4, 1],
          [t["id"] for t in prop(todo, "visibleTasks")])
    check("dropdown follows filter", tag_box.property("currentText").startswith("#work"),
          tag_box.property("currentText"))
    r.shot("todo-tag-filter")
    todo.setProperty("tagFilterId", -2)
    r.app.processEvents()
    check("'No tag' shows untagged tasks", [t["id"] for t in prop(todo, "visibleTasks")] == [3],
          [t["id"] for t in prop(todo, "visibleTasks")])
    todo.setProperty("tagFilterId", 51)  # shopping
    r.find("newTask").setProperty("text", "Oat milk")
    r.fresh_log()
    r.invoke(todo, "addTask")
    r.wait_idle()
    check("quick add tags the task with the active filter",
          any(c[:3] == ["upsert", "block", "--id"] and c[-2:] == ["--update-tags", '["shopping"]']
              for c in r.calls()), r.calls())
    check("quick add clears the field", r.find("newTask").property("text") == "")

    # The quick-add row: the task, then date, priority, tag and add buttons.
    row = [r.find(n) for n in ("newTask", "dateButton", "priorityButton", "tagButton", "addButton")]
    xs = [o.mapToItem(todo, 0, 0).x() if hasattr(o.mapToItem(todo, 0, 0), "x") else o.property("x") for o in row]
    check("quick add: text field, then calendar, !, # and + buttons", xs == sorted(xs) and len(set(xs)) == 5, xs)
    check("the ! and # buttons show those symbols",
          (r.find("priorityButton").property("text"), r.find("tagButton").property("text")) == ("!", "#"))
    # Tag picker: tags with tasks, alphabetical, the viewed tag first.
    picker = r.find("tagPicker")
    todo.setProperty("tagFilterId", -1)
    r.app.processEvents()
    check("tag picker lists tags alphabetically",
          [t["title"] for t in prop(picker, "shownTags")] == ["shopping", "work"], prop(picker, "shownTags"))
    todo.setProperty("tagFilterId", 50)  # work
    r.app.processEvents()
    check("tag picker puts the viewed tag first",
          [t["title"] for t in prop(picker, "shownTags")] == ["work", "shopping"], prop(picker, "shownTags"))
    r.invoke(r.find("tagButton"), "click")
    r.app.processEvents()
    r.find("tagFilterField").setProperty("text", "sho")
    r.app.processEvents()
    check("typing in the tag picker narrows the list",
          [t["title"] for t in prop(picker, "shownTags")] == ["shopping"], prop(picker, "shownTags"))
    r.shot("todo-tag-picker")
    r.invoke(picker, "pick", "shopping")
    r.app.processEvents()
    check("a picked tag goes into the task text", r.find("newTask").property("text") == "#shopping ",
          r.find("newTask").property("text"))
    r.find("newTask").setProperty("text", "Buy bread")
    r.invoke(picker, "pick", "two words")
    r.app.processEvents()
    check("a tag with spaces is written so Logseq reads it whole",
          r.find("newTask").property("text") == "Buy bread #[[two words]] ", r.find("newTask").property("text"))
    r.invoke(picker, "pick", "Two Words")
    r.app.processEvents()
    check("a tag already in the text isn't added twice",
          r.find("newTask").property("text") == "Buy bread #[[two words]] ", r.find("newTask").property("text"))
    # Date and priority.
    dp = r.find("datePicker")
    r.invoke(r.find("dateButton"), "click")
    r.app.processEvents()
    check("the date picker opens on this month", dp.property("visible")
          and prop(dp, "shownMonth") == time.localtime().tm_mon - 1, prop(dp, "shownMonth"))
    r.shot("todo-date-picker")
    r.invoke(dp, "chooseInDays", 1)
    r.app.processEvents()
    t = time.localtime(time.time() + 86400)
    tomorrow_ms = int(time.mktime((t.tm_year, t.tm_mon, t.tm_mday, 0, 0, 0, 0, 0, -1)) * 1000)
    check("picking a day closes the picker and shows the date on the button",
          not dp.property("visible") and r.find("dateButton").property("text").startswith("Due "),
          r.find("dateButton").property("text"))
    todo.setProperty("newPriority", prop(todo, "priorities")[1])  # High
    r.app.processEvents()
    check("the ! button shows the chosen priority", r.find("priorityButton").property("text") == "! High",
          r.find("priorityButton").property("text"))
    todo.setProperty("tagFilterId", -1)
    r.find("newTask").setProperty("text", "Dentist")
    r.fresh_log()
    r.invoke(todo, "addTask")
    r.wait_idle()
    add = [c for c in r.calls() if c[:2] == ["upsert", "task"] and "--content" in c]
    check("the task is added with its due date",
          add and add[0][add[0].index("--deadline") + 1] == str(tomorrow_ms), (add, tomorrow_ms))
    check("and with its priority", any("--update-properties" in c for c in r.calls()), r.calls())
    check("after adding, text, date and priority are cleared",
          r.find("newTask").property("text") == "" and dp.property("selectedDate") is None
          and prop(todo, "newPriority") is None,
          (r.find("newTask").property("text"), dp.property("selectedDate"), prop(todo, "newPriority")))
    dp.setProperty("kind", "scheduled")
    r.invoke(dp, "chooseInDays", 7)
    r.find("newTask").setProperty("text", "Essay #work")
    r.fresh_log()
    r.invoke(todo, "addTask")
    r.wait_idle()
    created = [c for c in r.calls() if c[:3] == ["upsert", "task", "--content"]]
    check("a scheduled date works with a tag in the text too",
          created and "--scheduled" in created[0] and "--deadline" not in created[0], r.calls())
    check("a #tag typed in the text becomes a tag and leaves the text",
          created and created[0][3] == "Essay"
          and ["upsert", "block", "--id", "999", "--update-tags", '["work"]'] in r.calls(), r.calls())
    dp.setProperty("kind", "deadline")
    # A priority you added in Logseq, from the ! button.
    yours = [p for p in prop(todo, "priorities") if p["title"] == "Idea"]
    check("your own priorities are in the ! menu", len(yours) == 1, prop(todo, "priorities"))
    todo.setProperty("newPriority", yours[0])
    r.find("newTask").setProperty("text", "Maybe later")
    r.fresh_log()
    r.invoke(todo, "addTask")
    r.wait_idle()
    check("a new task gets your own priority",
          any(c[-2:] == ["--update-properties", "{:logseq.property/priority 85}"] for c in r.calls()), r.calls())
    # Logseq can't list the choices for a moment: yours stay available.
    os.environ["FAKE_MODE"] = "nochoices"
    r.invoke(todo, "refresh")
    r.wait_idle()
    os.environ["FAKE_MODE"] = "normal"
    check("your own priorities stay when Logseq can't list them for a moment",
          [p["title"] for p in prop(todo, "priorities")] == ["Low", "High", "Idea"], prop(todo, "priorities"))
    r.invoke(todo, "refresh")
    r.wait_idle()
    todo.setProperty("tagFilterId", 51)  # shopping
    r.find("newTask").setProperty("text", "Eggs #shopping")
    r.fresh_log()
    r.invoke(todo, "addTask")
    r.wait_idle()
    check("the viewed tag isn't added twice when the text has it",
          [c for c in r.calls() if "--update-tags" in c]
          == [["upsert", "block", "--id", "999", "--update-tags", '["shopping"]']], r.calls())
    todo.setProperty("tagFilterId", 999)  # a tag that was deleted
    r.invoke(todo, "refresh")
    r.wait_idle()
    check("vanished tag falls back to all tags", todo.property("tagFilterId") == -1,
          todo.property("tagFilterId"))
    menus = [m for m in todo.findChildren(QObject) if m.inherits("QQuickMenu")]
    counts = sorted(m.property("count") for m in menus)
    # Statuses (4); priorities plus "No priority", for a task and for a new one (5 each).
    check("status and priority menus built from the graph's choices", counts == [4, 5, 5], counts)
    r.shot("todo")
    def visual_texts(item):
        out = [item.property("text")] if isinstance(item.property("text"), str) and item.isVisible() else []
        for child in item.childItems():
            out += visual_texts(child)
        return out
    texts = visual_texts(todo)
    check("tasks without a due date always show \"Set due date\"",
          texts.count("Set due date") == len(prop(todo, "visibleTasks")) == 3, texts.count("Set due date"))

    # 3. A write refreshes the current view.
    before = sum(1 for c in r.calls() if c[:2] == ["list", "task"])
    r.invoke(r.backend, "call", "taskSet", {"id": 3, "status": "logseq.property/status.done"}, None)
    r.wait_idle()
    calls = r.calls()
    check("taskSet reached the CLI",
          any(c == ["upsert", "block", "--id", "3", "--update-properties",
                    "{:logseq.property/status :logseq.property/status.done}"] for c in calls), calls)
    after = sum(1 for c in calls if c[:2] == ["list", "task"])
    check("write triggers refresh", after == before + 1, (before, after))

    # 4. Clicking a [[link]] opens it in the Pages tab.
    full = journal.parent().parent().parent()  # StackLayout > ColumnLayout > FullRepresentation
    r.invoke(full, "handleLink", "logseq-page:Page%20A")
    r.wait_idle()
    pages = r.find("pagesView")
    check("link switches to Pages tab", tabs.property("currentIndex") == 2)
    check("link opens that page", pages.property("current") == "Page A", pages.property("current"))
    check("page show called", any(c[:3] == ["show", "--page", "Page A"] for c in r.calls()))

    r.shot("pages")

    # 5. Pinned page buttons and a missing page.
    r.invoke(pages, "open", "Missing")
    r.wait_idle()
    check("missing page handled", pages.property("current") == "Missing")

    pages.setProperty("current", "")
    r.invoke(pages, "refresh")
    r.wait_idle()
    check("Pages tab defaults to first pinned page", pages.property("current") == "Projects",
          pages.property("current"))

    # 6. Errors surface in the banner.
    os.environ["FAKE_MODE"] = "garbage"
    r.invoke(pages, "refresh")
    r.wait_idle()
    banner = r.find("banner")
    check("banner shows error", banner.property("visible") and "Segmentation fault" in banner.property("text"),
          banner.property("text"))
    os.environ["FAKE_MODE"] = "normal"

    # 7. Load errors stay visible in the section, not just in the banner.
    tabs.setProperty("currentIndex", 0)
    os.environ["FAKE_MODE"] = "garbage"
    r.invoke(journal, "refresh")
    r.wait_idle()
    check("journal keeps its error visible", "Segmentation fault" in journal.property("errorText"),
          journal.property("errorText"))
    os.environ["FAKE_MODE"] = "normal"
    r.invoke(journal, "refresh")
    r.wait_idle()
    check("error clears after a successful load", journal.property("errorText") == "")

    # 8. Setup: no graphs on this computer (e.g. a Sync graph never downloaded).
    panel = r.find("setupPanel")
    sections = r.find("sections")
    os.environ["FAKE_MODE"] = "nographs"
    r.invoke(full, "runSetup")
    r.wait_idle()
    check("no graphs -> setup panel", full.property("setupState") == "no-graphs"
          and panel.property("visible") and not sections.property("visible"),
          full.property("setupState"))
    check("no graphs explains Sync download", "Logseq Sync" in panel.property("explanation"),
          panel.property("explanation"))
    r.shot("setup-no-graphs")

    # 9. Setup: several graphs and no current one -> choose in the widget.
    os.environ["FAKE_MODE"] = "nocurrent"
    r.invoke(full, "runSetup")
    r.wait_idle()
    check("several graphs -> chooser", full.property("setupState") == "choose-graph"
          and panel.property("canChoose"), full.property("setupState"))
    r.shot("setup-choose")
    r.fresh_log()
    QMetaObject.invokeMethod(panel, "graphChosen", Q_ARG("QString", "personal"))
    r.wait_idle()
    check("choosing a graph makes the widget ready", full.property("ready"), full.property("setupState"))
    check("chosen graph is used for requests",
          any(c[:4] == ["--output", "json", "--graph", "personal"] and "show" in c for c in r.raw_calls()),
          r.raw_calls()[-3:])

    # 10. Setup: the configured graph is gone.
    os.environ["FAKE_MODE"] = "nographs"
    r.invoke(full, "runSetup")
    r.wait_idle()
    os.environ["FAKE_MODE"] = "normal"
    r.invoke(full, "runSetup")
    r.wait_idle()
    check("recovers after the graph appears", full.property("ready"), full.property("setupState"))

    # 11. A hung step becomes an error instead of waiting forever.
    r.backend.setProperty("timeouts", {"prepare": 3, "setup": 3, "_default": 3})
    os.environ["FAKE_MODE"] = "hang"
    r.invoke(full, "runSetup")
    deadline = time.time() + 2.5
    while time.time() < deadline:
        r.app.processEvents()
        time.sleep(0.02)
    check("shows which step is running", full.property("setupState") == "checking",
          full.property("setupState"))
    r.wait_idle(timeout=10)
    check("watchdog turns a hang into an error", full.property("setupState") == "error",
          full.property("setupState"))
    check("error points to the log", "helper.log" in full.property("setupMessage"),
          full.property("setupMessage"))
    r.shot("setup-timeout")
    # Let the abandoned request finish late; it must be ignored.
    os.environ["FAKE_MODE"] = "normal"
    deadline = time.time() + 5
    while time.time() < deadline:
        r.app.processEvents()
        time.sleep(0.02)
    check("late answer from abandoned request ignored", full.property("setupState") == "error",
          full.property("setupState"))
    r.backend.setProperty("timeouts", {"prepare": 900, "setup": 300, "_default": 180})
    r.invoke(full, "runSetup")
    r.wait_idle()
    check("recovers after a timeout", full.property("ready"), full.property("setupState"))

    # 12. The helper path Plasma reports is unusable: fall back to the install location.
    fake_home = tempfile.mkdtemp()
    installed = os.path.join(fake_home, ".local/share/plasma/plasmoids/io.github.logseqdbwidget/contents/code")
    os.makedirs(os.path.dirname(installed))
    import shutil
    # The helper is logseq_helper.py plus its logseq_widget package.
    shutil.copytree(os.path.join(ROOT, "package/contents/code"), installed,
                    ignore=shutil.ignore_patterns("__pycache__"))
    real_home = os.environ["HOME"]
    real_cache = os.environ.pop("XDG_CACHE_HOME", None)  # so the log goes under the fake home
    real_path = r.backend.property("helperPath")
    os.environ["HOME"] = fake_home
    r.backend.setProperty("helperPath", "/nonexistent/qrc-style/logseq_helper.py")
    r.invoke(full, "runSetup")
    r.wait_idle()
    check("falls back to the installed helper", full.property("ready"), full.property("setupMessage"))
    log_path = os.path.join(fake_home, ".cache", "logseq-db-widget", "helper.log")
    check("helper log created", os.path.exists(log_path))
    os.environ["HOME"] = real_home
    if real_cache is not None:
        os.environ["XDG_CACHE_HOME"] = real_cache
    r.backend.setProperty("helperPath", real_path)

    # 13. Python missing: explained, not stuck.
    r.backend.setProperty("pythonCommand", "/nonexistent/python3")
    r.invoke(full, "runSetup")
    r.wait_idle()
    check("missing python -> no-helper", full.property("setupState") == "no-helper",
          full.property("setupState"))
    check("missing python is named", "python3" in full.property("setupMessage"),
          full.property("setupMessage"))

    # 14. Plasma's runner never answers: quick, specific error.
    sleeper = os.path.join(r.tmp, "sleepy-python")
    with open(sleeper, "w") as f:
        f.write("#!/bin/sh\nsleep 8\n")
    os.chmod(sleeper, 0o755)
    r.backend.setProperty("pythonCommand", sleeper)
    r.backend.setProperty("timeouts", {"ping": 2, "prepare": 900, "setup": 300, "_default": 180})
    r.invoke(full, "runSetup")
    r.wait_idle(timeout=8)
    panel = r.find("setupPanel")
    check("unresponsive runner -> no-helper within seconds",
          full.property("setupState") == "no-helper" and panel.property("helperTimedOut"),
          (full.property("setupState"), full.property("setupMessage")))
    r.shot("setup-no-helper")
    r.backend.setProperty("pythonCommand", "python3")
    r.backend.setProperty("timeouts", {"ping": 20, "prepare": 900, "setup": 300, "_default": 180})
    deadline = time.time() + 7  # let the sleeper finish; its output must be ignored
    while time.time() < deadline:
        r.app.processEvents()
        time.sleep(0.02)
    r.invoke(full, "runSetup")
    r.wait_idle()
    check("recovers after helper problems", full.property("ready"), full.property("setupState"))

    # 15. Plasma's executable engine missing: said immediately, with details.
    DataSource.engine_available = False
    started = time.time()
    r.invoke(full, "runSetup")
    r.wait_idle()
    check("missing engine reported at once", full.property("setupState") == "no-helper"
          and time.time() - started < 3, (full.property("setupState"), time.time() - started))
    check("missing engine names plasma5support", "plasma5support" in full.property("setupMessage"),
          full.property("setupMessage"))
    check("diagnostics shown", "runner valid: false" in full.property("diagnostics"),
          full.property("diagnostics"))
    r.shot("setup-no-engine")
    DataSource.engine_available = True

    # 16. Start guard: even if the backend never calls back, "Starting" ends.
    full.setProperty("startGuardSeconds", 2)
    r.backend.setProperty("pythonCommand", sleeper)
    r.backend.setProperty("timeouts", {"ping": 100, "prepare": 900, "setup": 300, "_default": 180})
    r.invoke(full, "runSetup")
    deadline = time.time() + 3.5
    while time.time() < deadline:
        r.app.processEvents()
        time.sleep(0.02)
    check("start guard ends 'Starting'", full.property("setupState") == "no-helper",
          full.property("setupState"))
    check("guard diagnostics show the stuck request", "running: ping" in full.property("diagnostics"),
          full.property("diagnostics"))
    r.shot("setup-guard")
    # Clean up: let the stuck request time out, restore settings, recover.
    r.backend.setProperty("timeouts", {"ping": 1, "prepare": 900, "setup": 300, "_default": 180})
    r.wait_idle(timeout=12)
    r.backend.setProperty("pythonCommand", "python3")
    r.backend.setProperty("timeouts", {"ping": 20, "prepare": 900, "setup": 300, "_default": 180})
    full.setProperty("startGuardSeconds", 25)
    deadline = time.time() + 9
    while time.time() < deadline:
        r.app.processEvents()
        time.sleep(0.02)
    r.invoke(full, "runSetup")
    r.wait_idle()
    check("recovers after guard", full.property("ready"), full.property("setupState"))

    # 17. An internal error during setup is shown on screen, not frozen at "Starting".
    full.setProperty("backend", None)
    r.invoke(full, "runSetup")
    for _ in range(20):
        r.app.processEvents()
        time.sleep(0.01)
    check("internal error shown", full.property("setupState") == "widget-error",
          full.property("setupState"))
    check("internal error text shown", "TypeError" in full.property("setupMessage")
          or "null" in full.property("setupMessage"), full.property("setupMessage"))
    check("diagnostics survive a missing backend", "backend missing" in full.property("diagnostics"),
          full.property("diagnostics"))
    r.shot("setup-widget-error")
    full.setProperty("backend", r.backend)
    r.invoke(full, "runSetup")
    r.wait_idle()
    check("recovers after internal error", full.property("ready"), full.property("setupState"))

    # 24. Statuses and priorities you added in Logseq.
    os.environ["FAKE_MODE"] = "custom"
    tabs.setProperty("currentIndex", 1)
    todo.setProperty("filterValue", "all")
    r.invoke(todo, "refresh")
    r.wait_idle()
    vt = prop(todo, "visibleTasks")
    check("task with your status and priority is listed",
          [(t["statusTitle"], t["priorityTitle"]) for t in vt] == [("Waiting", "Idea")], vt)
    todo.setProperty("filterValue", 75)  # filter by your "Waiting" status
    r.app.processEvents()
    check("filter by your status", [t["id"] for t in prop(todo, "visibleTasks")] == [5],
          prop(todo, "visibleTasks"))
    check("status dropdown follows the filter", r.find("todoView").findChildren(QObject) is not None
          and any(c.property("currentText") == "Waiting" for c in todo.findChildren(QObject)
                  if c.inherits("QQuickComboBox")), "dropdown text")
    r.shot("todo-custom-choices")
    r.fresh_log()
    r.invoke(r.backend, "call", "taskSet", {"id": 5, "status": 71}, None)
    r.wait_idle()
    check("setting a status sends the choice id",
          ["upsert", "block", "--id", "5", "--update-properties", "{:logseq.property/status 71}"]
          in r.calls(), r.calls())
    tabs.setProperty("currentIndex", 0)
    r.invoke(journal, "refresh")
    r.wait_idle()
    check("journal block with your status shows as a task", prop(journal, "blocks")[0]["isTask"],
          prop(journal, "blocks"))
    os.environ["FAKE_MODE"] = "normal"
    todo.setProperty("filterValue", "open")

    # 22. Deleting a task: it goes to Logseq's Recycle and stays out of the list.
    tabs.setProperty("currentIndex", 1)
    todo.setProperty("filterValue", "all")
    r.invoke(todo, "refresh")
    r.wait_idle()
    check("task 3 listed before deletion", 3 in [t["id"] for t in prop(todo, "visibleTasks")])
    os.environ["FAKE_MODE"] = "recycled"   # what the CLI reports once 3 is recycled
    r.fresh_log()
    r.invoke(r.backend, "call", "remove", {"id": 3}, None)
    r.wait_idle()
    check("remove reached the CLI", ["remove", "block", "--id", "3"] in r.calls(), r.calls())
    check("deleted task gone after the automatic refresh",
          3 not in [t["id"] for t in prop(todo, "visibleTasks")],
          [t["id"] for t in prop(todo, "visibleTasks")])
    check("task on a deleted page hidden too", 1 not in [t["id"] for t in prop(todo, "visibleTasks")])
    os.environ["FAKE_MODE"] = "normal"
    todo.setProperty("filterValue", "open")

    # 23. #tags typed into new entries become real tags.
    if os.path.exists(r.log + ".tags"):
        os.remove(r.log + ".tags")
    r.fresh_log()
    r.invoke(r.backend, "call", "append", {"text": "Lecture notes #University", "page": ""}, None)
    r.wait_idle()
    calls = r.calls()
    check("journal entry with a new tag creates the tag",
          ["upsert", "tag", "--name", "University"] in calls, calls)
    check("journal entry sent as Markdown so the tag is real",
          any(c[:3] == ["upsert", "block", "--blocks"] and c[3] == "- Lecture notes #University"
              for c in calls), calls)
    tabs.setProperty("currentIndex", 1)
    r.fresh_log()
    r.find("newTask").setProperty("text", "Essay draft #University")
    r.invoke(todo, "addTask")
    r.wait_idle()
    calls = r.calls()
    check("a task's new #tag is created and attached, and leaves the text",
          any(c[:4] == ["upsert", "task", "--content", "Essay draft"] for c in calls)
          and ["upsert", "tag", "--name", "University"] in calls
          and calls.index(["upsert", "tag", "--name", "University"])
          < max(i for i, c in enumerate(calls) if "--update-tags" in c), calls)
    check("task quick-add field cleared after success", r.find("newTask").property("text") == "")
    banner = r.find("banner")
    check("no error shown for tagged entries", not banner.property("visible"), banner.property("text"))

    # 25. The sync marker: where your changes are.
    def marker_text():
        return r.find("syncLabel").property("text")
    def settle_status(seconds=3):
        end = time.time() + seconds
        while time.time() < end:
            r.app.processEvents()
            time.sleep(0.02)
        r.wait_idle()
    tabs.setProperty("currentIndex", 0)
    os.environ["FAKE_MODE"] = "normal"
    os.environ["FAKE_SERVER"], os.environ["FAKE_SYNC"] = "electron", "open"
    os.environ["FAKE_PENDING"] = "0"
    r.fresh_log()
    r.invoke(r.backend, "call", "append", {"text": "marker test", "page": ""}, None)
    check("a change in progress shows as saving", r.backend.property("syncState") == "saving",
          r.backend.property("syncState"))
    r.wait_idle()
    settle_status()
    check("synced change shows as in the cloud", r.backend.property("syncState") == "cloud",
          (r.backend.property("syncState"), r.backend.property("syncDetail")))
    check("marker text: synced", marker_text() == "Synced to the cloud", marker_text())
    r.shot("marker-cloud")
    os.environ["FAKE_PENDING"] = "2"
    r.invoke(r.backend, "checkSyncNow")
    settle_status(2)
    check("pending changes show as uploading", r.backend.property("syncState") == "uploading"
          and "uploading 2 changes" in marker_text(), marker_text())
    os.environ["FAKE_PENDING"] = "0"
    settle_status(7)
    check("the marker follows the upload until it's done",
          r.backend.property("syncState") == "cloud", r.backend.property("syncState"))
    os.environ["FAKE_SYNC"] = "closed"
    r.invoke(r.backend, "checkSyncNow")
    settle_status(2)
    check("offline shows as saved locally", r.backend.property("syncState") == "local"
          and "offline" in r.backend.property("syncDetail"), r.backend.property("syncDetail"))
    r.shot("marker-local")
    os.environ["FAKE_SERVER"] = "none"
    r.invoke(r.backend, "checkSyncNow")
    settle_status(2)
    check("nothing running shows as saved locally", r.backend.property("syncState") == "local",
          r.backend.property("syncState"))
    os.environ["FAKE_MODE"] = "garbage"
    r.invoke(r.backend, "call", "append", {"text": "will fail", "page": ""}, None)
    r.wait_idle()
    settle_status(2.5)
    check("a failed change shows as not saved, and stays", r.backend.property("syncState") == "failed"
          and marker_text() == "Not saved", (r.backend.property("syncState"), marker_text()))
    r.shot("marker-failed")
    os.environ["FAKE_MODE"] = "normal"
    os.environ["FAKE_SERVER"], os.environ["FAKE_SYNC"] = "electron", "open"
    r.invoke(r.backend, "call", "append", {"text": "works again", "page": ""}, None)
    r.wait_idle()
    settle_status()
    check("the next saved change clears it", r.backend.property("syncState") == "cloud",
          r.backend.property("syncState"))
    for k in ("FAKE_SERVER", "FAKE_SYNC", "FAKE_PENDING"):
        os.environ.pop(k, None)

    # 26. "Keep syncing" while you use the widget (the reported bug): sync must
    #     start within seconds of a change, not after two idle minutes, and the
    #     marker must end on "Synced to the cloud".
    os.environ["FAKE_SERVER"] = "none"           # Logseq Desktop closed, nothing running
    r.fresh_log()
    r.backend.setProperty("idleSeconds", 120)    # the real idle stop delay
    r.backend.setProperty("backgroundIdleSeconds", 1)
    r.backend.setProperty("backgroundSync", True)
    settle_status(3)
    r.fresh_log()
    r.backend.setProperty("syncState", "unknown")
    r.invoke(r.backend, "call", "append", {"text": "while using it", "page": ""}, None)
    r.wait_idle()
    settle_status(9)
    calls = r.calls()
    check("keep syncing starts sync within seconds of a change",
          ["sync", "start"] in [c[:2] for c in calls], calls)
    check("the marker then shows the change in the cloud",
          r.backend.property("syncState") == "cloud",
          (r.backend.property("syncState"), r.backend.property("syncDetail")))
    # The background process dies (say, Plasma restarted): the next status
    # check notices and restarts sync by itself.
    for suffix in (".synced",):
        if os.path.exists(r.log + suffix):
            os.remove(r.log + suffix)
    r.backend.setProperty("_lastAutoStart", 0)
    r.fresh_log()
    r.invoke(r.backend, "checkSyncNow")
    settle_status(9)
    calls = r.calls()
    check("a stopped background sync is restarted by the next status check",
          ["sync", "start"] in [c[:2] for c in calls]
          and r.backend.property("syncState") == "cloud",
          (r.backend.property("syncState"), calls))
    # Logseq accepts "sync start" but skips it: the widget must say so, not
    # claim sync started.
    for suffix in (".synced",):
        if os.path.exists(r.log + suffix):
            os.remove(r.log + suffix)
    os.environ["FAKE_SYNC_START"], os.environ["FAKE_SYNC"] = "timeout", "stopped"
    r.backend.setProperty("_lastAutoStart", 0)
    r.backend.setProperty("_lastMaintainError", "")
    banner = r.find("banner")
    banner.setProperty("visible", False)
    r.fresh_log()
    r.invoke(r.backend, "call", "append", {"text": "skipped start", "page": ""}, None)
    r.wait_idle()
    settle_status(9)
    check("a skipped sync start is reported in the banner",
          banner.property("visible") and "start-skipped" in banner.property("text"),
          banner.property("text"))
    check("and explained in the marker's tooltip",
          r.backend.property("syncState") == "local"
          and "start-skipped" in r.backend.property("syncDetail"),
          (r.backend.property("syncState"), r.backend.property("syncDetail")))
    r.shot("marker-skipped")
    os.environ.pop("FAKE_SYNC_START", None)
    os.environ.pop("FAKE_SYNC", None)
    # The reported case: a background session stuck reconnecting with an
    # expired login. The next maintenance check hands it a fresh login.
    os.environ["FAKE_SERVER"], os.environ["FAKE_SYNC"] = "cli", "closed"
    r.backend.setProperty("_lastSyncProblem", "")
    r.fresh_log()
    r.invoke(r.backend, "checkSyncNow")
    settle_status(2)
    check("a stuck session shows as not synced", r.backend.property("syncState") == "local"
          and "offline" in r.backend.property("syncDetail"), r.backend.property("syncDetail"))
    r.invoke(r.backend, "maintainNow")
    settle_status(9)
    check("the next check renews its login, and it syncs again",
          ["sync", "start"] in [c[-2:] for c in r.calls()]
          and r.backend.property("syncState") == "cloud",
          (r.backend.property("syncState"), r.calls()))
    os.environ.pop("FAKE_SYNC", None)
    # Logseq 2.0.4: a connection attempt cut off by sleep never opens, and
    # `sync start` leaves it alone. Still down at a later check: restarted.
    for suffix in (".synced", ".stopped-sync"):
        if os.path.exists(r.log + suffix):
            os.remove(r.log + suffix)
    os.environ["FAKE_SERVER"], os.environ["FAKE_SYNC"] = "cli", "closed"
    os.environ["FAKE_SYNC_START"] = "stuck"
    r.fresh_log()
    r.invoke(r.backend, "maintainNow")
    settle_status(9)
    import glob as _glob
    down_files = _glob.glob(os.path.join(os.environ["XDG_CACHE_HOME"], "logseq-db-widget", "sync-down-*.json"))
    check("a stuck session is not restarted at first sight, but remembered",
          ["sync", "stop"] not in [c[-2:] for c in r.calls()] and len(down_files) == 1,
          (down_files, r.calls()))
    r.invoke(r.backend, "checkSyncNow")
    settle_status(2)
    check("and shows as not synced", r.backend.property("syncState") == "local",
          r.backend.property("syncState"))
    for path in _glob.glob(os.path.join(os.environ["XDG_CACHE_HOME"], "logseq-db-widget", "sync-down-*.json")):
        with open(path) as f:
            rec = json.load(f)
        rec["since"] -= 600
        with open(path, "w") as f:
            json.dump(rec, f)
    r.fresh_log()
    r.invoke(r.backend, "maintainNow")
    settle_status(9)
    check("still down later: restarted, and synced again",
          ["sync", "stop"] in [c[-2:] for c in r.calls()]
          and r.backend.property("syncState") == "cloud", (r.backend.property("syncState"), r.calls()))
    os.environ.pop("FAKE_SYNC_START", None)
    os.environ.pop("FAKE_SYNC", None)
    r.backend.setProperty("backgroundSync", False)
    r.backend.setProperty("backgroundIdleSeconds", 5)
    settle_status(2)
    os.environ.pop("FAKE_SERVER", None)

    # 27. Due and scheduled dates: the chosen format, or the system's date format.
    from PySide6.QtCore import QLocale
    from PySide6.QtQml import QQmlComponent
    def visual_items(item):
        # List rows are visual children of the list, not QObject children,
        # so walk the visual tree.
        yield item
        for child in item.childItems():
            yield from visual_items(child)
    def due_texts():
        r.app.processEvents()
        return sorted(o.property("text") for o in visual_items(todo)
                      if isinstance(o.property("text"), str)
                      and o.property("text").startswith(("Due ", "Scheduled ")))
    os.environ["FAKE_MODE"] = "dated"
    tabs.setProperty("currentIndex", 1)
    todo.setProperty("filterValue", "all")
    r.invoke(todo, "refresh")
    r.wait_idle()
    check("the dated task is listed", [t["id"] for t in prop(todo, "visibleTasks")] == [7],
          prop(todo, "visibleTasks"))
    for mode, custom, locale, due, scheduled in (
            ("iso", "", "", "2026-11-20", "2026-11-03"),
            ("dmy-dots", "", "", "20.11.2026", "03.11.2026"),
            ("dmy-slashes", "", "", "20/11/2026", "03/11/2026"),
            ("mdy", "", "", "11/20/2026", "11/03/2026"),
            ("custom", "d. M. yyyy", "", "20. 11. 2026", "3. 11. 2026"),
            ("custom", "   ", "", "2026-11-20", "2026-11-03")):  # empty pattern: ISO
        r.backend.setProperty("dateFormat", mode)
        r.backend.setProperty("customDateFormat", custom)
        r.backend.setProperty("systemTimeLocale", locale)
        texts = due_texts()
        check("dates as %s%s" % (mode, " (%r)" % custom if custom else ""),
              texts == ["Due " + due, "Scheduled " + scheduled], texts)
    # "Like the system": the date locale the helper reported, not Qt's default.
    for name in ("de_DE", "cs_CZ", "en_US"):
        r.backend.setProperty("dateFormat", "system")
        r.backend.setProperty("systemTimeLocale", name)
        expected = QLocale(name).toString(QDate(2026, 11, 20), QLocale.FormatType.ShortFormat)
        texts = due_texts()
        check("system date format for %s (%s)" % (name, expected), "Due " + expected in texts, texts)
    # Custom patterns name months in the system's date language.
    r.backend.setProperty("dateFormat", "custom")
    r.backend.setProperty("customDateFormat", "d MMMM yyyy")
    r.backend.setProperty("systemTimeLocale", "de_DE")
    check("custom month names follow the system", "Due 20 November 2026" in due_texts(), due_texts())
    r.backend.setProperty("systemTimeLocale", "cs_CZ")
    expected = "Due 20 " + QLocale("cs_CZ").toString(QDate(2026, 11, 20), "MMMM") + " 2026"
    check("custom month names follow the system (cs_CZ)", expected in due_texts(), (expected, due_texts()))
    r.shot("dates-custom")

    # The row reads: status · priority · due date · scheduled date, then tags.
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtTest import QTest
    r.backend.setProperty("dateFormat", "iso")
    r.app.processEvents()
    def row_parts():
        for _ in range(10):  # let the row lay itself out again
            r.app.processEvents()
            time.sleep(0.02)
        named, dots = {}, []
        for o in visual_items(todo):
            if o.objectName() in ("statusButton", "priorityLabel", "dueLabel"):
                named[o.objectName()] = o
            elif o.property("text") == "\u00b7" and o.isVisible() and o.property("opacity") > 0:
                dots.append(o)
        return named, dots
    named, dots = row_parts()
    check("an unset priority always shows as \"Set priority\"", named["priorityLabel"].isVisible()
          and named["priorityLabel"].property("text") == "Set priority", named["priorityLabel"].property("text"))
    xs = lambda o: o.mapToItem(todo, QPointF(0, 0)).x()
    before = [xs(named[n]) for n in ("statusButton", "priorityLabel", "dueLabel")]
    # Moving the pointer onto the task moves nothing.
    window = named["dueLabel"].window()
    status_centre = named["statusButton"].mapToScene(QPointF(5, 5))
    QTest.mouseMove(window, QPoint(int(status_centre.x()), int(status_centre.y())))
    named, dots = row_parts()
    after = [xs(named[n]) for n in ("statusButton", "priorityLabel", "dueLabel")]
    check("hovering a task moves nothing in its details", before == after, (before, after))
    xs = lambda o: o.mapToItem(todo, QPointF(0, 0)).x()
    status_x, priority_x, due_x = (xs(named[n]) for n in ("statusButton", "priorityLabel", "dueLabel"))
    dot_xs = sorted(xs(d) for d in dots)
    check("status, priority and due date in that order",
          status_x < priority_x < due_x, (status_x, priority_x, due_x))
    check("dots separate status, priority and due date",
          len(dot_xs) >= 2 and status_x < dot_xs[0] < priority_x < dot_xs[1] < due_x, (dot_xs, priority_x, due_x))
    # Clicking the due date opens the date picker; picking a day changes it.
    due_label = named["dueLabel"]
    centre = due_label.mapToScene(QPointF(due_label.width() / 2, due_label.height() / 2))
    QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, QPoint(int(centre.x()), int(centre.y())))
    r.app.processEvents()
    picker = r.find("dueDatePicker")
    check("clicking the due date opens the date picker", picker.property("visible"))
    check("on the task's current due date, without the due/scheduled choice",
          picker.property("selectedDate").toString("yyyy-MM-dd") == "2026-11-20"
          and prop(picker, "shownMonth") == 10 and not prop(picker, "showKind"),
          (picker.property("selectedDate"), prop(picker, "shownMonth")))
    r.shot("todo-due-date-picker")
    r.fresh_log()
    r.invoke(picker, "chooseInDays", 1)
    r.wait_idle()
    t = time.localtime(time.time() + 86400)
    tomorrow_ms = int(time.mktime((t.tm_year, t.tm_mon, t.tm_mday, 0, 0, 0, 0, 0, -1)) * 1000)
    check("picking a day sets the task's due date",
          ["upsert", "task", "--id", "7", "--deadline", str(tomorrow_ms)] in r.calls(), r.calls())
    check("and the list refreshes afterwards", any(c[:2] == ["list", "task"] for c in r.calls()), r.calls())
    r.fresh_log()
    QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, QPoint(int(centre.x()), int(centre.y())))
    r.app.processEvents()
    r.invoke(picker, "clear")
    r.wait_idle()
    check("\"No date\" removes the due date",
          ["upsert", "task", "--id", "7", "--no-deadline"] in r.calls(), r.calls())
    check("the quick-add date picker still offers due or scheduled",
          prop(r.find("datePicker"), "showKind"))
    # At any width the row settles: a dot hidden at the start of a line must
    # not change the row's width (it could bounce between lines for ever).
    QTest.mouseMove(window, QPoint(int(status_centre.x()), int(status_centre.y())))
    original_width = window.width()
    slowest = 0.0
    for width in range(220, original_width + 1, 3):
        window.setWidth(width)
        started = time.time()
        for _ in range(3):
            r.app.processEvents()
        slowest = max(slowest, time.time() - started)
    window.setWidth(original_width)
    r.app.processEvents()
    check("the task row settles at every width", slowest < 1.0, slowest)

    # ---- Selecting and copying text -------------------------------------------
    from PySide6.QtGui import QGuiApplication
    title = [o for o in visual_items(todo) if o.objectName() == "titleText" and o.isVisible()][0]
    check("task titles are selectable, read-only text",
          title.property("readOnly") and title.property("selectByMouse"))
    shown_text = title.property("text")
    plain = title.metaObject().invokeMethod  # noqa
    QGuiApplication.clipboard().setText("")
    r.invoke(title, "copyText")
    copied = QGuiApplication.clipboard().text()
    check("Copy all puts the title's text on the clipboard", len(copied) > 0 and copied in shown_text
          or copied.strip() == shown_text.strip(), (copied, shown_text))
    # Dragging across the text selects part of it.
    left = title.mapToScene(QPointF(2, title.height() / 2))
    right = title.mapToScene(QPointF(min(title.width(), 60), title.height() / 2))
    QTest.mousePress(window, Qt.LeftButton, Qt.NoModifier, QPoint(int(left.x()), int(left.y())))
    QTest.mouseMove(window, QPoint(int(right.x()), int(right.y())))
    QTest.mouseRelease(window, Qt.LeftButton, Qt.NoModifier, QPoint(int(right.x()), int(right.y())))
    r.app.processEvents()
    part = title.property("selectedText")
    check("dragging selects part of the text", 0 < len(part) <= len(copied), part)
    QGuiApplication.clipboard().setText("")
    r.invoke(title, "copyText")
    check("Copy then copies just the selection", QGuiApplication.clipboard().text() == part,
          QGuiApplication.clipboard().text())
    r.invoke(title, "deselect")
    # Shown text is what's copied: a command in `backticks` comes without them.
    original = title.property("text")
    title.setProperty("text", "Run `ls -la ~/logseq` now")
    QGuiApplication.clipboard().setText("")
    r.invoke(title, "copyText")
    check("a command in backticks is copied without them",
          QGuiApplication.clipboard().text() == "Run ls -la ~/logseq now", QGuiApplication.clipboard().text())
    title.setProperty("text", original)
    block_texts = [o for o in visual_items(r.find("journalView")) if o.objectName() == "titleText"]
    check("journal and page blocks are selectable too", len(block_texts) > 0
          and all(o.property("readOnly") and o.property("selectByMouse") for o in block_texts), len(block_texts))

    # ---- Times for the KDE calendar ------------------------------------------
    qa = r.find("datePicker")

    def shown(picker, name):
        return [o for o in visual_items(picker.property("contentItem")) if o.objectName() == name][0].isVisible()

    r.invoke(r.find("dateButton"), "click")
    r.app.processEvents()
    check("calendar off: no time fields, picking a day closes the picker",
          not shown(qa, "timeRow") and not shown(qa, "setDateButton"))
    qa.close()
    todo.setProperty("showTimes", True)
    qa.setProperty("kind", "deadline")
    r.invoke(r.find("dateButton"), "click")
    r.app.processEvents()
    check("calendar on: a start and end time for a due date", shown(qa, "timeRow") and shown(qa, "setDateButton"))
    qa.setProperty("kind", "scheduled")
    r.app.processEvents()
    check("but not for a scheduled date", not shown(qa, "timeRow"))
    qa.setProperty("kind", "deadline")
    r.invoke(qa, "chooseInDays", 2)
    r.app.processEvents()
    check("with times, picking a day doesn't close the picker", qa.property("visible"))
    qa.setProperty("allDay", False)
    qa.setProperty("startTime", "25:00")
    r.app.processEvents()
    check("a wrong time can't be set", not prop(qa, "timesValid"))
    qa.setProperty("startTime", "9:00")
    qa.setProperty("endTime", "10:30")
    r.app.processEvents()
    r.shot("todo-date-picker-times")
    r.invoke(qa, "apply")
    r.app.processEvents()
    check("Set closes it and the button shows the time", not qa.property("visible")
          and r.find("dateButton").property("text").endswith("09:00 - 10:30"), r.find("dateButton").property("text"))
    r.find("newTask").setProperty("text", "Dentist")
    r.fresh_log()
    r.invoke(todo, "addTask")
    r.wait_idle()
    created = [c for c in r.calls() if c[:3] == ["upsert", "task", "--content"]]
    check("the time goes into the new task's title", created and created[0][3] == "Dentist 09:00 - 10:30"
          and "--deadline" in created[0], r.calls())
    check("and the picker is back to all day", prop(qa, "allDay") and qa.property("selectedDate") is None)
    # Changing an existing task's due date and time.
    os.environ["FAKE_TITLE"] = "Dentist 14:00"
    QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, QPoint(int(centre.x()), int(centre.y())))
    r.app.processEvents()
    dp2 = r.find("dueDatePicker")
    check("the task's own date picker offers times too", dp2.property("visible") and shown(dp2, "timeRow"))
    r.invoke(dp2, "setTimeFrom", "Dentist 14:00")
    check("an existing task's time is filled in from its title",
          dp2.property("visible") and not prop(dp2, "allDay") and prop(dp2, "startTime") == "14:00",
          (prop(dp2, "allDay"), prop(dp2, "startTime")))
    dp2.setProperty("endTime", "15:00")
    r.fresh_log()
    r.invoke(dp2, "apply")
    r.wait_idle()
    check("Set saves the date and writes the time into the title",
          any(c[:4] == ["upsert", "task", "--id", "7"] and "--deadline" in c for c in r.calls())
          and ["upsert", "block", "--id", "7", "--content", "Dentist 14:00 - 15:00"] in r.calls(), r.calls())
    del os.environ["FAKE_TITLE"]
    todo.setProperty("showTimes", False)

    # ---- The calendar view -----------------------------------------------------
    tabs = r.find("tabs")
    todo_tab = r.find("todoTab")
    tabs.setProperty("currentIndex", 1)
    r.app.processEvents()

    def click(item):
        centre = item.mapToScene(QPointF(item.width() / 2, item.height() / 2))
        QTest.mouseClick(item.window(), Qt.LeftButton, Qt.NoModifier, QPoint(int(centre.x()), int(centre.y())))
        r.app.processEvents()

    check("the TODO tab opens as a list by default", not prop(todo, "calendarMode"))
    click(todo_tab)
    check("clicking the open TODO tab switches to the calendar", prop(todo, "calendarMode")
          and [o for o in visual_items(todo) if o.objectName() == "todoCalendar"][0].isVisible())
    r.shot("todo-calendar")
    calendar_grid = [o for o in visual_items(todo) if o.objectName() == "todoMonthGrid"][0]
    r.invoke(todo, "selectDay", QDateTime(QDate(2026, 11, 20), QTime(0, 0)))
    r.app.processEvents()
    check("a day lists the tasks due that day",
          [t["id"] for t in prop(todo, "visibleTasks")] == [7], prop(todo, "visibleTasks"))
    check("and the month shows that day", prop(todo, "shownMonth") == 10 and prop(todo, "shownYear") == 2026)
    marks = prop(calendar_grid, "marks")
    check("days with tasks are marked; an open task past its due date as overdue",
          marks.get("2026-11-20", {}).get("overdue") is True and marks["2026-11-20"]["count"] == 1, marks)
    r.invoke(todo, "selectDay", QDateTime(QDate(2026, 11, 21), QTime(0, 0)))
    r.app.processEvents()
    check("an empty day says so", prop(todo, "visibleTasks") == [] and "Nothing due this day" in visual_texts(todo),
          prop(todo, "visibleTasks"))
    r.find("newTask").setProperty("text", "Water the plants")
    r.fresh_log()
    r.invoke(todo, "addTask")
    r.wait_idle()
    day_ms = int(time.mktime((2026, 11, 21, 0, 0, 0, 0, 0, -1)) * 1000)
    created = [c for c in r.calls() if c[:3] == ["upsert", "task", "--content"]]
    check("a new task in the calendar is due on the day you're looking at",
          created and created[0][created[0].index("--deadline") + 1] == str(day_ms), r.calls())
    month_label = [o for o in visual_items(todo) if o.objectName() == "calendarMonthLabel"][0]
    before = month_label.property("text")
    r.invoke(todo, "showMonth", 1)
    r.app.processEvents()
    check("the month can be changed", month_label.property("text") != before and prop(todo, "shownMonth") == 11,
          (before, month_label.property("text")))
    # An empty day: a short line under the month, not drawn over it.
    r.invoke(todo, "selectDay", QDateTime(QDate(2026, 11, 22), QTime(0, 0)))
    r.app.processEvents()
    empty_label = [o for o in visual_items(todo) if o.objectName() == "dayEmptyLabel"][0]
    grid_bottom = calendar_grid.mapToScene(QPointF(0, calendar_grid.height())).y()
    empty_top = empty_label.mapToScene(QPointF(0, 0)).y()
    check("an empty day's note sits below the month, not over it",
          empty_label.isVisible() and empty_top >= grid_bottom, (empty_top, grid_bottom))
    big_placeholder = [o for o in visual_items(todo) if type(o).__name__ != "QQuickText"
                       and o.metaObject().className().startswith("PlaceholderMessage")]
    check("and the big placeholder stays out of the calendar",
          all(not o.isVisible() for o in big_placeholder), [o.isVisible() for o in big_placeholder])
    r.shot("todo-calendar-empty-day")

    # The TODO tab lights up on hover while it's open (clicking it switches views).
    tab_hover = r.find("todoTabHover")
    def hover(item):
        centre = item.mapToScene(QPointF(item.width() / 2, item.height() / 2))
        QTest.mouseMove(item.window(), QPoint(int(centre.x()), int(centre.y())))
        r.app.processEvents()
    hover(todo_tab)
    check("hovering the open TODO tab highlights it in the accent colour, half transparent",
          tab_hover.isVisible() and abs(tab_hover.property("color").alphaF() - 0.5) < 0.01,
          (tab_hover.isVisible(), tab_hover.property("color")))
    r.shot("todo-tab-hover")
    tabs.setProperty("currentIndex", 0)
    r.app.processEvents()
    hover(todo_tab)
    check("but not while another tab is open", not tab_hover.isVisible())
    tabs.setProperty("currentIndex", 1)
    r.app.processEvents()
    QTest.mouseMove(todo_tab.window(), QPoint(5, int(todo_tab.window().height()) - 5))
    r.app.processEvents()
    check("and not when the mouse is elsewhere", not tab_hover.isVisible())

    # One week: a column per day, hour by hour.
    config_span = r.find("plasmoidConfig").property("config")
    config_span.setProperty("calendarSpan", "week")
    config_span.setProperty("calendarFirstDay", 1)
    r.app.processEvents()
    r.invoke(todo, "selectDay", QDateTime(QDate(2026, 11, 20), QTime(0, 0)))
    r.app.processEvents()
    week_view = [o for o in visual_items(todo) if o.objectName() == "weekView"][0]
    def hour_labels():
        return [o.property("text") for o in sorted(
            [o for o in visual_items(todo) if o.objectName() == "hourLabel" and o.isVisible()],
            key=lambda o: o.mapToScene(QPointF(0, 0)).y())]
    def week_headers():
        return sorted([o for o in visual_items(todo) if o.objectName() == "weekDayHeader" and o.isVisible()],
                      key=lambda o: o.mapToScene(QPointF(0, 0)).x())
    headers = week_headers()
    check("the week view has a column per day, from the first day picked (Monday)",
          week_view.isVisible() and not calendar_grid.isVisible() and len(headers) == 7
          and prop(todo, "weekDaysShown")[0].date() == QDate(2026, 11, 16),
          [h.property("text") for h in headers])
    check("the hours 08:00 to 18:00 by default, both shown, and an all-day band",
          hour_labels() == ["%02d:00" % h for h in range(8, 19)]
          and [o for o in visual_items(todo) if o.objectName() == "bandLabel" and o.isVisible()][0].property("text")
          == "All day", hour_labels())
    cards = [o for o in visual_items(todo) if o.objectName() == "taskCard" and o.isVisible()]
    card = [c for c in cards if prop(c, "task")["id"] == 7]
    friday = headers[4]
    check("a task is a card in its day's column",
          card and abs(card[0].mapToScene(QPointF(0, 0)).x() - friday.mapToScene(QPointF(0, 0)).x()) <= 3,
          (len(cards), card and card[0].mapToScene(QPointF(0, 0)).x(), friday.mapToScene(QPointF(0, 0)).x()))
    r.shot("todo-calendar-week")
    click(card[0])
    popup = r.find("taskExpandPopup")
    check("clicking a card opens the whole task", popup.property("opened") and prop(popup, "task")["id"] == 7,
          popup.property("opened"))
    r.shot("todo-calendar-week-expanded")
    expanded = r.find("expandedTask")
    tick = [o for o in visual_items(expanded) if type(o).__name__ != "QQuickText"
            and o.metaObject().className().startswith("CheckBox")]
    r.fresh_log()
    click(tick[0])
    r.wait_idle()
    check("the opened task works as in the list (ticking it off)",
          any(c[:4] == ["upsert", "block", "--id", "7"] and "status.done" in c[-1] for c in r.calls()), r.calls())
    popup.setProperty("visible", False)
    r.app.processEvents()

    # Tasks with times: each covers its time exactly; overlapping ones side
    # by side; outside the hours shown in bands of their own (or cut to them).
    friday_ms = int(time.mktime((2026, 11, 20, 12, 0, 0, 0, 0, -1)) * 1000)
    saved_tasks = prop(todo, "tasks")
    def timed(id_, title):
        return {"id": id_, "title": title, "deadline": friday_ms, "status": "logseq.property/status.todo",
                "statusTitle": "Todo", "tags": []}
    todo.setProperty("tasks", saved_tasks + [timed(901, "Change battery 08:30 - 11:30"),
                                             timed(902, "Overlap 09:00 - 10:00"), timed(903, "Gym 19:00"),
                                             timed(904, "Early 05:00 - 07:30")])
    config_span.setProperty("calendarWeekDays", "12345")
    config_span.setProperty("calendarDayStart", 7)
    config_span.setProperty("calendarDayEnd", 15)
    r.app.processEvents()
    headers = week_headers()
    check("only the days ticked are shown (Monday to Friday)",
          [d.date().dayOfWeek() for d in prop(todo, "weekDaysShown")] == [1, 2, 3, 4, 5] and len(headers) == 5,
          [h.property("text") for h in headers])
    check("only the hours picked, the last one included (07:00 to 15:00)",
          hour_labels() == ["%02d:00" % h for h in range(7, 16)], hour_labels())
    grid = [o for o in visual_items(todo) if o.objectName() == "hourGrid" and o.isVisible()][0]
    hour_h = prop(week_view, "hourHeight")
    def card_box(id_):
        c = [o for o in visual_items(todo) if o.objectName() == "taskCard" and o.isVisible()
             and prop(o, "task")["id"] == id_]
        if not c:
            return None
        top = c[0].mapToItem(grid, QPointF(0, 0))
        return (top.x(), top.y(), c[0].width(), c[0].height())
    battery, overlap, early = card_box(901), card_box(902), card_box(904)
    check("08:30 - 11:30 covers exactly half past eight to half past eleven",
          battery and abs(battery[1] - (1.5 * hour_h + 1)) < 1 and abs(battery[3] - (3 * hour_h - 2)) < 1,
          (battery, hour_h))
    check("an overlapping task sits beside it, each half as wide",
          overlap and abs(overlap[1] - (2 * hour_h + 1)) < 1 and overlap[0] > battery[0]
          and abs(overlap[2] - battery[2]) < 2 and battery[2] < prop(week_view, "columnWidth") / 2,
          (battery, overlap))
    check("a task that starts before the hours shown is cut to them",
          early and abs(early[1] - 1) < 1 and abs(early[3] - (0.5 * hour_h - 2)) < 1, early)
    later = [o for o in visual_items(todo) if o.objectName() == "bandLabel" and o.isVisible()
             and o.property("text") == "Later"]
    check("a task after the hours shown is in the Later band", later and card_box(903) is not None
          and card_box(903)[1] > grid.height(), card_box(903))
    r.shot("todo-calendar-week-times")
    # The views can be switched from the widget; the setting follows.
    click([o for o in visual_items(todo) if o.objectName() == "span-day"][0])
    check("the day button shows one day, and the setting follows",
          prop(todo, "calendarSpan") == "day" and config_span.property("calendarSpan") == "day"
          and not week_headers(), config_span.property("calendarSpan"))
    battery = card_box(901)
    check("in the day view the task takes the whole width, at the same time",
          battery and battery[2] > prop(week_view, "columnWidth") * 0.45 and abs(battery[1] - (1.5 * hour_h + 1)) < 1
          and prop(week_view, "columnWidth") > 300, (battery, prop(week_view, "columnWidth")))
    r.shot("todo-calendar-day-times")
    click([o for o in visual_items(todo) if o.objectName() == "span-month"][0])
    check("the month button shows the month", calendar_grid.isVisible() and not week_view.isVisible()
          and config_span.property("calendarSpan") == "month")
    click([o for o in visual_items(todo) if o.objectName() == "span-week"][0])
    check("and the week button the week", week_view.isVisible() and config_span.property("calendarSpan") == "week")
    todo.setProperty("tasks", saved_tasks)
    r.app.processEvents()
    config_span.setProperty("calendarFirstDay", 0)
    r.app.processEvents()
    check("weeks can start on Sunday", prop(todo, "weekDaysShown")[0].date() == QDate(2026, 11, 16)
          and prop(calendar_grid, "firstDayOfWeek") == 0, prop(todo, "weekDaysShown"))
    r.invoke(todo, "step", 1)
    r.app.processEvents()
    check("next goes a week on", prop(todo, "selectedDay").date() == QDate(2026, 11, 27), prop(todo, "selectedDay"))

    # One day, hour by hour.
    config_span.setProperty("calendarSpan", "day")
    r.app.processEvents()
    r.invoke(todo, "selectDay", QDateTime(QDate(2026, 11, 20), QTime(0, 0)))
    r.app.processEvents()
    check("the day view: the hours picked, with the day's all-day task in its band",
          hour_labels() == ["%02d:00" % h for h in range(7, 16)] and week_view.isVisible()
          and not calendar_grid.isVisible() and not week_headers()
          and [prop(c, "task")["id"] for c in visual_items(todo) if c.objectName() == "taskCard" and c.isVisible()] == [7],
          hour_labels())
    r.shot("todo-calendar-day")
    r.invoke(todo, "step", -1)
    r.app.processEvents()
    check("previous goes a day back", prop(todo, "selectedDay").date() == QDate(2026, 11, 19))
    for key, value in (("calendarSpan", "month"), ("calendarFirstDay", -1), ("calendarWeekDays", "0123456"),
                       ("calendarDayStart", 8), ("calendarDayEnd", 18)):
        config_span.setProperty(key, value)
    r.app.processEvents()
    check("back to the month", calendar_grid.isVisible() and not week_view.isVisible())
    click(todo_tab)
    check("clicking TODO again goes back to the list", not prop(todo, "calendarMode")
          and len(prop(todo, "visibleTasks")) >= 1)
    config = r.find("plasmoidConfig").property("config")
    check("the view last used is remembered", config.property("lastTodoView") == "list")
    full = r.find("full")
    for setting, last, expected in (("list", "calendar", False), ("calendar", "list", True),
                                    ("last", "calendar", True), ("last", "list", False)):
        config.setProperty("todoView", setting)
        config.setProperty("lastTodoView", last)
        result = QMetaObject.invokeMethod(full, "initialTodoCalendar", Qt.DirectConnection, Q_RETURN_ARG("QVariant"))
        check("TODO opens as %s with \"%s\" (last used: %s)" % ("calendar" if expected else "list", setting, last),
              result == expected, result)
    config.setProperty("todoView", "list")
    config.setProperty("lastTodoView", "list")
    # Setup takes the date locale from the helper (KDE's Region & Language file).
    kde_config = tempfile.mkdtemp()
    with open(os.path.join(kde_config, "plasma-localerc"), "w") as f:
        f.write("[Formats]\nLC_TIME=cs_CZ.UTF-8\n")
    saved = {k: os.environ.get(k) for k in ("XDG_CONFIG_HOME", "LC_ALL")}
    os.environ["XDG_CONFIG_HOME"], os.environ["LC_ALL"] = kde_config, ""
    r.backend.setProperty("systemTimeLocale", "")
    os.environ["FAKE_MODE"] = "normal"
    r.invoke(full, "runSetup")
    r.wait_idle()
    check("setup learns the system's date locale", r.backend.property("systemTimeLocale") == "cs_CZ",
          r.backend.property("systemTimeLocale"))
    for k, v in saved.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v
    # The settings page's choices, from logic.js.
    comp = QQmlComponent(r.engine)
    comp.setData(b'import QtQuick\nimport "logic.js" as Logic\nQtObject { property var opts: '
                 b'Logic.dateFormatOptions("Like the system", "Custom pattern") }',
                 QUrl.fromLocalFile(os.path.join(ROOT, "package/contents/ui/x.qml")))
    obj = comp.create()
    opts = obj.property("opts").toVariant() if hasattr(obj.property("opts"), "toVariant") else obj.property("opts")
    check("settings offer the date formats, labelled by example",
          [(o["value"], o["text"]) for o in opts] == [
              ("system", "Like the system"), ("iso", "2026-11-18"), ("dmy-dots", "18.11.2026"),
              ("dmy-slashes", "18/11/2026"), ("mdy", "11/18/2026"), ("custom", "Custom pattern")], opts)
    # Hours in the day and week views come from the time in a task's title.
    def logic_value(expression):
        comp = QQmlComponent(r.engine)
        comp.setData(('import QtQuick\nimport "logic.js" as Logic\nQtObject { property var out: {'
                      ' var d = new Date(2026, 10, 20).getTime();'
                      ' var tasks = [{id: 1, title: "Standup 07:30", deadline: d},'
                      ' {id: 2, title: "Call 14:00 - 15:00", deadline: d}, {id: 3, title: "Whole day", deadline: d},'
                      ' {id: 4, title: "Late 21:15", deadline: d}, {id: 5, title: "Next day 10:00", deadline: d + 86400000}];'
                      ' return ' + expression + '; } }').encode(),
                     QUrl.fromLocalFile(os.path.join(ROOT, "package/contents/ui/y.qml")))
        obj = comp.create()
        if obj is None:
            return comp.errorString()
        out = obj.property("out")
        out = out.toVariant() if hasattr(out, "toVariant") else out
        def norm(x):
            if isinstance(x, float) and x == int(x):
                return int(x)
            if isinstance(x, list):
                return [norm(y) for y in x]
            return x
        return norm(out)
    out = logic_value('(function (t) { return [t.allDay, t.earlier, t.later].map(function (l) {'
                      ' return l.map(function (x) { return x.id; }); }).concat([t.items.map(function (i) {'
                      ' return [i.task.id, i.top, i.height, i.lane, i.lanes]; })]); })'
                      '(Logic.dayTimeline(tasks.slice(0, 4), {start: 8, end: 18}))')
    check("a day: all-day tasks, tasks wholly before or after the hours, and the rest by their time",
          out == [[3], [1], [4], [[2, 6, 1, 0, 1]]], out)
    out = logic_value('Logic.dayTimeline([{id: 1, title: "A 09:00 - 11:00"}, {id: 2, title: "B 09:30 - 10:00"},'
                      ' {id: 3, title: "C 10:30 - 12:00"}, {id: 4, title: "D 13:00"},'
                      ' {id: 5, title: "Night 22:00 - 01:00"}], {start: 9, end: 23}).items'
                      '.map(function (i) { return [i.task.id, i.top, i.height, i.lane, i.lanes]; })')
    check("overlapping tasks share lanes; a single time is half an hour; past midnight ends at midnight",
          out == [[1, 0, 2, 0, 2], [2, 0.5, 0.5, 1, 2], [3, 1.5, 1.5, 1, 2], [4, 4, 0.5, 0, 1],
                  [5, 13, 2, 0, 1]], out)
    out = logic_value('[Logic.hourRange({start: 7, end: 15}), Logic.hourRange({start: 9, end: 3}),'
                      ' Logic.hourRange({start: 8, end: 24})].map(function (r) { return [r.start, r.end, r.count]; })')
    check("both hours are shown; an end before the start shows one hour",
          out == [[7, 15, 9], [9, 9, 1], [8, 23, 16]], out)
    out = logic_value('[Logic.shownWeekDays(new Date(2026, 10, 20), 1, "135"),'
                      ' Logic.shownWeekDays(new Date(2026, 10, 20), 0, "")]'
                      '.map(function (days) { return days.map(function (x) { return x.getDate(); }); })')
    check("the week's days: only those ticked, from the first day; none ticked shows all",
          out == [[16, 18, 20], [15, 16, 17, 18, 19, 20, 21]], out)
    # The Calendar settings page (Plasma's form layout swapped for a plain
    # column, since only Plasma has it).
    with open(os.path.join(ROOT, "package/contents/ui/configCalendar.qml"), encoding="utf-8") as f:
        source = f.read()
    source = source.replace("import org.kde.kcmutils as KCM\n", "").replace("KCM.SimpleKCM {", "Item {")
    source = source.replace("Kirigami.FormLayout {", "ColumnLayout {")
    source = "\n".join(l for l in source.split("\n") if "Kirigami.FormData." not in l)
    comp = QQmlComponent(r.engine)
    comp.setData(source.encode(), QUrl.fromLocalFile(os.path.join(ROOT, "package/contents/ui/configCalendarTest.qml")))
    settings = comp.create()
    check("the Calendar settings page loads", settings is not None, comp.errorString())
    with open(os.path.join(ROOT, "package/contents/ui/configGeneral.qml"), encoding="utf-8") as f:
        general = f.read()
    check("the calendar view settings moved there from General",
          "cfg_todoView" not in general and "cfg_calendarSpan" not in general
          and all(("cfg_" + k) in source for k in ("todoView", "calendarSpan", "calendarFirstDay", "calendarWeekDays",
                                                   "calendarDayStart", "calendarDayEnd", "calendarSync")))
    if settings is not None:
        # Let its own helper calls (the region, the graphs) finish first.
        deadline = time.time() + 15
        while time.time() < deadline and any(c.property("busy") for c in settings.children()
                                             if c.property("busy") is not None):
            r.app.processEvents()
            time.sleep(0.05)
        r.app.processEvents()
        settings.setProperty("regionLocale", "cs_CZ")
        settings.setProperty("cfg_calendarFirstDay", -1)
        r.app.processEvents()
        first_box = settings.findChild(QObject, "firstDayBox")
        first_model = first_box.property("model")
        first_model = first_model.toVariant() if hasattr(first_model, "toVariant") else first_model
        check("\"Weeks start on\" offers the region's day first, then the seven days",
              len(first_model) == 8 and first_model[0]["value"] == -1 and "pond" in first_model[0]["text"]
              and int(first_model[1]["value"]) == 1, first_model)
        boxes = [o for o in settings.findChild(QObject, "weekDayBoxes").childItems()
                 if o.property("checkState") is not None]
        check("a tick box per day, in order from the first day", len(boxes) == 7
              and boxes[0].property("text") == QLocale("cs_CZ").dayName(1, QLocale.FormatType.ShortFormat),
              [b.property("text") for b in boxes])
        settings.setProperty("cfg_calendarWeekDays", "1")
        r.app.processEvents()
        check("the last day ticked can't be unticked", not boxes[0].property("enabled"))
        settings.setProperty("cfg_calendarWeekDays", "0123456")
        r.app.processEvents()
        r.invoke(settings, "setDayShown", 6, False)
        r.invoke(settings, "setDayShown", 0, False)
        check("unticking days leaves the others", settings.property("cfg_calendarWeekDays") == "12345",
              settings.property("cfg_calendarWeekDays"))
        start_box = settings.findChild(QObject, "dayStartBox")
        end_box = settings.findChild(QObject, "dayEndBox")
        settings.setProperty("cfg_calendarDayStart", 9)
        settings.setProperty("cfg_calendarDayEnd", 17)
        r.app.processEvents()
        check("the hours can't cross", start_box.property("to") == 17 and end_box.property("from") == 9
              and start_box.property("displayText") == "09:00", (start_box.property("to"), end_box.property("from"),
                                                                start_box.property("displayText")))
        settings.deleteLater()
    out = logic_value('["urgent", "high", "medium", "low", "backlog", ""].map(Logic.priorityTone)')
    check("cards take their priority's colour", out == ["negative", "negative", "neutral", "disabled", "text", ""], out)
    r.backend.setProperty("dateFormat", "system")
    r.backend.setProperty("customDateFormat", "")
    todo.setProperty("filterValue", "open")
    tabs.setProperty("currentIndex", 0)

    # ===================== security =====================
    import http.server, socketserver, threading
    from PySide6.QtGui import QDesktopServices

    # 18. Hostile note content never makes Plasma fetch anything.
    hits = []
    class Pixel(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            hits.append(self.path)
            self.send_response(404)
            self.end_headers()
        def log_message(self, *a):
            pass
    pixel = socketserver.TCPServer(("127.0.0.1", 0), Pixel)
    threading.Thread(target=pixel.serve_forever, daemon=True).start()
    os.environ["FAKE_PIXEL"] = "http://127.0.0.1:%d" % pixel.server_address[1]
    os.environ["FAKE_MODE"] = "evil"
    tabs.setProperty("currentIndex", 0)
    r.invoke(journal, "refresh")
    r.wait_idle()
    tabs.setProperty("currentIndex", 1)
    todo.setProperty("statuses", [])
    r.invoke(todo, "refresh")
    r.wait_idle()
    todo.setProperty("tagFilterId", 60)  # show the hostile tag title in the dropdown
    tabs.setProperty("currentIndex", 2)
    r.invoke(pages, "open", "Hostile")
    r.wait_idle()
    deadline = time.time() + 2
    while time.time() < deadline:
        r.app.processEvents()
        time.sleep(0.02)
    check("hostile content triggers no network requests", hits == [], hits)
    check("hostile content was actually displayed", len(prop(journal, "blocks")) == 2,
          prop(journal, "blocks"))
    tabs.setProperty("currentIndex", 1)
    r.shot("security-hostile-todo")
    tabs.setProperty("currentIndex", 0)
    r.shot("security-hostile-journal")
    os.environ["FAKE_MODE"] = "normal"
    todo.setProperty("tagFilterId", -1)
    todo.setProperty("statuses", [])

    # 19. Only web and mail links open; others are blocked with a notice.
    opened = []
    class UrlSink(QObject):
        @Slot(QUrl)
        def handle(self, url):
            opened.append(url.toString())
    sink = UrlSink()
    for scheme in ("https", "http", "file", "mailto", "steam"):
        QDesktopServices.setUrlHandler(scheme, sink, "handle")
    banner = r.find("banner")
    r.invoke(full, "handleLink", "file:///home/someone/run.desktop")
    r.invoke(full, "handleLink", "steam://run/1")
    r.app.processEvents()
    check("file: and app links are blocked", opened == [], opened)
    check("blocked link is reported", "Blocked" in banner.property("text"), banner.property("text"))
    r.invoke(full, "handleLink", "https://example.org/x")
    r.invoke(full, "handleLink", "mailto:me@example.org")
    r.app.processEvents()
    check("web and mail links still open", opened == ["https://example.org/x", "mailto:me@example.org"],
          opened)

    # 20. Requests travel in the environment, not on the command line.
    marker = "Very private note 7f3a"
    DataSource.history.clear()
    tabs.setProperty("currentIndex", 0)
    r.invoke(r.backend, "call", "append", {"text": marker, "page": ""}, None)
    r.wait_idle()
    sent = [c for c in DataSource.history if "append" in urllib.parse.unquote(c)]
    check("request found in the command Plasma runs", len(sent) == 1, DataSource.history)
    if sent:
        after_exec = sent[0].split("; exec ", 1)[1]
        check("helper command line carries no request data",
              "LOGSEQ_WIDGET_REQUEST" not in after_exec and "%" not in after_exec, after_exec)
        check("request is exported to the environment", "export LOGSEQ_WIDGET_REQUEST=" in sent[0])
    check("the note itself still reached Logseq",
          any(c[:2] == ["upsert", "block"] and marker in c for c in r.calls()))

    # 21. Background process maintenance.
    r.backend.setProperty("idleSeconds", 1)
    r.backend.setProperty("backgroundIdleSeconds", 1)
    def settle(seconds):
        deadline = time.time() + seconds
        while time.time() < deadline:
            r.app.processEvents()
            time.sleep(0.02)
        r.wait_idle()
    os.environ["FAKE_SERVER"], os.environ["FAKE_SYNC"] = "cli", "stopped"
    r.fresh_log()
    r.invoke(journal, "refresh")
    r.wait_idle()
    settle(2.5)
    check("idle CLI process is stopped", ["server", "stop"] in [c[:2] for c in r.calls()], r.calls())
    os.environ["FAKE_SERVER"] = "electron"
    r.fresh_log()
    r.invoke(journal, "refresh")
    settle(2.5)
    check("Logseq Desktop's process is never stopped",
          ["server", "stop"] not in [c[:2] for c in r.calls()], r.calls())
    os.environ["FAKE_SERVER"], os.environ["FAKE_SYNC"] = "cli", "open"
    r.fresh_log()
    r.invoke(journal, "refresh")
    settle(2.5)
    check("a process that is syncing is left running",
          ["server", "stop"] not in [c[:2] for c in r.calls()], r.calls())
    os.environ["FAKE_SERVER"], os.environ["FAKE_SYNC"] = "none", "stopped"
    r.fresh_log()
    r.backend.setProperty("backgroundSync", True)
    settle(2.5)
    check("background sync starts sync", ["sync", "start"] in [c[:2] for c in r.calls()], r.calls())
    r.backend.setProperty("backgroundSync", False)
    settle(2.5)
    before = r.backend.property("lastUserActivity")
    r.backend.setProperty("backgroundMode", True)
    r.invoke(journal, "refresh")
    r.backend.setProperty("backgroundMode", False)
    r.wait_idle()
    check("background refreshes don't count as use",
          r.backend.property("lastUserActivity") == before)
    # The keeper starts background sync on its own, with no request from the
    # widget's main view (as for a panel widget never opened since login).
    r.backend.setProperty("backgroundSync", False)
    settle(2.5)
    os.environ["FAKE_SERVER"], os.environ["FAKE_SYNC"] = "none", "stopped"
    r.fresh_log()
    r.backend.setProperty("lastUserActivity", 0)
    r.backend.setProperty("_needsMaintenance", False)
    keeper = r.find("keeper")
    r.backend.setProperty("backgroundSync", True)   # this alone triggers one maintenance run
    settle(2.5)
    r.fresh_log()                         # so only the keeper's run is counted
    keeper.setProperty("active", True)
    settle(4)
    check("sync keeper starts background sync without the main view",
          ["sync", "start"] in [c[:2] for c in r.calls()], r.calls())
    keeper.setProperty("active", False)
    r.backend.setProperty("backgroundSync", False)
    settle(2.5)
    for k in ("FAKE_SERVER", "FAKE_SYNC"):
        os.environ.pop(k, None)
    r.backend.setProperty("idleSeconds", 120)
    r.backend.setProperty("backgroundIdleSeconds", 5)

    # ---- The KDE calendar ----------------------------------------------------
    cal = r.find("calendarKeeper")
    ics = os.path.join(os.environ["XDG_DATA_HOME"], "logseq-db-widget", "logseq-tasks.ics")

    def ics_text():
        try:
            with open(ics, encoding="utf-8") as f:
                return f.read().replace("\r\n ", "")
        except OSError:
            return ""

    os.environ["FAKE_MODE"] = "calendar"
    r.fresh_log()
    banner = r.find("banner")
    banner.setProperty("visible", False)
    cal.setProperty("graphs", ["work", "personal"])
    settle(1)
    check("the calendar stays off until it's turned on", not os.path.exists(ics), r.calls())
    cal.setProperty("syncEnabled", True)
    settle(4)
    text = ics_text()
    check("turned on: tasks with a due date from both graphs are in the calendar file",
          "SUMMARY:all-day task" in text and "SUMMARY:personal errand" in text, text[:300])
    check("tasks without a due date are not", "no due date" not in text and text.count("BEGIN:VTODO") == 5,
          text.count("BEGIN:VTODO"))
    check("the calendar works quietly", not banner.property("visible"), banner.property("text"))
    cal.setProperty("graphs", ["personal"])
    settle(4)
    text = ics_text()
    check("a graph unticked in the settings leaves the calendar",
          "personal errand" in text and "all-day task" not in text, text[:300])
    r.fresh_log()
    cal.setProperty("syncEnabled", False)
    settle(4)
    check("turned off: the calendar is emptied, without running Logseq",
          os.path.exists(ics) and "BEGIN:VTODO" not in ics_text() and r.calls() == [], r.calls())
    os.environ["FAKE_MODE"] = "normal"

    for _ in range(20):  # flush any late warnings
        r.app.processEvents()
        time.sleep(0.01)

    ok = True
    for name, passed, detail in checks:
        ok &= passed
        print("%s  %s%s" % ("PASS" if passed else "FAIL", name, "" if passed else "   -> %r" % (detail,)))
    if r.problems:
        ok = False
        print("\nQML warnings from widget files:")
        for p in r.problems:
            print("  " + p)
    print("\n%s" % ("ALL UI CHECKS PASSED" if ok else "UI CHECKS FAILED"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
