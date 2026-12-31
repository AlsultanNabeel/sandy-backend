# Sandy's look in the app

One idea: every colour comes from Sandy's own body and home. She lights the screen, and everything
else is quiet. It is dark only: there is no light version, and the app does not follow the phone's
light mode. Since 30 Dec 2026.

The values live in one file, `ios/SandyApp/DesignSystem/Theme.swift`, compiled into the app, the
widgets and the share sheet. No screen writes a colour, a font or a corner of its own.

## Colour

| Token | Value | For |
| --- | --- | --- |
| `home` | `#020A1B` | behind every screen, never plain black |
| `surface1` | `#04153A` | cards, fields, sheets |
| `surface2` | `#0A2660` | second buttons, his own messages, the empty part of a line |
| `deep` | `#02379C` | the light behind her on a stage |
| `body` to `bodyEnd` | `#1368D5` to `#0F5BC0` | the main button, and what is switched on: two in view at most |
| `rim` | `#43BAFE` | lines that fill: progress, a budget, a chart's best |
| `ice` | `#8FDBFD` | icons, links, small numbers |
| `eye` | `#F2FEFF` | titles, and words on `body` |
| `text` | `#E2F3FC` | reading |
| `quiet` | `#96B2D2` | second lines |
| `warning` | `#FFB648` | something needs care, never decoration |
| `bar` | `#031029` | the bar with the tabs |
| `line` | `ice` at 12% | the hairline between two rows of a card |

Every word reads at 4.5:1 or more on every ground (`IdentityTests`). There is no red button, no
green tick and no colour per kind of thing: deleting and hanging up are quiet buttons that say what
they do.

## The light round the screen

`EdgeLight.swift`. A soft glow with no line, on the phone's own screen edge, under its real corners
(`ScreenCorners`, by the screen's pixels). Sandy herself never changes colour.

| Light | She |
| --- | --- |
| blue, faint | is here |
| white | listens |
| red | thinks |
| blue, stronger, moving with her voice | speaks |

The state is always said in words too. White and red are for this light only. It breathes over four
seconds; under Reduce Motion and in Low Power Mode it is still. `SandyLight` holds what she is doing:
a call leads, then the chat.

## Letters

Readex Pro, Arabic and Latin drawn together, under the SIL Open Font License 1.1; the licence ships
beside the files in `Resources/Fonts`. The sizes, each
following the text size: number 56, title 30, heading 20, body 17, quiet and label 15.

## Shape

- Side margin 24, 32 between groups, 44 points to a finger, a row 56 high, a main button 52.
- Buttons and fields are round like her arms (26), cards 20, sheets 32, a picture or a digit 16.
- One level of card: a flat fill, with no line round it, no shine and no shadow. Rows that belong
  together stand in one card with a hairline between them.
- Icons are SF Symbols in outline, in `ice`.

## Place

- Four tabs, always there and always named: Today, Sandy, Home, My Life. His account is in the same
  corner of all four. No screen covers the bar but the call.
- What he needs is on the screen, by its name. A gesture (a swipe, a long press) is only ever a
  shorter way to something a tap also does.
- Every screen says what to do on it: one with nothing yet shows examples or the way to add, never
  an empty page.
- What he does often is at most two taps from Today; everything she can do is on one page,
  «كل إشي بعمله», with the words that ask for it.
- The system's own pieces come first: its tabs, titles, back, search, menus, sheets and haptics.
- A list is cards of rows (`SandyCard`, `CardGroup`, `CardRows`); a screen about one thing has her at
  the top in her own light (`StagePage`); work opens from the bottom with its main button by the
  thumb (`SandySheet`, `.smallSheet`).

## Her mark

`SandyMark`: her head, the light as a crescent on top, her two leaning eyes. Never stretched,
tilted, recoloured or turned round in Arabic. In the widgets, the call and focus on the lock screen,
the share sheet, the tab bar and the app icon. The name's drawings are `WordArabic` and
`WordEnglish` in the assets.
