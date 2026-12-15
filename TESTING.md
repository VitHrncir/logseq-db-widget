# Testing the widget on real machines

The automated tests (`tests/`) run the real code against a fake Logseq CLI and a stand-in for Plasma. They can't cover real Plasma versions, real Logseq builds, systemd, networks or other distributions. This list is for that.

## Before every round

```sh
python3 tools/purge-logseq-widget.py --dry-run   # see what would go
python3 tools/purge-logseq-widget.py             # clean slate (asks first)
kpackagetool6 -t Plasma/Applet -i bin/logseq-db.plasmoid   # or: -i package
systemctl --user restart plasma-plasmashell
```

While testing, keep two terminals open:

```sh
tail -f ~/.cache/logseq-db-widget/helper.log
watch -n 10 python3 tools/logseq-sync-sessions.py --list
```

The sessions list shows each Logseq database process, who started it (`cli` or `electron`) and its sync state. Each `decision:` line in the log says what the widget decided and why, for example `maintain: decision: none, desktop-open (background sync on)`.

## The machine matrix

Record for each machine: distribution and version, `plasmashell --version`, Logseq version, how Logseq is installed (AppImage, distribution package, AUR, Flatpak), and whether the graph is local, synced, or synced with end-to-end encryption.

- **Fedora** (current release), **Arch**, **Kubuntu 25.04 or later**, **openSUSE Tumbleweed**. Kubuntu 24.04 LTS ships Plasma 5, which the widget doesn't support.
- At least one non-AppImage install. On Arch, an AUR package that runs Logseq with the system Electron is the most useful, because it exercises a different desktop-detection path.
- Flatpak Logseq is untested territory; note what happens.

## Background sync (highest priority)

Sync state words used below: `open` means connected; `closed` means a sync client exists but is disconnected or reconnecting; `stopped` and `inactive` mean no sync is running.

1. **Logseq Desktop is never interrupted.** With "Keep syncing" off, open Logseq Desktop, use the widget, then keep working in Logseq for 5 minutes. The log should show `maintain` with reason `desktop-open`, and Logseq should never show a database or connection error.
2. **The case that used to break.** Close Logseq Desktop. Use the widget so it starts its own database process (owner `cli` in the sessions list). Open Logseq Desktop again, which reuses that process. Work in Logseq for 5 minutes, especially with a *local-only* graph. Expected: nothing stops; the log shows `desktop-open`. Previously the widget could stop the database under the app here.
3. **Idle stop.** Logseq Desktop closed, "Keep syncing" off: use the widget, then leave it. The CLI's process should disappear about 2 minutes later (log: `stopped idle process`). A background refresh alone should stop it again a few seconds after it finishes.
4. **Keep syncing after a reboot, panel placement.** Put the widget in a panel, turn "Keep syncing" on, reboot, and *don't* open the widget. Within about a minute of logging in, the sessions list should show a `cli` process with sync `open`. Edit something on another device; it should reach this machine's graph without Logseq Desktop running.
5. **Same on the desktop**, with the widget placed on the desktop instead.
   Also with the widget in active use: with Logseq Desktop closed and "Keep syncing" on, add a few blocks in a row. Sync should start within seconds of the first one (log: `maintain: decision: sync-started`), and the marker should reach "Synced to the cloud" without opening Logseq.
6. **Hours of background sync.** With Logseq Desktop closed and "Keep syncing" on, leave the machine for more than 2 hours, including at least one suspend and resume or network drop. Afterwards the marker should still reach "Synced to the cloud" after a change, and Logseq's log should show no long run of failing reconnects:

   ```sh
   grep -h "ws-reconnect-scheduled" ~/logseq/graphs/*/db-worker-node-*.log | tail -3   # attempt numbers should stay small
   grep decision ~/.cache/logseq-db-widget/helper.log | tail -5                        # "login-renewed" every few minutes
   ```

