# Universal UI customization: design

Owner's request, 20 Dec 2026: every eligible feature, control, device, shortcut or information
component can be placed on any customizable page, moved between pages, duplicated, hidden,
resized on its own, and the pages themselves can be made, renamed, reordered and deleted, with
undo, redo and reset. Customization must never freeze the app or change what a feature does.

This document is Phase 1 of his plan: the audit, the architecture and the data model, written
before any interface code. It starts from `sandy-task-home-layout`, which made «اليوم» and Home
control ordered lists of `kind:ref` strings with a list editor. That model is replaced, not
built on: his words the same morning were no layering of a new system over an old one, so every
old arrangement path is removed in its own commit and only its stored data is migrated (section
9).

## 1. Audit of the app as it stands

### 1.1 Navigation

`MainTabView` holds three tabs, each its own `NavigationStack`: «اليوم» (`TodayView`), Sandy
(`ChatView`) and My Life (`LifeView`, which is `LogView(isLife: true)`). Profile is a sheet from
the avatar on «اليوم». Every other screen is pushed from one of those with a `NavigationLink`
whose destination is built in place (no path binding), or opened as a sheet from a deep link,
a notification or Spotlight (`notifs.pendingRoute`, `DeepLinkRouter`). Tapping a tab that has a
screen pushed rebuilds its stack (`resets`).

Consequence for customization: a component that opens a feature can push its screen from any
page that sits inside one of those stacks, which every page does. No navigation state has to be
shared between pages.

### 1.2 Screens, and which are eligible as pages

| Screen | What it is | Eligible as a page? |
| --- | --- | --- |
| «اليوم» `TodayView` | header, then 8 parts (`sandy_line`, `waiting`, `up_next`, `rest_of_day`, `anytime`, `habits`, `places`, `spent`) already drawn by key since `sandy-task-home-layout` | Yes, built-in page `today` |
| Home control `ControlView` | 5 parts (`devices`, `timers`, `robot`, `scenes`, `boards`), drawn by key | Yes, built-in page `home` |
| My Life `LogView(isLife:)` | a filtered, searchable day-by-day log with cards on top | Yes, built-in page `life`: a canvas above the log. The log itself is one scrolling list with its own filters and search and is not split into components (see 7.3) |
| Chat `ChatView` | the conversation | No: its layout is the conversation |
| Profile, settings, account | system screens | No: a safety line (sign-out, delete) stays where he expects it |
| Feature screens (Focus, Weather, Photos, Tables, Browser...) | leaf screens with one job | No as pages; yes as components (a shortcut that opens them) |
| Custom pages | new | Yes, as many as he makes |

### 1.3 Components that exist, and what each depends on

| Kind | Refs | State it needs | Today drawn by |
| --- | --- | --- | --- |
| `section` | the 13 keys above (12 once «places» becomes three shortcuts). Keys are unique across screens, so a key alone says which screen family it belongs to | the family's stores: Today parts read `ItemsStore` (tasks, habits), `SchedulesStore`, `DailyNudgeStore`, `WeatherStore`, `LogStore(expense)`, `HubStore`; Home parts read `DevicesStore`, device timers, `RobotStore` (scenes), boards | private builders inside `TodayView` and `ControlView` |
| `feature` | 18 shortcuts (`focus`, `focus_history`, `home`, `robot`, `weather`, `photos`, `reminders`, `expenses`, `tasks`, `people`, `skills`, `rules`, `suggestions`, `idle`, `browser`, `listen`, `tables`, `persona`) | `AppState` switches (a feature switched off is not shown or offered) | `FeatureShortcuts` |
| `device` | any of his devices by name | `DevicesStore` | `DeviceTile` through `DeviceTileRows` |
| `page` (new) | a custom page id | the layout itself | new: a link that opens the page |

### 1.4 State management today

Each screen owns its stores as `@StateObject`s (`LoadableStore` subclasses). They restore a disk
snapshot first (`restoreSnapshot`), then load; edits are optimistic. Two screens that both show
devices each own a `DevicesStore`, so the same data is already read per screen, not shared. The
layout itself was one `ScreenLayoutStore` per screen, holding that screen's list.

### 1.5 Conflicts between the request and the architecture, and what this design does

