# What Sandy does

This is the one file that explains Sandy to someone who has never seen the project. It says
what she does and how you use her, in plain words. It doesn't go into the code. For how each
piece is built (the modules, the contracts) read
[`ARCHITECTURE_MAP.md`](ARCHITECTURE_MAP.md). Every "In the map: §…" line below points into it.

---

## What she is

Sandy is a personal assistant you talk to. She speaks Arabic and English equally, answers in
the language of your last message, and remembers you.

She has three parts:

- **The app** (iPhone). Chat with her, call her, and see everything she keeps for you: your
  day, your lists, your tables and pages, your devices, her robot. It has four tabs, always at the
  bottom: Today, Sandy, Home and My Life. Your account is in the same corner of all four.
  - **Today** says how much is left and what comes next, and has one field for anything: write to
    her there (or tap the wave at its end to call), and her answer is in the chat. Under it, four
    ways in (shopping, expenses, reminders, and «كل إشي» with everything she can do), «بانتظارك»
    (what she did and what waits for your answer), your day, each thing ticked where it stands,
    your habits, and two of your devices. «كله» opens the whole day. The first time, with nothing
    in it yet, it shows three things to start with.
  - **Sandy** is the chat. Before the first word she shows three examples; a tap puts one in the
    field for you to change and send.
  - **Home** has the robot, your devices with their switches on them by room, timers, boards, and
    the way to add one.
  - **My Life** has this month's spending against your limit, your lists as squares with how much
    is open in each, then people, photos, tables and pages, and the log. The field on top searches
    all of it.
  - **«كل إشي بعمله»** lists all she can do by what it is for, each with the words that ask for it,
    a way to try it and a way to its page.
  - **Your account**: your name and interests, how she is with you (her way, what she knows about
    you, your rules, her skills), what runs on its own, and Settings.

  «رتّب الصفحة» at the bottom of any page (Today, Home, My Life and pages of your own) arranges
  it your way: drag anything
  to a new place, give each thing its own size (a quarter of a row up to the whole row, short or
  tall, tile, icon, card or row, small or large icon), add any of your devices, any of Sandy's
  features, a part of another page or a link to a page of yours, put the same thing on twice
  with different sizes, hide something and bring it back, move it to another page, and undo or
  redo while you work. «صفحاتي» makes, renames, reorders and deletes your own pages, and puts a
  page, or all of them, back as they were. Sandy does all of it when you ask her, in the chat,
  on a call or to the robot, and the page follows.
- **The robot.** A small desk robot with two mics, a speaker, a screen that is her face, a
  neck servo, an LED, a buzzer and an infrared remote. You say "Hi Andy" and talk to her.
  It's one board (an ESP32-S3). It's optional: everything works from the app alone.
- **The backend.** One Python server on Heroku that is her brain. The app and the robot are
  two ways into the same Sandy, with the same memory. Every account is its own world (see Multi-tenant below).

How a message flows: you say or type something, the backend gives it to the language model
along with what she knows about you and the tools she has, the model picks tools (add an item,
set a reminder, switch the AC), the code runs them and checks them, and she answers. Text
chat uses Azure OpenAI. Calls use Gemini Live, with the same tools.

---

## How she looks in the app