7. **Sleep during a connection attempt.** With Logseq Desktop closed and "Keep syncing" on, suspend the computer while sync is connecting (for example right after resume from a previous suspend, or with the network flapping), then wake it. Within about ten minutes the marker should return to "Synced to the cloud" without opening Logseq; the widget's log shows `maintain: sync has been disconnected for N min; restarting it`. Logseq's own log may show `db-sync/connect!` with no `ws-closed` or `ws-reconnect` after it until the restart.
8. **Network drop.** With sync running (either way), disconnect the network for 2 minutes, then reconnect. While offline the state should read `closed`, and the widget must neither stop the process nor start a second sync. After reconnecting it should return to `open` by itself. Also try suspend and resume.
9. **Login problems surface.** With "Keep syncing" on, sign out in Logseq Desktop, which also signs the CLI out. The widget should show one "Background sync:" error, not one every few minutes. Sign back in; the error should not return.
10. **Encrypted graph.** Open Logseq Desktop signed in for a few minutes, close it, then save the password with `python3 tools/logseq-sync-sessions.py --set-e2ee-password`. "Keep syncing" should then start sync without asking. Check that the password is not echoed while you type. Run `secret-tool lookup service "Logseq E2EE" account logseq-encrypted-password`: it prints the saved (encrypted) entry. Also try it on a graph downloaded from sync on a fresh install (the case 0.23.0 and earlier silently failed), and with a wrong password: "not this account's encryption password", and sync isn't started.
11. **A new sign-in invalidates the saved password.** After step 8, sign out and back in to Logseq Desktop, then close it. Background sync should report "Logseq can't unlock your saved encryption password" (Logseq's code `decrypt-text-by-text-password`), once. Running `--set-e2ee-password` again should fix it. Note whether Logseq Desktop asked for the password when you signed back in.
12. **Plasma restarts.** Run `systemctl --user restart plasma-plasmashell` with "Keep syncing" on. Processes the widget started live in Plasma's service and are expected to be stopped with it. Sync should be running again within about a minute.
13. **A session you started yourself.** Start sync from a terminal (`sync start`), with "Keep syncing" *off*. The widget must leave it alone (reason `syncing`). Then close that terminal: does the process survive? Record the answer; it depends on how your desktop runs terminal sessions.
14. **Two instances, different settings.** One instance with "Keep syncing" on and one with it off, same graph. Sync should stay up; the "off" instance must not stop it.
15. **How long `sync start` takes** the first time on a large graph. If it takes longer than 3 minutes, the widget reports a timeout even though sync may still start; note it.
16. **Desktop detection on each install type.** With Logseq Desktop open, run:

    ```sh
    python3 ~/.local/share/plasma/plasmoids/io.github.logseqdbwidget/contents/code/logseq_helper.py '{"op": "maintain"}'
    ```

    The answer must contain `"reason": "desktop-open"`. With Logseq closed it must not. If it's wrong for an install type, `ps -o args= -u $USER | grep -i logseq` shows what the process looks like.

## Data safety

1. **Updating Logseq while it is open.** With Logseq Desktop running, replace the AppImage file with a different Logseq version (keep the same file name). The widget should show "Logseq Desktop is running a different Logseq version..." and do nothing else; Logseq Desktop must keep working, and `python3 tools/logseq-sync-sessions.py --list` should say the process "runs a different Logseq version" without querying it. After restarting Logseq Desktop, the widget should work again. Check `~/logseq/graphs/*/db-worker-node-*.log` for unexpected shutdowns around that time.
2. **Edit conflict.** Open a block's editor in the widget, change the same block in Logseq Desktop, then save in the widget: the save should be refused with "This block changed while you were editing it", and Logseq's version should be intact.
3. **Two instances.** With two widget instances on the same graph, add blocks quickly in one while the other sits idle with "Keep syncing" off. No change should report "Not saved".
4. **Search index build.** With a large graph, close Logseq Desktop, use the widget (so it starts its own process), open Logseq Desktop, run "Rebuild search index" from the command palette and close Logseq while it shows "Indexing". The widget's log should show `graph-busy` instead of `stopped` until the build is done, and the next Logseq start should not re-index.
5. **Two AppImages.** Set the widget's AppImage path to a different Logseq file than the one you run. The widget should show "The widget is set to use ... but Logseq Desktop last ran from ..." and do nothing else.
6. **Old copies.** After an update with Logseq Desktop closed, `ls ~/.cache/logseq-db-widget` should show the old `appimage-...` folder only while a process started from it is still running.

## Everything else

- **First start:** the setup screen, unpacking time, and that the widget works with Logseq Desktop closed.
- **Graph choice:** one graph (picked automatically) and several (chooser appears).
- **Journal:** your date format; adding blocks and tasks; `#tags` (new, existing, `#[[two words]]`); a tag named like an existing page.
- **TODO:** tag filter; your own statuses and priorities appear in the menus within one refresh; deleting a task.
- **A task's details line:** reads "Todo · High · Due ..." with dots between status, priority and due date; an unset priority or due date always shows as "Set priority" / "Set due date", and nothing on the line moves when the pointer passes over the task. Clicking the due date opens the calendar on that date (without the Due/Scheduled choice); picking a day changes it, "No date" removes it, and the task (and the KDE calendar, if on) updates. In a narrow panel popup the line wraps cleanly, without a dot at the start of a line and without flickering.
- **Tags in a new task's text:** add "Find a connector that can carry 100A #R&D" in the TODO tab. The task is titled "Find a connector that can carry 100A" and shows #R&D as a tag (created if it was new); the same with two tags, a `#[[two words]]` tag, and with a tag filter active (tagged once). A journal block with a #tag keeps it in its text.
- **Your own priorities:** add a priority in Logseq (such as "backlog"). After a refresh it is in the **!** menu for new tasks and in a task's priority menu; setting it either way shows it on the task, and it stays in the menus when Logseq is briefly unreachable.
- **Adding a task:** the four buttons sit next to the field in a panel popup and on the desktop, without the row overflowing. The date picker starts weeks on your region's first weekday and stays inside the widget; a task added with a due date shows "Due ..." (and, with the calendar on, appears in the KDE calendar); one added as Scheduled shows "Scheduled ...". The **#** list puts the viewed tag first and the others alphabetically; picking one or typing a new one and pressing Enter puts it in the text, and the new task gets the tag (a new tag is created).
- **Pages:** pinned pages; a page that doesn't exist yet; clicking `[[links]]`.
- **Sync marker:** with Logseq Desktop open and a synced graph, add a block: "Saving…", then "Synced to the cloud". Disconnect the network and add another: "Saved locally, not synced" (hover says offline), then "Synced" again after reconnecting (click to check sooner). With Logseq closed and background sync off: "Saved locally, not synced", with the reason on hover. A local-only graph: "this graph doesn't sync".
- **Dates:** in System Settings, Region & Language, set the language to American English and the date format (Time) to another region, such as Czech or German. With "Due dates" on "Like the system", a task's due date should use that region's format (`20.11.26`), not `11/20/26`. Try each fixed format and a custom pattern such as `ddd d MMMM yyyy`; the settings page should preview the custom pattern as you type.
- **TODO calendar view:** open the TODO tab and click it again: a month calendar replaces the list (the tab's icon changes). Days with due tasks have a dot, red for overdue; clicking a day lists its tasks, which can be ticked off (the dot turns hollow when "All tasks" is chosen) or moved with their due date (the dot moves). Add a task with no date picked: it's due on the selected day. Click the tab again: back to the list. Set **TODO opens as** to Calendar, and to The view used last, and reopen the popup or restart Plasma to see each take effect. Pick a day with nothing due: a short "Nothing due this day" appears under the month, and nothing is drawn over the month even in a small popup. Hover over the open TODO tab: it turns half-transparent accent colour; on another tab, hovering it doesn't. The calendar settings are now on the **Calendar** settings page, under **Calendar view** (and no longer under General). Set **Calendar shows** to One week: a column per day, hour by hour; tasks are cards in their priority's colour, and clicking one opens the full task (tick it off or change its priority there). The arrows move a week. Add a task due this week titled "Test 08:30 - 11:30": its card starts halfway through the 08:00 row and ends halfway through the 11:00 row. Add "Overlap 09:00 - 10:00" on the same day: the two sit side by side. Untick Saturday and Sunday under **Days in the week view**: five columns. Set **Weeks start on** to Sunday: the week, the month and the date pickers all start on Sunday; set it back to the region's. Set **Hours in the day and week views** to 07:00 to 15:00: rows 07:00 to 15:00 are shown, both included. A task at "Gym 19:00" is in the "Later" band. Click the day, week and month buttons next to "Today": the view changes, and **Calendar shows** in the settings follows. In the day view, the cards take the full width at the same times. The arrows move a day.
- **Copying text:** on a pinned page, write a block `` `sudo dnf upgrade --refresh` ``. In the widget, drag across part of it: it highlights; Ctrl+C and paste into a terminal gives just that part. Right-click with nothing selected, **Copy all**: the terminal gets the command without backticks. Clicking a link still opens it; scrolling the list with the wheel still works over text.
- **Times in the KDE calendar:** with the calendar on for the graph, give a task a due date and "Dentist 14:00 - 15:30" as its title (typed in Logseq): the clock's calendar shows "Dentist" from 14:00 to 15:30 on that day. In the widget, the due-date picker shows All day and two time fields; set 9:00 to 10:30 and **Set**: the title gets "09:00 - 10:30" and the calendar moves it. Tick All day and Set: the time leaves the title and the entry is all day again. Turn the calendar off: the pickers show no time fields, and picking a day closes them straight away.
- **KDE calendar:** turn on Calendar in the settings and tick two graphs. Add `~/.local/share/logseq-db-widget/logseq-tasks.ics` in Merkuro or KOrganizer as a read-only iCal Calendar File, and turn on Calendar Events in the clock's settings. Check: a task with a due date appears on its day in the clock's calendar (with its time, if it has one); a task with only a scheduled date, or none, does not; marking a task done in the widget shows it as completed within a few seconds; giving a task a due date in Logseq shows it after the next refresh; unticking a graph removes its tasks; turning the setting off empties the calendar. With Logseq Desktop closed, `helper.log` should show the widget stopping any Logseq process it started only to read a graph.
- **Safety:** a note with an image link must not load the image; a `file://` link must be blocked with a message.
- **Updating Logseq:** replace the AppImage; the next start should unpack the new version and delete the old copy in `~/.cache/logseq-db-widget`.
- **Logseq's launcher:** after Logseq Desktop has started once, `grep exec ~/.local/bin/logseq` should name your AppImage, and the widget's log (`helper.log`) should keep showing commands run from `~/.cache/logseq-db-widget/appimage-...`, never `run: /home/.../.local/bin/logseq`.

## When reporting a problem

Include the machine details above, the relevant part of `~/.cache/logseq-db-widget/helper.log` (it never contains note text), the output of `python3 tools/logseq-sync-sessions.py --list`, and anything from `journalctl --user -b | grep -i logseq`.
