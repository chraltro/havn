# Simple view: design file

Direction B, *Kaiskilt* (quay sign), from `docs/mockups/simple/b.html`. The reasons
for the pick are under "The pick" in `docs/mockups/simple/README.md`. Read this file before building or changing a page under `frontend/src/simple/`.

The reference is the sign on a quay: one number, readable from the water, with the small print
under it.

## Structural rules

1. **One figure per answer at sign size.** On the first page an answer is a title, one number at
   64 px, one sentence and one line about its checks. Tables and charts live on the answer page.
   Reason: the reader comes for the number and for a reason to trust it, in that order.
2. **Actions stand on the bottom edge of the viewport on every screen.** One bar, fixed, with the
   primary action last. In a step it also carries the count or state the action depends on.
   Reason: the button is in the same place on every step, and under the thumb at 390 px.
3. **What needs a decision comes first.** Column review lists hidden columns first, one per line
   with table and reason. Visible columns follow, grouped by table. The bar counts both groups,
   and the visible count jumps to that group. Reason: a column the detector missed is among the
   visible ones, below the fold, so the reader must be told how many there are and be taken there.
4. **Text column 800 px, tables wider.** Titles, sentences and forms keep the left-aligned text
   column. Result, preview and drill tables may use up to 1200 px, with ruled rows of 36 px and
   right-aligned tabular figures. Reason: revenue per customer per month does not fit a sentence's
   measure, and squeezing it hides the numbers the checks are about.
5. **A sentence states only what the server returned.** The line under the figure is composed from
   the answer's own rows. If a fact is not in the response, the line is shorter. Reason: this page
   exists to be believed.

## Tokens

Colour, radius and font come from the `--havn-*` variables of the active theme. There are no
others. Numbers below live as custom properties at the top of `frontend/src/simple/simple.css`,
and are changed there only.

| Token | Value | Under 560 px |
| --- | --- | --- |
| Figure | 64 px / 1.0, weight 500, -0.02em | 44 px |
| Step title (`h1`) | 40 px / 1.1, weight 500, -0.015em | 30 px |
| Group title (`h2`) | 20 px / 1.3, weight 500 | same |
| Answer title | 17 px / 1.4, weight 500 | same |
| Lead | 16.5 px / 1.55, 62ch at most | same |
| Body | 15 px / 1.5 | same |
| Small print | 13.5 px / 1.5 | same |
| Table cell | 14 px, row 36 px | same |
| Spacing unit | 4 px; steps 4, 8, 12, 16, 24, 36 | same |
| Page side | 40 px | 20 px |
| Button height | 44 px in the bar, 34 px in a row | 44 px in both |
| Radius, controls | `--havn-radius` | same |
| Radius, sheets | `--havn-radius-lg` | same |
| Status mark | 10 px square, 2 px radius, always followed by words | same |

## Meeting reports and paper

- In a report the figure is 0.7 of sign size: there are several on one page, and the report has a
  title of its own above them. The order in a section is figure, comparison, comment, chart, rows,
  checks. A section never drops its checks; one without any says "not checked".
- What a person writes is saved while they type. The page says so once, in words, and speaks up
  only when saving failed. There is no "Saved" indicator.
- Sharing and scheduling stand under the report with their own buttons, because each depends on a
  choice beside it. The bar holds what is done to the report itself.
- Paper and the shared page are light whatever the theme. Their colours are the havn Light values
  on white and are written out in `simple.css` under `.sv-paper` and `@media print`: the one
  exception to taking colours from the theme. Change both blocks together.
- On paper: A4, page numbers in the margin, no bar and no buttons, 28 px title, 44 px figure base,
  26 px table rows. A chart, a table and a set of checks are never split over two pages.

## Motion

| What | Value |
| --- | --- |
| Step leaves | opacity, 120 ms |
| Step enters | opacity and 6 px upward, 180 ms |
| Frame height | 200 ms |
| Column moves between lists | 220 ms, from its old position to its new one |
| Hover and focus | 120 ms |
| Easing, all of the above | `cubic-bezier(0.2, 0, 0, 1)` |
| Pending screen appears after | 300 ms |

The travelling column row is the one element that moves on its own account. With
`prefers-reduced-motion: reduce` it changes place at once and steps only fade.

## States

- Hover changes the border, active moves the control 1 px down, focus is a 2 px accent outline
  with a 2 px offset. Disabled keeps its label and drops to 55 % opacity.
- Empty: one sentence and the one action that fills it, in the bar.
- Loading: nothing for 300 ms, then words. No shimmer.
- Failed check: the square turns red and the sentence states the difference. Words carry the
  meaning; colour repeats it.

## The default look

What a wizard like this looks like when nobody decides anything. Off limits:

1. A centred column of 560 to 640 px.
2. A numbered step rail on the left that names every step.
3. Inter or Source Sans at 17 px with 28 px semibold titles.
4. Off-white ground, a deep blue action colour, muted green for done, amber for attention.
5. Large selectable cards with an icon and a line of description.
6. A live preview table of the first 20 rows after each step.
7. An outlined icon set at 1.5 px stroke.
8. Slide-and-fade between steps, a pulse on completion, skeleton shimmer.
9. "We found 1,204 rows" copy, with technical terms behind "Show details".
10. A final review screen with a small flow diagram.
11. A "nothing leaves this machine" note beside credential fields.
12. Autosave with a "Saved" indicator.

Fixed by the build prompt although the sheet lists it: one step on screen at a time, and the fade
with a 6 px rise.