1. **Moving a built-in part to another page.** A Today part was a private builder inside
   `TodayView`, reading `TodayView`'s stores and opening `TodayView`'s edit bubbles. It cannot be
   drawn anywhere else as it is. Silently keeping parts on their own screen would limit the
   feature. Solution: each built-in screen becomes a *section host*: the screen can be shown
   whole, or embedded with only some of its parts and no frame (`TodayView(embedded:)`,
   `ControlView(embedded:)`). A page that holds a foreign part draws it through one embedded
   host of that family per page, which owns that family's stores once for the page however many
   of its parts are placed there. No feature code is duplicated: the part is drawn by the very
   code that draws it on its own screen.
2. **Free positioning on a phone.** A vertical, scrolling, dynamic-type, right-to-left screen
   has no fixed canvas for absolute x/y coordinates; absolute placement breaks on rotation, text
   size and screen width. Solution: position is order in a 12-column flow grid plus a per
   component span and an optional *start a new row* flag. That gives quarter, third, half,
   two-thirds, three-quarters and full widths, side-by-side placement and a component alone at
   the start of a row, and it always fits the screen.
3. **Renaming a built-in page.** «اليوم», Sandy and My Life are tab names drawn from
   localization and used by Spotlight and deep links. Solution: built-in pages keep their names
   and cannot be deleted; custom pages are fully his.
4. **Instruments profiling** cannot run in the cloud build. Solution: the engine is pure Swift
   with no UI, so its costs are tested directly (large layouts, operation counts, no change
   publishes nothing); the on-device checks are listed in 8.3.

## 2. Architecture

```
LayoutDocument (value, Codable, versioned)        pure Swift, Foundation only
   └─ LayoutPage[]  └─ ComponentInstance[]
LayoutEngine (pure functions over a document)     add, move, resize, duplicate, hide, pages...
LayoutHistory (undo/redo of documents)            value type, capped
GridPacker (rows from spans)                      pure, no geometry
ComponentCatalog (capabilities per kind)          sizes, styles allowed, defaults
        │
LayoutRepository (actor)                          disk cache + network, off the main thread
LayoutStore (@MainActor)                          holds the document, one PageModel per page
PageModel (ObservableObject, one per page)        publishes only when its own page changed
        │
PageCanvas (SwiftUI)                              draws a page: rows of SpanRow (a Layout)
ComponentView                                     section / feature / device / page link
CustomizeSession (@MainActor, editor only)        draft document + LayoutHistory
```

The engine, history, packer and catalog live in `ios/SandyApp/Features/Layout/Engine/` with no
UIKit or SwiftUI import, so the same files compile into the app and into a Swift package
(`ios/Package.swift`) whose tests CI runs on macOS. Business logic never moves: a component
holds a key and a size, and the feature's own view draws it.

### 2.1 Rules the architecture keeps

- **No giant shared state.** `LayoutStore` is not observed by views. Each page view observes its
  own `PageModel`, and `LayoutStore.apply(_:)` compares every page with its old value and
  publishes only pages that changed. Changing a component on a custom page does not re-render
  «اليوم».
- **Stable identifiers.** Every component instance has its own id (`c_` and 10 random
  characters, made once). Ids from the migration are derived from the old item so a migration
  repeated on two phones agrees. SwiftUI identity in the canvas is the instance id.
- **No rebuild during a drag.** Drag and drop uses `draggable`/`dropDestination` with the
  instance id as the payload. Nothing in the document changes until the drop; the only state
  that changes while dragging is the target highlight of the one component under the finger.
- **No `GeometryReader`.** Widths come from a custom `Layout` (`SpanRow`) that divides the
  proposed width by span. Heights come from content with a minimum per height class.
- **Nothing heavy on the main thread.** Encoding, decoding, disk writes and network calls run in
  `LayoutRepository`, an actor. Saving is debounced and coalesced: a burst of edits is one save.
- **Edit mode is separate.** The canvas outside edit mode has no drop targets, no handles and no
  extra state; the editor works on a draft and the live page shows the draft only while editing.

## 3. Data model (schema version 2)

Stored on `sandy_users.ui_layout`; served by `GET /api/layout`.

```json
{
  "version": 2,
  "rev": 12,
  "pages": [
    {"id": "today", "kind": "builtin", "title": "", "icon": "", "density": "comfortable",
     "dismissed": ["section:spent"],
     "components": [
       {"id": "c_k3j9x0aa1b", "kind": "device", "ref": "fan", "span": 6,
        "height": "regular", "style": "tile", "icon_size": "medium",
        "hidden": false, "newline": false, "config": {"controls": "all"}},
       {"id": "m_section_habits", "kind": "section", "ref": "habits", "span": 12}
     ]},
    {"id": "home", "kind": "builtin"},
    {"id": "life", "kind": "builtin"},
    {"id": "p_q8w2e7r1t0", "kind": "custom", "title": "المطبخ", "icon": "fork.knife"}
  ]
}
```