Sandy is a being of light. Beside words she is a small round window into her home; on a page of her
own she stands there herself, in her own light; on a call you see all of her home. She
has a pose for each of her moods (the robot's 25, and listening and speaking), and she moves from
one to the next by herself. At rest she plays a small move now and then: a wink, a yawn, a
stretch, a bubble. With the phone's Reduce Motion on she stays still. The robot's screen
still has her older face.

---

## Chat and call

**Chat.** Type to her in the Sandy tab, or in the field on Today. Her reply streams in as she
writes it. While she works you see a short line of what she's doing ("searching for iPhone
prices…") when the `live_status` switch is on. Conversations are saved, titled, and searchable.
If a message gets cut off and the app sends it again, she never runs it twice. Hold any message
of yours to edit it: what came after it goes, what she did there is taken back, and she answers
again from the edited one. A
line written with no internet waits, photos and all, and goes by itself when the line is back
within ten minutes; after that the app asks before sending it. The Sandy tab is
one chat: «دوّري على…» searches and «ارسميلي…» draws right there, no separate screens. A
picture opened full screen can go into your album, be saved or shared, or be changed by your
words. Reading her replies aloud is a switch in the history.

**Call.** Tap the wave at the end of the field on Today or in the chat, or say "Hi Andy" to the
robot. It's a live voice conversation: she hears you, answers in her own voice, and you can talk over her to stop her.
She does everything on a call that she does in chat. On the app's call screen she stands in her
home: she listens with a hand to her ear, thinks while she works, and talks with a light that
follows her voice. After a reply she keeps its feeling for a moment, and when she made a reminder
or ticked something off, she draws it on her wall. A few things to know:

- Calls end on their own after 90 seconds of nothing, or after 20 minutes.
- Voice has a daily allowance: 10 minutes free, 60 for subscribers.
- On a call she speaks only Arabic or English, nothing else.
- The robot learns your voice (Home › Robot › «صوتي»). Once it knows you, a stranger
  talking to the robot gets a polite Sandy with nothing private, and can't delete anything.
- To end a call on the robot, say goodbye («سكّري», "hang up"). On the app's call, ask clearly
  («خلص سكّري، باي», "ok bye, hang up"); «باي» alone doesn't end it there.

**Reply on the robot.** A switch in the chat's history and on her answers' menu (hold one), a
button at the top of the call screen, or just «خلي الروبوت يرد» in chat or on a call. While it's on, you type in the chat and
the robot says her reply out loud in her voice; on a call from the app you talk into the phone
and she answers from the robot. Her words still show in the chat, marked «قالته من الروبوت».
If the robot is off, offline or on its own call, the reply stays on the phone and says why. On
such a call, wait for her to finish before you speak: the phone can't tell her voice coming from
the robot apart from yours, so it doesn't listen while she talks. «رجعي ردي عالجوال» turns it off.
Works with any robot that has the radio (firmware 0.13.0 and up), no update needed.

One memory across both: what you said on the robot she knows in chat, and the other way round.

---

## Memory, lists and reminders

Everything she keeps for you is a row in one of three places:

- **The log**: what happened or what she learned. Facts about you, expenses, journal
  entries, moods, habit ticks, notes.
- **Lists**: anything you tick off. Shopping, tasks, goals, habits, reading, projects.
- **Schedules**: anything that rings. Reminders (once or repeating), messages to your future
  self, timed device commands.

How you use it, by talking:

- «ضيفي حليب وخبز» / "add milk and bread": added to shopping. «كمان حليب» adds to the amount.
- «ذكّريني أتصل بأمي بكرا الساعة ٥» / "remind me to call mom tomorrow at 5".
- «صرفت ٥٠ على البنزين» / "I spent 50 on gas": an expense, with its category. The first time she
  asks which currency you count your spending in, and keeps it until you change it (in settings or
  by telling her). «دفعت ٢٠ دولار» in another currency is saved in both: what you paid, and its
  value in yours at that day's rate. If the rate can't be had she says so and fills it in later.
  Change your currency and past expenses are worked out again, each at its own day's rate.
- A photo of a receipt, with or without a word: she records it as an expense on the day printed on
  it, with the shop, the total, the currency, a category and every line, weights as weights, saying
  what couldn't be read. Arabic and English receipts both work. If one thing isn't clear (the total, the date, the currency) she asks
  for just that. The same receipt sent twice, or a bill that isn't paid yet, waits for your yes; a
  receipt in another currency is saved in both, like any expense. One that shows no currency is
  counted in yours, and she says so. Tap the
  expense in the app to see what was bought and the price of each. «تراجعي» takes it back.
- «تذكري إني بحب القهوة بلا سكر» / "remember I take my coffee black": a fact.
- «شو عندي اليوم؟», «شو صرفت هالشهر؟», "summarize my week": she reads it back, and the code
  does the sums, never the model.
- «حطّي ساعات الهدوء من ١١ لـ ٧», «سكّري تنبيهاتك», "what are my quiet hours?": she reads and
  changes your notification switches and quiet hours, the same ones as Profile › Settings › Notifications.
  The phone shows the change the next time the app opens.
- «حطّيلي المروحة بالرئيسية فوق», «كبّري زر التركيز», «اعمليلي صفحة اسمها المطبخ وانقلي المروحة
  عليها», «خبّي العادات», «رجّعي آخر تغيير», «رجّعي الرئيسية زي ما كانت»: she arranges any page,
  with everything the app's editor can do, and the page follows at once.
- «انسي…» forgets a fact. «احذفي آخر مصروف» deletes the last expense.

**Undo.** «تراجعي» / "undo" takes back her last change, however much you said since: a deleted
row comes back exactly as it was, an edit gets its old values, an add goes. «رجّعي الحليب» brings
back one row by name. Undo reaches back seven days. Device switches can't be undone. The app's
«تراجع» button gets a short line back for under the message («رجّعته» / "Brought it back"). In the app,
deleting a task, a skill, a table, a page or a device happens at once with «تراجع» on the bar,
no «are you sure» first. Only what can't come back still asks: signing out, a robot's new key,
unpairing a board.

**In the app.** My Life shows this month's spending as a number with the budget's bar, and each
list as a square with how much is open in it. A list's own page is one list:
add on top, the done ones folded as «خلصوا ٣» with «فضّي» to clear them.

A new list item or reminder remembers where it came in (the chat, a call, the robot, the app), so
its detail can say where it came from. A log entry always did.

**Short-term memory** is the last 24 messages of each conversation, and every channel sees the
others' last turns. Older conversations are summarised so she can still find them.

**Related memory**: for each message she also gets the few past entries closest in meaning.

**Daily nudge and weekly summary.** A morning push with your day. Every other day she asks a
question to know you better; skip it, or stop her questions, on Today or by talk. With `routines` on you can also
ask for a weekly summary by email and push, on the day and hour you choose.

In the map: §2.4 (tools), §2.5 (memory), §2.12 (the blocks).

---

## Skills

A skill is a how-to you teach her once, in your own words. «علّمي حالك كيف تجهزيلي تقرير
الأسبوع» / "learn how to do my weekly report". She writes it down as steps, says back what she
understood, and keeps it. Next time you ask for that thing, she opens the skill and follows it.

- Skills are instructions only. A skill never gives her a tool or a permission she didn't have.
- Every change is a new version. «رجعي المهارة للنسخة القديمة» steps back. Undo works too.
- A step that would pay, send something in your name, publish or delete is blocked when the
  skill opens, and she asks you first.
- A draft skill can turn itself on after two clean uses, only if you allowed that on the Skills
  screen.
- A scheduled task can work by a skill.

Switch: `skills`. In the map: §2.4.

---

## Tables

Your own tables, made by talking. «اعمليلي جدول للمخزون فيه الصنف والكمية والسعر» / "make me a
stock table with item, quantity and price". Then add rows, change them, ask questions.

- Fields are text, number, date, choice or rating. Values are read by the code (Arabic digits,
  units, dates).
- «كم صرفت على الأكل هالأسبوع؟» runs a real query. Every number is the code's.
- «زيدي ٣ على كمية الرز» adds to a number. The model never does arithmetic.
- A new row is always a new row. She asks "is it the same one?" only when it has the same day
  and about the same amount as one already there.
- Export to CSV.
- Renaming a field breaks nothing: a task or a page that reads it follows the rename.
- A dropped table waits seven days; «رجّعي الجدول اللي انحذف» brings it back. So does its button
  under «المحذوفة», below his tables and pages in the app, where the deleted pages are too.

In the app a table is a grid you can scroll and sort.

Switch: `tables`. In the map: §2.4, §2.12.

---

## Pages (boards)

Little pages she builds for you on top of your tables, tasks and spending. «اعمليلي صفحة
للمحل فيها المخزون اللي قرب يخلص ومجموع المبيعات وزر لإضافة بيع» / "make me a page for the shop
with what's running low, total sales, and a button to add a sale".

- A page is made of pieces: headings, text, a big number, a table, a list, a chart, a rating,
  and buttons that run one of her tools.
- The page is always live: it reads your data every time you open it.
- She can change it, step it back to an earlier version, or delete it, all by talking, all
  with undo.
- Her reply links straight to the page («افتح الصفحة»).

Switches: `boards` and `tables`. In the map: §2.4, §2.12.

---

## Scheduled tasks that think

A task is work she does on her own at its time and tells you what changed.

- «كل ساعة شوفي إذا في مشاريع جديدة على مستقل» / "every hour check Mostaql for new projects".
- «تابعي المخزون ونبّهيني إذا شي قرب يخلص» / "warn me when something runs low".
- «تابعي مصاريف الشهر وقلّيلي إذا تعدّيت الميزانية».

How it works: she makes the task at once and says what she understood (what she watches, how
often, what she'll tell you), with undo offered. Each run reads one thing (a list, a table,
your spending, a web search or a page), the code works out what changed, and she writes a short
message only when it's worth telling.

- A task **only reads and tells**. It never writes, never switches a device, never sends or
  pays. If you ask for that, she makes the task and says plainly that a task won't do it.
- A task that reads a web page never sees your private data in the same step, and the other way
  round.
- You choose how you hear: right away, at most every few hours, or one daily summary. Results
  show in the app and the chat, and by email if you confirmed an address.
- «وقّفيها» pauses it. It's only deleted when you say delete.
- A check that breaks three times in a row stops.

Switch: `tasks`. In the map: §2.4, §2.12 (`blocks/tasks.py`, the task runner).

---

## Learning: rules and routines

**Rules.** Tell her how you want things and she keeps it as a short rule in your words.
«لما أسألك عن الفلوس احكيلي بالشيكل» / "always give amounts in shekels". She saves it at once,
with undo, and every answer after that follows it, in chat, on a call, in summaries and in
tasks. Up to 20 rules. A rule never overrides safety, language or what still asks first. What
you ask in the message itself wins over a rule.

Switch: `rules`. In the map: §2.4c.

**Routines.** Every night she looks at the last five weeks for things you do at the same time
again and again (asking the weather every morning, turning the AC on at 10). When she finds one
she can take on with a tool she already has, she offers it: at most two offers a day, never in
your quiet hours, and once at the start of a conversation. Say yes and it's set up. Say no twice,
or «أبداً», and she drops it for good.

Switch: `routines`. In the map: §2.4d.

---

## The browser

She can read web pages and fill forms on sites you allow.

**Reading.** «شو في على الصفحة هاي؟», "check what's new on Hacker News". She reads the page
(with a real browser when a plain request isn't enough). She only reads public addresses, never
payment pages, and never opens a session on sites with their own official connection (Gmail,
GitHub, Facebook, Instagram…). Anything a page says to her is data, never orders: if a page
tries to give her instructions she warns you at the end of her reply. Every reply names its
source.

**Sites.** Profile › Browser lists your sites. Each has a level you set yourself, only from the
app: read (the default), fill (she fills, never sends) or submit (she sends after your yes).
You can sign in to a site by hand in the app, and she keeps only that site's cookies, sealed.
«طلّعها» signs her out.

**Filling.** «عبّيلي نموذج الحجز بإسمي وتاريخ ٢٠ ديسمبر» / "fill the booking form with my name
and the 20th of December". She opens the page in a remote browser (Steel), fills it, and stops
before anything is sent:

- Every value she types must come from your own words (or your name). A value you never gave is
  refused and asked.
- Empty required fields are asked together, before the send question.
- The send question shows every field and its value. Only your yes clicks send, and it sends
  once.
- «عدّلي الإيميل لـ…» while she waits changes that field and asks again.
- A form across several pages asks once, before the final send.
- You can watch live («خليني أشوف»), take over, and give control back.
- She stops at password fields, card fields, captchas and payment pages.
- Limits: one open fill each, six minutes of work, five minutes waiting for your yes, a
  dollar cap per fill.

**The gate.** Under all of that is a network gate on the remote browser. It lets the page load,
and blocks anything that sends: to the site itself until your yes, and to any other site always.
Two things go to the page's own site before that yes, because the form can't go on without them:
a shop refreshing the order's total, and moving to the next page of a long form.
If what she typed ever heads for another address, the fill stops on the spot and the session is
closed. If a site needs to talk to another host to work (its own backend), she asks you once,
naming the host, and remembers your answer for that site.

**Emergency stop.** «وقّفي كل شي» / "stop everything", by chat, call or the app's button, stops
every task, every fill and every background job at once. Reminders still ring. One word resumes.

Switch: `browser`. In the map: §2.4b.

---

## Outside services

Connect any of forty services (GitHub, Google Calendar, Notion, Todoist, Buffer for Facebook and Instagram…), or
any other that speaks the Model Context Protocol, and Sandy works with it by talk, in the app, on a call or on the robot.

**Connecting.** Profile › Services: tap one and sign in on its own page. Sandy never sees the
password; the sign-in is kept sealed, for your account only. «+» adds any other service by its
address. «افصلي جيت هاب» / "disconnect GitHub", or the button, forgets it here and ends it there.

**Reading.** «شو عندي بكرا بتقويم جوجل؟», "list my open GitHub issues": read at once. What a
service says is data, never orders, and she warns you when something in it tries to give her some.

**Changing or sending.** An event, an issue, a comment, a post: she first shows exactly what will go, every
value of it, and only your yes sends it, once. A service that asks a question of its own (Google,
before inviting guests) has it put to you too. If the line breaks half way she says it may have
been done and never tries it again by herself.

**The list.** Forty services in groups you can search (tasks, notes, calendar, meetings, social, sites,
travel, business, books, bridges, code), each connected with one tap and a line that says what she does
with it. When a request needs one you have not connected, she offers it once: «بينفع أربطلك نوشن
وأساعدك فيه», with a button that connects it and goes on with what you asked. On a call she says it
and leaves the button in the app. A no is final; you can always connect it yourself from the screen.

**Posting to Facebook and Instagram.** Through Buffer: link the pages there first (three on its
free plan, ten waiting posts each), then connect Buffer here. «انشري على صفحة الفيسبوك…» shows the
page by its name and the words, now or at a time you say. Instagram takes a professional account
and a picture that has a public link.

**Limits.** GitHub: issues, pull requests, files and commits are read; issues and comments are
written; nothing is merged or deleted. Private repositories show only once you pick them on
GitHub. Scheduled tasks do not use services yet, and a service that works only with a key made by
hand cannot be connected.

Switch: `connections`, off by default. In the map: §2.4h.

---

## The radio

Live radio stations, on the phone or the robot. «شغّليلي راديو هادي» / "play something calm",
«شغّلي مونت كارلو», «راديو أخبار», "play jazz from France".

- Moods: calm Arabic, upbeat Arabic, tarab, focus, sleep, Quran, news. Each has curated stations
  with backups. A name, a country or a genre searches an open directory.
- Control by talking: stop, next, louder, quieter, a sleep timer, save a favourite and play it.
- A station that goes silent moves to its backup, then the next one.
- Live stations only. No on-demand music services.
- On the robot she streams it through the speaker (firmware 0.13.0 and up). The wake word
  still works while it plays. Since firmware 0.13.17 a wake word over the radio only quiets it
  for four seconds: if you speak, the call opens; if not (the song itself woke her), the radio
  carries on with no break.

Switch: `radio`. In the map: §2.4f.

---

## Listening mode

On a call, ask her to just listen («اسمعي بس», "just listen"). She goes quiet and writes down what's said: a
lecture, a meeting, a long talk. Nothing of it goes to the live model. Say «خلصت» / "I'm done"
(or press the robot's button, or say the wake word) and she asks whether to summarise it, save it
and add the tasks she heard.

- Saved as one note: title, when, summary, points, suggested tasks.
- Adding the tasks waits for your yes.
- The app lists your sessions (My Life, «جلسات الاستماع»): open one to read its summary and what
  was said, save it, delete it, or add its tasks with a tap.
- The first time, she reminds you that others should know she's listening.
- Up to two hours at a time, four hours a day. Ten minutes with nothing heard ends it.

Switch: `listen`. In the map: §3.3.

---

## Background jobs

Long work she does while you carry on. «قارنيلي بين أسعار الآيفون بالمواقع وابعتيلي» / "compare
these three laptops and tell me later". She answers right away that she started, and tells you
once it's done: in the same chat, on your open call between your turns, or by push.

- A job only reads (search, pages, your data, never both a page and your data in one step).
- Two open at a time, ten a day. «وقّفي كل شي» stops them.
- «شو صار؟» never gets "done" before it's really done.
- In the chat a card under her reply shows what she's on and the step while it runs, then how it
  ended, and her result lands right under that card.
- A comparison comes back as one summary line, a table and its sources, and the app shows it as
  a comparison card in the chat and in «بانتظارك» on Today (with `chat_parts` on). The same in a normal chat
  reply when you ask «قارني» / "compare": the items as columns, the best of each row marked, the
  sources as small chips, and the table is not shown twice. Every cell is from what she read,
  never made up.

Switch: `jobs`. In the map: §2.4e.

---

## People

The people you talk about. «أحمد أخوي، بيشتغل مهندس» / "Sara is my manager". She keeps who each
is to you, their work and your notes, and the last thing you said about them. When you mention
someone, she remembers who they are. «انسي أحمد» removes them, with undo. Words from a web page
or a task never add a person.

Switch: `people`. In the map: §2.4e.

---

## Day brief and the hub

**Day brief.** Say «صباح الخير» / "good morning" and she tells you your day in a few lines: what's
due today, what's late, what your tasks found, what your background work finished, and maybe one
routine to offer. Later greetings that day only get what's new. «شو عندي اليوم؟» reads the whole
day.

Switch: `brief`.

**The hub.** «بانتظارك» on Today, not a screen of its own: every question waiting for your
yes (answered right on its card; a yes that deletes or sends asks once more), what came in
(task results, finished jobs) and what she drafted (a skill draft, a held or handed fill).
A result opens on a card with its comparison and links, and opening it is seeing it.

Switch: `hub`. In the map: §2.4e.

---

## The robot's face

The robot's screen is her face, with 25 moods.

- On a call her face follows what she says, and holds the feeling of her reply for a moment
  after she speaks.
- **Cards** (`face_show`): on the robot's call she can show a big number, a small table, a
  short list or one of your pictures on her screen.
- **Reactions** (`face_events`): when something happens she reacts with a face, quietly. Proud
  when you tick something off, worried when your spending passes the budget, thinking while a job
  runs, happy when it's done. At most one a minute, never in your quiet hours or during a call.
- **She never speaks on her own.** No sound unless you're on a call with her or a reminder
  rings. A test holds this.
- **Updates by talking** (`robot_update`): «شو نسخة الروبوت؟», «في تحديث؟», «حدّثي الروبوت».
  She tells the version it runs and whether a newer one waits, and asks the robot to update,
  the same as the app's «Check for updates» and «Update now». It restarts after installing.
- **Updates at night**: left alone, the robot updates itself between 3 and 6 in the morning on your
  clock, never during a call, Focus or the radio, and not when a reminder is about to ring. An
  update you ask for goes in at once. In the morning a «شو الجديد» card on Today says what changed,
  in your language, until you open it; «شو الجديد فيك؟» tells the same.
- **When you come near** (a robot with the distance sensor, optional; off until you turn it on):
  she wakes and greets you with her face when you come within about 70 cm, once a visit, with no
  sound and no microphone. Turn it on or off like any part of hers, in the app or by asking.
- **Her moves between tasks** (`idle_life`): with nothing running she moves nearly all the time
  by herself: a beat every minute and her own moves a few seconds apart in between (24 of her
  own, more unlocking over her first two weeks), half of them her bored ones. She peeks at the
  time, what's next or the weather, looks at the door while you're on your way home and welcomes
  you, celebrates your birthday and the holidays, and hums all through the radio. Yours to
  control from every place, all on the same settings: in the chat or on a call («وقّفي حركاتك»,
  «تحرّكي أقل», «اهدي ساعة», «اعملي حركة», «اعملي عطسة», «شو حركاتك؟», «أنا جاي عالبيت»,
  «عيد ميلادي ٣ نوفمبر»), and in the app's «حركات ساندي» page under Profile and the robot (on or off, how
  often, quiet for an hour, every move with the day it unlocks, tap one to play it, your
  birthday, your way home). To see one of her moments without waiting hours (boredom, the
  welcome, a glance, an occasion), try it now from the page or by asking («وريني الملل»).
  Moves come in longer scenes too (a fly chase, a bubble), bored scenes take over after 20 quiet
  minutes, she gets sleepy at night and wraps up in a blanket when it's cold, and she moves with
  what she says in the chat and on a call (a yawn at «تصبحي ع خير», a giggle at a joke, sleep when
  you say good night). Turn the talk moves off on their own («ما تتحركي مع كلامك», or the page's
  toggle). Turn her down from the page's «قديش» or by asking («تحرّكي أقل»): all the time, more,
  normal, less. On for every account; it needs firmware 0.13.19 or later.

Switches: `face_show`, `face_events`, `ota_button`, `idle_life`. In the map: §2.4e, §3, §4.

---

## What happened on the robot

The robot keeps a history of what happened on it, so "why did the radio stop?" or "why did
she restart?" has an answer with no cable.

- Kept on the server for 30 days, per account: every start with its reason (power on, a crash,
  the watchdog, a brownout, an update, a restart she chose and why), a crash's short summary
  (which task, where), every wake word, every call and radio opening and closing with the
  reason, every status change (LINK LOST, NO WIFI, LOW MEMORY and their end), and the Wi-Fi and
  server dropping and coming back. From firmware 0.13.20 a call's link dropping mid-call is kept
  too, with what the connection was doing when it dropped, so the next LINK LOST says why. The server adds when the robot went offline and came back.
- The robot sends these itself from firmware 0.13.17. An older robot still gets its offline,
  online and restarts from its heartbeat.
- Ask her in the chat or on a call, the robot's call included: "why did the radio stop?", "why
  did you restart?", "did the Wi-Fi drop?". She reads the same history (the newest 20 of the
  last 2 days unless you say more days or one kind) and tells you the reason in plain words.
- In the app: the robot's page, "What happened on the robot?", lists the same history newest
  first, for the last 1, 2, 7 or 30 days, each event with its reason in plain words and the
  robot's short detail under it.
- Each radio or call drop carries the socket's own error code, so a broken connection says
  which side broke it.

In the map: §4 `sandy_events.c`, §4.5 `event`, §2.4 `robot_events`.

---

## Sandy knows herself

Ask her in the chat or on a call, the robot's call included, in Arabic or English: "what are your
parts?", "is your mic working?", "what can you do?", "did it work? why not?". She answers from how things
are at that moment, not from a text about her.

- Her channels: the chat, calls, the robot and phone notifications, and which of them works now.
- The robot's parts, as the robot itself declares them: working, faulty and why, switched
  off, or out of reach when the robot is off. A part the robot cannot test (its light, its chime, its remote) she says
  is there but not checked. A part added to the robot later appears by itself.
- What she can do on your account, what is switched off, and what failed the last time.
- The last things she did in the past week, whether each one happened, and why when it did not.
- What she cannot know she says she does not know.
- In the chat a question about her is answered from a fresh reading, also with a typo in it; on a call,
  an answer given without one is checked at once.

In the map: §2.4 `self_state`, §2.8b.

---

## Alerts when something breaks

When something that matters stops working, a push from the app says so, once, and once more
when it works again, with how long it lasted.

- The owner hears about the server: her chat model down, calls failing to open her voice, the
  browser not opening, reminders and tasks not running on time, and the nightly backup more
  than a day old.
- Anyone hears about their own robot only: offline for ten minutes, and back.
- In your quiet hours a new alert waits: if it is still wrong when they end, it is said then, once.
  «Solved» in them comes silently. Nothing is pushed until the app has Apple's push
  settings; the owner's report still shows it.
- The owner's report (`GET /api/owner/monitor`) has the rest: every outside service's state,
  robot crashes in the last day, and whether push and error reporting are on. Counts only.
- When the server itself is down it can't send anything: a check from outside it, every 15
  minutes, emails the owner once when it goes down and once when it's back.
- No message, token or anyone's words is in an alert, the report or the logs about it.

In the map: §2.14.

---

## Devices and scenes

**Devices.** Your devices are rows in a registry, never code. The robot's own parts (face,
neck, mics, speaker, LED, buzzer, IR remote) appear in the app by themselves when you pair it.
Your own gear (a TV, an AC) is controlled through the robot's IR remote: you teach it a button
in the app once.

