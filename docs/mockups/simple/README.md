# Simple view: three directions

Static HTML from before the simple view was built. Open a file in a
browser. The dashed strip at the top is mockup chrome: it switches between the two screens, the
placement of the "Simple view" link in the engineer rail, and the theme (Auto follows the OS).
"Designnotater" shows numbered pins and the reasoning for each.

| File | Direction | Density | What carries the layout | How a step is framed | The one moving element |
| --- | --- | --- | --- | --- | --- |
| [a.html](a.html) | Tidevannstabell (tide table) | High: 14 px body, 32 to 40 px rows | Ruled columns read across, as in a printed tide table | Left-aligned sheet under the header, sticky foot with count and button | A 2 px rule under the header that fills to the step (400 ms) |
| [b.html](b.html) | Kaiskilt (quay sign) | Low: one figure at 64 px per answer | The type scale: one number at sign size, everything else small | Title at 40 px with "5 av 6" after it, action bar fixed to the viewport bottom on every screen | A column row travelling between the Hidden and Visible lists (220 ms) |
| [c.html](c.html) | Sjøkart (sea chart) | Medium | Two panes: a 340 px legend with the step and actions, a working surface with the content | The legend pane holds title, body, scale bar, count and button; content sits on the surface | The marker on a six-tick scale bar sliding to the current step (300 ms) |

All three use the `havn-dark` and `havn-light` tokens from `frontend/src/themes.js` under their
own `--havn-*` names, Outfit as the default font theme, and no colour or typeface of their own.
Every number is from the sample company workspace built through the wizard with
`HAVN_DEMO_END_MONTH=2026-11`: revenue per customer per month, outstanding per customer, the
reconciliation figures, and the 29 columns of the four loaded tables with the six the detector
hides (the customer's `name` among them: a customer can be a private person or a sole
proprietorship named after its owner). The copy is in Norwegian.

## The pick

**B, Kaiskilt**, 2026-12-21.

- B opens with the number and one line that says what it agrees with. A puts four columns of
  detail beside it, which suits the engineer view's reader. C fills the first phone screen with
  source details and actions before any answer.
- B's column review starts with the six hidden columns and why. In A and C they are spread
  through 29 rows.
- Known weaknesses, handled in `docs/internal/simple-view-design.md`: visible columns fall below
  the fold, so the bar counts them and links to them; wide tables outgrow the text column, so
  they take A's ruled rows at up to 1200 px; the sentence under a figure may only use facts the
  API returns.

## The default look

What a wizard for non-technical users looks like when nobody decides anything. Off limits:

1. One centred column of 560 to 640 px, one question per screen.
2. A persistent numbered step rail on the left that names every step.
3. A humanist sans (Inter or Source Sans) at 17 px body and 28 px semibold question titles.
4. Off-white ground, one deep blue action colour, muted green for done, amber for attention.
5. Large selectable cards with an icon or logo and a one-line description.
6. A live preview table of the first 20 rows after each step.
7. One outlined icon set at a 1.5 px stroke, always paired with a label.
8. Slide-and-fade of 150 to 200 ms between steps, a pulse when a step completes, skeleton shimmer while waiting.
9. Second-person copy of the "We found 1,204 rows" kind, with technical terms behind a "Show details" toggle.
10. A final review screen with a one-sentence summary and a small left-to-right flow diagram.
11. A "nothing leaves this machine" reassurance next to credential fields.
12. Autosave with a "Saved" indicator.

One step on screen at a time and a fade between steps were given; the directions vary everything
around them. None of the
three uses a left step rail, a centred column, selectable cards, an icon set or a preview table.

## Directions considered

Listed with an estimate of how common each is for a brief like this; everything above 0.10 or on the list of defaults was dropped.

| Direction | Estimate | Kept |
| --- | --- | --- |
| Centred column with a step rail | 0.45 | No, the mode |
| Bento grid of answer tiles | 0.20 | No |
| Split pane: question left, live preview right | 0.15 | No, a preview is a default |
| Pilot's checklist: each step a checklist card | 0.12 | No |
| Conversation-style steps | 0.12 | No, banned |
| Harbour log book: answers as dated log entries | 0.07 | No, the first page is not a timeline |
| Tide table: ruled columns, tabular figures | 0.06 | A |
| Quay sign: one figure at sign size, bottom action bar | 0.05 | B |
| Sea chart: legend pane and soundings | 0.04 | C |
| Lighthouse light characters as status signals | 0.03 | No, does not serve the job |

## Notes that apply to all three

- The onboarding illustrations in `frontend/public/onboarding/` were looked at and left out:
  they are lit isometric dioramas drawn for a dark ground, with lamps and beams that read as
  glow, which the prompt bans, and they do not carry to `havn-light`. The directions take the
  harbour from tide tables, quay signs and sea charts instead.
- The "Simple view" link sits first in the rail's lower group, above Agent and Settings. Under
  760 px the rail becomes a bottom bar that hides that group, so the link does not show on a
  phone; the simple view is reached there through `/simple` or `default_view`. See "Plassering".
- `/api/simple/home` returns the first five rows of an answer, which for a monthly answer is the
  oldest month. Every direction shows the latest month, so the preview needs ordering by the
  grain column, newest first.
- The linter from the anti-slop skill passes on all three files except one rule: it fails Outfit
  as a default typeface. Outfit is havn's default font theme and the prompt forbids adding a
  typeface, so that rule is overridden here.