| Field | Meaning | Values |
| --- | --- | --- |
| `version` | schema version | 2 |
| `rev` | server revision, +1 on every write; a save names the rev it started from | int |
| page `id` | `today`, `home`, `life`, or `p_` + 10 characters | |
| page `kind` | `builtin` or `custom` | |
| `title`, `icon` | custom pages only | title 1 to 40 characters; SF Symbol name |
| `density` | spacing of the page | `compact`, `comfortable` |
| `dismissed` | built-in parts of this page he removed, so a part a newer app adds still appears and a removed one never returns | `section:<key>` |
| component `id` | stable instance id | |
| `kind`, `ref` | what it is | see 1.3 |
| `span` | width in a 12-column grid | 1 to 12, clamped to the kind's range (5.1) |
| `height` | height class | `compact`, `regular`, `large` |
| `style` | presentation | `icon`, `tile`, `card`, `row` |
| `icon_size` | icon size | `small`, `medium`, `large` |
| `hidden` | kept on the page, not drawn; restorable | bool |
| `newline` | starts a new row | bool |
| `config` | per-instance settings, small and checked | `label` (his own name for it, at most 40 characters), `controls` (`all` or `main`, devices) |

Limits, as safety caps and not product limits: 30 pages, 120 components a page, 600 in all.

### 3.1 Migration from the home-layout format

`sandy_users.layouts.<screen> = {items: ["kind:ref"...], hidden: ["section:..."]}` becomes the
`today` or `home` page: each item becomes a component with id `m_<kind>_<ref>` (made safe), its
kind's default size; `hidden` becomes `dismissed`. A screen never arranged gets its default page.
The migration runs when a document is first read and is written back on the first save. The app
opens on its cached v2 copy, or on the pages as they start until the server's first answer.

### 3.2 Reading a page

What is served is the page as it stands: components whose ref is gone (a deleted device, a
custom page deleted, an unknown key) are dropped; a built-in part of the page that is neither
placed nor dismissed is appended (a part a newer app adds), never one he removed. A section of
another family placed on a page stays there; its own family page lists it as placed elsewhere
only if he removed it there.

## 4. Persistence and sync

- **Server, per user**, under his tenant. `GET /api/layout` reads it; `PUT /api/layout {doc,
  base_rev}` validates and cleans the whole document, rejects a stale `base_rev` with 409 and the
  current document, pushes the previous document on a capped history (20) and clears the redo
  stack. The editor undoes, redoes and resets on its own draft and saves the result, so the app
  needs no other route; talk's undo and redo step through the server's history. Every write
  tells the phone (`{"sync": "layout"}`).
- **Phone**: `LayoutRepository` keeps the last document on disk per account and opens on it, then
  reads the server's. An edit shows at once (optimistic), the save goes out debounced, and a 409
  takes the server's document and says the screen changed elsewhere. Sign-out clears it
  (`SessionReset`).

## 5. Components, sizes and the editor

### 5.1 Capabilities per kind (`ComponentCatalog`, mirrored on the server)

| Kind | span range (default) | heights | styles (default) | icon sizes |
| --- | --- | --- | --- | --- |
| section | 6 to 12 (12) | regular | none | none |
| feature | 3 to 12 (4) | compact, regular, large | icon, tile, card, row (tile) | yes |
| device | 4 to 12 (its own width: half a row, a remote with many buttons the whole row) | regular, large | tile | no (its own icon) |
| page | 3 to 12 (6) | compact, regular, large | icon, tile, card, row (tile) | yes |

A size outside a kind's range is clamped on read, so an invalid configuration never draws.

### 5.2 Rows

`GridPacker` walks the page in order: a component goes on the current row while the row's spans
fit in 12 and it is not marked `newline`; otherwise it starts a row. A row's components share
the row's width by span (`SpanRow`); a row that is not full leaves the rest empty, so changing
one component's size never stretches another.

### 5.3 The editor (customize mode)