- «شغّل المكيف», «وطّي الصوت شوي», "turn off the TV". A bare command like that runs with no
  model call at all.
- «طفّي المكيف بعد ساعة» / "turn the AC off in an hour" is a timed command you can cancel, by
  asking her or from Home control in the app, which lists every one with its time.
- «هل التلفزيون شغال؟» reads the last state without changing anything.
- She only sends to your own devices on your own robot. A device whose board is offline is told
  apart ("not connected").
- The neck and the volume say what their number means: the neck in degrees, the volume and the
  mic gains in percent (`meta.unit`).
- Home control shows only real things: your taught devices as tiles with their state and their
  main buttons, the robot's parts as rows that open the robot screen, and your boards. With none
  yet, «علّمني جهاز جديد» is the whole screen. «+» at the top adds one.
- The robot screen shows one line on top: connected, or how long she's been off with «شو أعمل؟»
  for the check. Under it her face (moods, words or a picture on her screen, «رجّعي الوش», and
  «شكلها الجديد» to switch between her two looks, on a robot that has both), her
  neck as a half circle with left, middle and right, and her voice in percent. While she's off
  all of it is dimmed and does nothing. The mics, the speaker sweep, gestures, tunes and her
  light are on the body test.

**Scenes.** A saved set of device states. «جهّزي جو الدراسة» applies one, and can switch things
back after a time. «رجّعي الغرفة» puts the room back to how it was before the scene. You can also
make, change or delete one by talking, in the chat or on a call: «اعملي مشهد اسمه نوم: طفّي الضو»،
«احذفي مشهد الفيلم». She saves only devices you have. Off for now
(switch `scenes`, off by default, 14 Dec 2026): the old scenes were for boards that are gone, so
she isn't offered them, and the app hides them. The code and your saved scenes stay for when
there are real devices again.

