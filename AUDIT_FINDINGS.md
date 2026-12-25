# Final audit: what was found

One list for the last deep audit of the server, the app, the robot and how they talk, started
2026-12-25 on top of `sandy-task-review-privacy-consent`. A finding enters here only with a
failing test or a reproduced run. Fixed ones name their commit subject; the file goes when
nothing is open. Security details of a hole still open are never written here.

## Open

(nothing proven and unfixed)

## Being checked

Nothing: the server, the app, the robot and the contract between them (routes, methods, keys,
error codes, the sockets' frames, the robot's commands) are read whole. The app's fixes were seen
failing first on GitHub (run 51702379149: these tests failed, the rest passed).

## Fixed

| Where | What went wrong | Commit |
|---|---|---|
| Reminders | A snooze or new time given while the reminder rang was lost; a push tried twice kept the next snooze silent on the robot | Fix a reminder moved while it rings being settled over |
| Chat | Stopping a line her memory never got cut the reply before it | Fix a stop cutting the reply before the one it stopped |
| Pages | After his midnight a page kept yesterday's numbers | Fix a page staying on yesterday after his midnight |
| Photos | A photo with no name was titled with the universal hour | Fix the hour in the name of a photo with no name |
| Email | A task's result could be emailed twice | Fix one result emailed twice |
| Server | A wrong secret that is not ASCII answered 500 | Fix a secret that is not ASCII answering an error |
| Browser machine | A command naming its method twice was judged by one name and passed on whole | Fix a command said two ways reaching the page |
| Browser machine | Its Heroku key was described as made by the owner's account; it reaches every app of whoever makes it | Fix a command said two ways reaching the page |
| Subscription | A period extended by the store ended on its old day | Fix an extended subscription ending on its old day |
| Tables | Undoing a change of the naming field left the rows named by the other one, so they were not found by name | Fix rows keeping the wrong name after an undo |
| Time words | «الساعة 2 الضهر» could be set for two at night (only «الظهر» was known); a daily summary at «12 بالليل» went at noon, at «1 بالليل» at 13:00 | Fix noon and midnight said in his words |
| Call | Gemini's connection lost while the last words of listening mode were being written left the device listening for the rest of the call | Fix listening mode left half closed by a lost connection |
| Chat files | A Word or web document lost its line breaks and signs, and a text file saved in Windows Arabic lost its Arabic | Fix a document's Arabic and signs lost when it is read |
| Tasks | A task whose words were changed still compared with what it had found for the old ones | Fix a changed task telling what was there before the change |
| Tasks | A list's news was held back when a row carries the list's own name | Fix a list's news held back when a row is called as the list is |
| Days | What was written after his midnight was told as the day before | Fix a day told a day early after his midnight |
| Browser | A price of «8,000» was said to be exactly at «above 8» | Fix a price in thousands read as the bound of a rating |
| Radio | After a gap the robot was sent more than it holds, and dropped parts of the station | Fix a radio's gap made up for in a burst the robot drops |
| Tools | The robot's restarts, a task's results, a talk listened to and the last word on a person reached her in London's clock | Fix times her tools read told on London's clock |
| Chat and call | «I kept your photo», «I added the task», «I deleted the reminder» were taken out as false, or put right on a call, though the tool had done it | Fix a true reply taken out when its tool backed no claim |
| Browser | A text page in Windows Arabic was read as question marks | Fix a text page in Windows Arabic read as question marks |
| Chat | A reply holding a Unicode line end (U+0085, U+2028, U+2029) was cut in two by the app's reader, lost its end and failed on every retry | Fix a reply with a Unicode line end failing on every try |
| App lists | On a slow network a delete reached the server before its add, and the row came back | Send a delete after the add it is for, however slow the network |
| App tasks | A monthly task late past a short month moved to that month's last day (31 January to 28 March) | Keep a late monthly task on its own day |
| App log | An expense deleted, refused or edited on the phone still counted as first written | Take a deleted expense out of My Life's total |
| App chat | The history reloading brought back a conversation just deleted; a list asked for before a sign-out could land after it | Keep a deleted conversation off the list while its undo is offered |
| App radio | A call that began while a reply was read aloud left the radio at a whisper for good | Bring the radio back up when a call cuts a reply being read |
| App radio | Stopped while a dead station was being replaced, the next one played anyway | Keep the radio off when he stopped it during a station change |
| App chat | A refresh took «try again» off a line that did not go, or dropped a line the server never had | Keep what did not go marked through a chat refresh |
| App tables | A refused change put the whole table back as before it, and a table being read wiped a row just added | Put back only the row the server refused |
| App skills | One failed quiet refresh closed the skill he was reading | Keep the open skill open when it cannot be read again |
| App sign-in | The last account's name could stay for the next one | Drop a profile that lands after a sign-out |
| App | A taken scene name, a running focus session and every Wi-Fi refusal read as a general failure | Fix a refusal told by the words shown, not its code |
| App chat | A photo added while editing the last line was dropped with nothing said | Fix a photo picked while editing the last line being dropped |
| App ask bar | Of several lines past their window only the last came back, and only one waiting line went when back online | Fix lines written offline in the ask bar being lost |
| App sign-in | Closing Google's or Apple's window, or an Apple refusal, showed a raw system message | Fix the system's own words shown when a sign-in window is closed |
| App chat replies | A numbered list with a paragraph between its items showed every item as 1 | Fix numbered steps in a reply all showing as 1 |
| App picture viewer | A picture kept in the album, changed and kept again was said saved but never was | Fix a changed picture not reaching the album |
| Robot Wi-Fi setup | A new network was tried once: a wrong password read as «could not reach that network» after the whole wait, and one scan that missed the router lost the try | Fix a wrong Wi-Fi password shown as a network out of reach |
| Robot uplink | On a slow link the start of the question said with the wake word was dropped first, though it was meant to be held | Fix a slow link cutting the start of the question said with the wake word |
| Tests | Three sign-in tests asked the real browser service for a page | Keep the sign-in tests off the real browser service |
| Lists | Saying done again on a done item moved when it was done to now: old shopping came back to the list and into this month | Fix done said twice moving when an item was done |
| App photos | A deleted photo came back when a list read before the delete landed after it | Fix a deleted photo coming back from an older read |
| App chat replies | A command fenced on one line turned the rest of the reply into code | Fix a one-line code fence swallowing the rest of a reply |
| App account | A failed read showed him with no robots | Keep the robots listed when reading them fails |
| App queue | Two waiting on a send that was ending could both leave: a write stayed unsent and a screen said «no connection» (first seen as an app test failing on a slow Mac) | Fix a change left unsent when two waited on one send |
| Tests | Two tests failed in the last minutes before his midnight, whatever the change | Keep two tests from failing just before midnight |
| Robot Wi-Fi header | An invisible direction mark in a comment stopped the newer compiler on GitHub | Take an invisible direction mark out of the Wi-Fi header |
| Calls, browser tasks | On Python 3.11 a stop sent in the moment a timed wait finished was lost: the ended call's side went on for ever and its thread was never given back | Fix a stop lost in the moment a timed wait ended |
| Tests | A test that hung held GitHub for fifty minutes and left no name | Stop a test that hangs, and name it and the line it waits on |