Opened from «رتّب الصفحة» on any page. The page itself becomes the editor (immediate preview):
each component gets an outline, a remove button and a menu (size, style, icon size, start a new
row, duplicate, hide, move to another page, rename, controls for devices). Components are dragged
onto each other to move (the target shows a bar where it will land) or onto the end zone. A
toolbar holds Undo, Redo, Add, Pages and Done; Cancel throws the draft away. Add opens the
catalog for this page (its own parts he removed, parts of other screens, features he can see, his
devices, his pages), with search. Pages lists custom pages to make, rename, reorder and delete,
and resets a page or all of them.

The list editor from `sandy-task-home-layout` is removed (section 9); VoiceOver users get the
same actions as accessibility actions on each component (move up, move down, size, remove).

## 6. From talk (chat, the app's call, the robot's call)

`screen_layout` gains the same verbs as the editor: `show`, `add`, `remove`, `move` (within a
page or `to_page`), `resize` (`size`: small, medium, large, full, or `span`; `height`; `style`),
`duplicate`, `hide`, `unhide`, `page_create`, `page_rename`, `page_delete`, `page_move`, `undo`,
`redo`, `reset`. A page is named by `today`, `home`, `life` or a custom page's title. Talk writes
through the same server engine as the editor, so the two can never disagree, and the robot has
it through its call.

## 7. Decisions and their reasons

1. **Server engine and app engine are separate implementations** of one documented model, kept in
   step by tests on both sides (the catalog lists, the ranges and the migration are checked
   against each other from the Swift source, as `test_app_screen_layout.py` already does).
2. **Whole-document saves with a revision** instead of operation logs: a document is a few
   kilobytes, one user edits it, and a whole document is always valid after a clean.
3. **My Life's log** stays one list: splitting a filtered, searchable feed into movable pieces
   would break its search and filters. Its page is the canvas above the log.

## 8. Performance plan and testing

### 8.1 Engine tests (Swift package, run in CI)

Add and remove; move within and between pages; duplicate (new id, same ref and config);
independent resize (other components untouched); save and restore (encode then decode equals);
restart persistence (repository file round trip); undo and redo, including a new edit clearing
redo; empty pages; a 600-component document (operations and packing stay linear); invalid
documents (unknown kinds, bad spans, duplicate ids, unknown pages) cleaned not crashed; repeated
operations; migration from the v1 format; `PageModel` publishes only for a changed page.

### 8.2 Server tests

The same verbs on the store, the routes (save, stale revision, undo, redo, reset, v1 adapter,
guest, other tenants) and the tool from talk.

### 8.3 What he checks on the device

1. Drag a component across a long page with many devices: no stutter, the page does not jump.
2. Resize a device tile from half to full: only that tile changes.
3. Scroll «اليوم» with edit mode off: same smoothness as before.
4. Change something by voice while «اليوم» is open: only that page redraws.
5. Kill the app and open it in airplane mode: the last arrangement shows.

## 9. What is removed

His words, 20 Dec 2026: no new system stacked on an old one; old arrangement code goes. Each
removal is its own commit, with the tests that pinned the old behaviour rewritten for the new.

| Old | Why it goes | Replaced by | Data |
| --- | --- | --- | --- |
| `features/screen_layout.py` as ordered `items`/`hidden` lists per screen | a second model of the same thing | the same module rewritten around the page document | `sandy_users.layouts` read once by the migration, `$unset` on the first write |
| `GET/POST/DELETE /api/layout/<screen>` | one screen's list; a v1 adapter would keep two write paths alive | `GET/PUT /api/layout` | none; an app built before this shows each screen's own order until he builds again |
| `ScreenLayoutStore`, `ScreenLayout`, `LayoutItem`, `LayoutBlock` | per-screen list state and a fixed grouping (three shortcuts a row, devices two a row) | `LayoutStore`, `PageModel`, `GridPacker` | the phone's cached `layout.<screen>` copies are no longer read (two small files, cleared with the rest of the cache at sign-out); the server's migration is the one that counts |
| `LayoutEditor` (the list sheet) | a second editor beside the canvas | customize mode on the page itself | |
| `FeatureShortcuts` | fixed size and style | `ComponentView` feature styles | |
| Today's «places» row (Focus, Home, robot) and its `place(...)` builder | a fixed shortcut row next to movable shortcuts | three `feature` components on the default «اليوم» | migrated: a layout that had `section:places` gets the three features in its place |
| `screen_layout` tool's v1 arguments that only made sense for lists | | the verbs of section 6 | |

What stays, because it is a part's own content and not page arrangement: the device squares of
the `devices` part, grouped by room (`DeviceTileRows`), and each screen's own drawing of its parts.