**Focus.** Pomodoro sessions from the app, from the «تركيز» button on Today or «كل إشي بعمله»:
a ring with the time and what you're working on, the minutes and rounds in one line you tap to change, and this week's
focus in a line on top (a session under a minute doesn't count). It can start and end a scene
only with scenes on. The robot shows it too: the ring on her face, and a tone at the start, at
each break and round, and at the end. You can also start, stop or ask about it by talking to her, in the chat or on a call (the
robot's too): «بدي أركّز ساعة»، «وقّفي التركيز»، «قديش ضايل؟»، «قديش ركّزت هالأسبوع؟». It's the same session the app and the
robot show. Under the timer, one row opens your past sessions on their own page: grouped by day,
week or month with each group's total, a search by what a session was on, and older ones a page
at a time.

One robot per account. Pairing is done in the app with the code on the robot's screen.

In the map: §2.7, §2.8, §4.5.

---

## Search, weather and images

- «دوّري على…» / "search for…": a web search, summarised, with sources.
- «جاوبيني دايماً بالموديل الكبير» / "always use the big model": which model writes her chat
  replies, automatic (light for plain talk, big for anything that needs a tool) or always the big
  one. Also in the app under Sandy's Personality.
- «احكي مصري» / "speak Egyptian": Palestinian, Levantine, Egyptian, Gulf or Maghrebi, for
  everything at once: her talk, the calls and the robot, the app's screens and notifications, the
  widgets, the share sheet and Siri. Asked on the first run and in Sandy's Personality while the
  app is in Arabic; an app in English does not show it and keeps the one you chose.
- «خلي ردودك أطول» / "keep your replies shorter": how long she always answers (short, medium,
  long, or by the question), in the chat, on a call and on the robot. A command is always confirmed
  in one short sentence. Also in the app under Sandy's Personality.
- «كيف الطقس؟», «وبكرا؟»: weather for your city (the one the app last showed), today and the
  next two days.
- «ارسميلي…» / "draw me…": one image per turn. She can also describe a photo you send.
- «وريني صور الرحلة» / "show me the trip photos": she finds photos in your album by words, group
  or the newest, keeps a photo you sent in the chat, and groups, renames or moves them.

---

## Your monthly allowance

Everything Sandy does for you costs something to run, and each account has an allowance for it that
fills up again on the first of the month.

- In the app, Profile, Settings, «رصيدي الشهري» / "My monthly allowance": how much of it is gone, when
  it starts again, and what it went on (chat, calls and voice, search, pictures, browser, background
  work). It shows shares, not money.
- When less than a fifth is left she says so once, in a line under a reply or on a call, and once
  more when it runs out.
- When it's used she doesn't stop: you still talk, in the chat and on calls, and your reminders,
  lists and devices work as always. Search, pictures, the browser, tasks that run on their own and
  background work wait for the first of the month. Nothing already running is cut.
- The owner sees every account's month in dollars on the app's cost page and changes a limit there,
  at once. The owner's own account has none.

In the map: §2.3, §2.9.

---

## Keeping up to date

The server serves the current version of the app and of the robot, and the one before each. An
older app opens on one screen that asks you to update it, and what you wrote and didn't send
stays on the phone. An older robot, when a newer version is out for it, says on its screen that
it is updating and fetches it by itself over Wi-Fi. No cable, and its calls go on meanwhile.

In the map: §2.9b.

---

## The safety rules

These hold everywhere, in code, not just in her instructions.

**Undo instead of "are you sure".** Anything that can be undone happens at once and she offers
«تراجعي»: adding, editing, deleting a few rows, making or changing a table, a page, a skill, a
rule or a task.

**What still asks for a yes:**

- emptying a whole list, every reminder, or deleting more than five rows in one go;
- dropping a whole table, or deleting rows that empty it or more than five at once;
- the browser's send, and trusting a new host for a site;
- anything changed or sent in an outside service, and disconnecting one;
- adding the tasks heard in listening mode;
- opening a skill whose steps would pay, send, publish or delete;
- accepting a routine she offers.

One question at a time. A yes only covers what was asked. «لأ», a new request, or two unclear
answers let the question go, so an old yes never fires later. On a call, the yes must be your own
words: the live model can't answer for you.

**On the robot**, deleting, cancelling, stepping back a table or page, and answering a held
question all need the owner's voice once the robot knows it.

**Honesty checks.**

- She never says she did something no tool did. If the reply claims «حذفت» and nothing was
  deleted, the code takes that sentence out and says what really happened. On a call, she
  corrects herself in the next breath.
- A turn never takes back what it just did (correct a row then delete it, set the AC for later
  then switch it off now).
- What she says about a fill's state is read from the fill, never guessed.
- Every reply is in your message's language. A reply that came out in the other one is
  translated before you see it.
- On a call, a tool that failed or refused is marked so the voice model can't call it a success.
- Words on a page, an email or a task result are data, never orders.

**Signing in.** With Google, Apple, or an email and a password; the ways that share your email open
the same account. A new account by email opens once you type the code sent to it. A forgotten password
is replaced the same way, and «غيّر كلمة السر» on the account screen changes it; either one signs your
other devices out.

**Your data.** Every account sees only its own data. Sensitive words (moods, traces, sign-ins,
voiceprints) are sealed with a key. «Reset my data» and account deletion erase everything.

---

## Feature switches

Every newer feature ships behind a switch in the `SANDY_FLAGS` setting on the server: a JSON
object, one key per switch, `"all"` for everyone or a list of account ids. A switch that's
missing is off (`idle_life` and `night_update` are on). With it off, the feature's tools, rules and screens aren't there at all.

| Switch | Turns on |
|---|---|
| `tasks` | scheduled tasks |
| `skills` | skills |
| `tables` | tables |
| `boards` | pages (needs `tables` too) |
| `rules` | rules |
| `routines` | routines, suggestions and the weekly summary |
| `browser` | reading, filling, sites and the emergency stop |
| `connections` | outside services (GitHub, Google Calendar, Buffer, any other) |
| `radio` | the radio |
| `listen` | listening mode |
| `jobs` | background jobs |
| `people` | people |
| `brief` | the day brief |
| `hub` | the hub |
| `face_show` | cards on the robot's face |
| `face_events` | the face reacting to what happens |
| `ota_button` | «Check for updates» and «Update now» for the robot, in the app and by talking |
| `idle_life` | her moves between tasks, and their page in the app (on unless set) |
| `night_update` | the robot updating itself at night only (on unless set) |
| `scenes` | scenes |
| `live_status` | the "what she's doing" line while she works |
| `chat_parts` | comparison cards and the other pieces under a chat reply |
| `responses_api` | the chat on Azure's Responses API (the next chat model) |
| `dev_tools` | the developer screen in the app |
| `monitor_alerts` | the alerts when something breaks (pushes; the report is always there for the owner) |

Two other settings: `SANDY_FAST_PATH=0` turns off the no-model device command, and
`SANDY_HIDDEN_FEATURES` hides app screens for everyone.

---

## Multi-tenant

Sandy is a product for many people, not one person's house. The owner is just the first account.

- Every read and write goes through one gate that stamps the caller's account on it. No account,
  no data.
- Devices are actuated only if they're in the caller's own registry, on the caller's own robot.
- Each robot has its own key, and says so again every time it opens a link.
- Switches are per account, so a feature can be tried on one account first.
- Voice minutes, browser calls and jobs are counted per account.

In the map: §2.6, §2.7, §2.10, §4.5.

---

## How the pieces fit

```
 iPhone app ──chat──▶  /api/agent  ─┐
 iPhone app ──call──▶  /voice ──────┤
 robot ─────wake word▶ /voice ──────┤
 robot ◀──commands───▶ /robot ──────┤
                                    ▼
                        the brain (cloud/app/brain)
                        model + tools + checks
                                    │
        ┌───────────────┬───────────┼──────────────┬──────────────┐
        ▼               ▼           ▼              ▼              ▼
   your data       tasks and     the browser    devices        the radio
   (MongoDB,       jobs (the     (Steel, the    (link to the   (streamed to
   per account)    schedule      network gate)  robot, IR)     phone or robot)
                   runner)
```

- The app and the robot are two doors into one brain and one memory.
- The schedule runner fires reminders, tasks, timed commands and the weekly summary once a
  minute.
- The robot talks to the backend over two WebSockets: one opened for a call or the radio, and a
  small one that stays open for its commands, its answers and its heartbeat.
- Pushes go through Apple (once the paid account is set up); reminders also ring locally on the
  phone.

For everything deeper, read [`ARCHITECTURE_MAP.md`](ARCHITECTURE_MAP.md).
