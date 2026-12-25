# Final audit: what was found

One list for the last deep audit of the server, the app, the robot and how they talk, started
2026-12-25 on top of `sandy-task-review-privacy-consent`. A finding enters here only with a
failing test or a reproduced run. Fixed ones name their commit subject; the file goes when
nothing is open. Security details of a hole still open are never written here.

## Open

(nothing proven and unfixed)

## Being checked

- iPhone app, robot firmware, and the contract between the three: not read yet.
- Server: the chat tools, the voice call, the robot link, focus, photos, background work.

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
