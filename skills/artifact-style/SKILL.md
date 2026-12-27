---
name: artifact-style
description: Use alongside artifact-design when building, redesigning or reviewing an Artifact page for an audience, or when a page is cluttered, buries its point, or looks like the default artifact style. What goes on a page other people will read, in what form, and how hard to cut it. Tufte- and Lupton-informed rules for shared pages (explainers, reports, trackers, findings).
---

# Artifact style

`artifact-design` holds the page contract (tokens, theming, libraries, layout limits) if your setup has it. This skill holds the content and typography rules: what the reader sees, in what form, and how it is set. Load both when available. For a page that plays a system step by step, also load `system-flow-page` if installed.

The bar is Edward Tufte's for information and Ellen Lupton's (*Thinking with Type*) for typography. A page **engages** the reader and stays **clear** to a skimmer. When those pull apart, clarity wins.

## Steps

1. **Name the reader and the finding.** Write down who reads the page, whether a presenter is in the room, and the one sentence they should leave believing. Status notes for the author (reminders, "next for me") go somewhere else, never on a shared page.
   Done when you can state the reader and the finding, each in one sentence.
2. **List the claims with their evidence.** Each claim gets its source and its weight: how many runs or documents back it, and whether it was demonstrated or is theoretical. A claim with no source goes on an open-questions list, not on the page.
   A number made by your own script names the known case the script was checked against. Comparison scripts have an error rate too.
   Done when every claim on the page can point to a run, a file or a record.
3. **Pick a form for each claim** from the rules below. The shape of the data should be the finding.
4. **Check the data may leave.** A hosted page is stored by a third party. Client data, and anything under an internal-hosting rule, stays off it, even for a proof of concept: the prototype becomes the app. Build it locally instead.
   Done when you can say why each dataset on the page may leave the company.
5. **Build** the page in the target viewer or hosting flow.
6. **Cut.** Read every sentence and remove hedges, restated numbers and throat-clearing. A good cut takes a draft to about half its length. See Words below.
7. **Cold read.** Have a zero-context reader, posing as the real audience, read the page file (use the `cold-read` skill if you have it). Fix what it confirms.

## Information

- **The hierarchy shows on first load.** Before reading a word, a skimmer can tell what matters most, what supports it, and what is detail. Size, weight and position carry that order. Clutter flattens it: when everything shows at the same weight, nothing stands out. The finding and the claims under it sit in plain view. Detail recedes (smaller, lighter, lower) or moves one click away. A caveat that changes a finding is part of the finding, so it stays in view.
- **Popovers hold detail, never the point.** Test: hide every popover, and the page still makes its case. A popover may hold what a skimmer can skip: inputs and outputs, sources, code. It never holds the finding, a caveat that changes it, or anything the reader needs to judge a claim. One layer only: nothing inside a popover opens another.
- **Label data directly** at the line, bar or dot. A separate legend makes the reader look back and forth.
- **Sorted tables and small multiples** beat stat tiles. Sort by the value that matters. A table row with a small segmented meter scans fast, and so does a sorted dot matrix.
- **Show holes as rows.** A known gap gets its own row with empty cells, not a footnote.
- **One worked example throughout.** If the page needs a sample document or record, invent one and reuse it in every section, so the reader learns it once.
- **Evidence weight beside each claim**, in small type: "n = 20 filings", "1 run, not repeated", "design only".
- **Caveats go in small footnotes** under the section they qualify. They stay visible but look secondary. A sidebar at body weight pulls the eye off the point.

## Typography

Screen-adapted rules from Ellen Lupton, *Thinking with Type* (2nd rev. ed.):

- **Economy of signals.** Mark each hierarchy level consistently with spatial cues (indent, spacing, placement) or graphic cues (size, weight, style). Keep cues per level sparse (usually two, at most three). Inside body text, emphasize a word or phrase with **one** signal (italic is standard; bold or small caps work too)—never stack two or more, and avoid color alone unless it survives dark-mode inversion and contrast checks.
- **Match x-heights inline; pair for contrast across lines.** When mixing two faces on the same line or tier (e.g., inline code in prose), match x-heights optically (`font-size-adjust: ex-height` or a tuned `em` scale), not by point size. Across separate lines or tiers, pair faces or weights for clear contrast—never two that are "too close for comfort" (e.g., regular beside medium, or two look-alike serifs).
- **Tracking (`letter-spacing`).** Add a little space to all-caps and small-caps labels (`0.04em`–`0.08em`), and consider a slight bump (`0.01em`–`0.02em`) on light-on-dark reversed text. Never loosely track lowercase prose (especially italics), and avoid negative tracking at body sizes.
- **Line spacing.** Set body prose to `line-height: 1.4`–`1.6`; tighten headings to `1.1`–`1.25` as long as ascenders and descenders clear. (Print software's 120% auto default is too tight for long screen reading.) If mixed inline sizes stretch one line box, adjust inline `line-height` or `vertical-align`.
- **Numerals, quotes, and tables.** Set `font-variant-numeric: tabular-nums lining-nums` on tables, metrics, and aligned numeric columns so digits line up vertically. Use curly quotes and apostrophes (`“ ” ‘ ’`) in prose; reserve straight primes (`' "`) for feet, inches, and code. Keep tables out of "cell prisons"—let aligned columns imply the grid and use minimal horizontal rules.
- **Alignment.**
  - **Flush left, ragged right** is the default: word spaces stay even. Set a readable measure (`max-width: 60–75ch`) and optionally `text-wrap: pretty` to avoid jagged edges.
  - **Justified** only in wide columns where word spacing won't leave gaps; avoid on narrow viewports. CSS `hyphens: auto` requires `lang="..."` on `<html>`.
  - **Centered** only for short titles or formal blocks. Use `text-wrap: balance` rather than hard `<br>` breaks that mangle narrow screens.
  - **Flush right, ragged left** only for short marginalia or captions tied to an adjacent column. Do not hack negative margins for hanging punctuation (browser support is uneven).
- **One paragraph signal.** Use **either** paragraph spacing (about half a line of space-after, usually best for skimmers on the web) **or** a first-line indent (`p + p { text-indent: 1em }`, never after a heading)—never both.
- **Keep essential captions adjacent.** If a caption is needed to understand a visual, put it right beside it in small muted type (a hairline rule or subtle tint at most; skip heavy boxes and overlays). Data labels still go directly on the mark.

## Structure

- **One tab per section when the sections are peers.** On a long scroll, readers skip the later sections, because position implies they matter less.
- Headings state the point ("Two of six checks catch white text"), not a topic ("Results").
- Open items are questions, each naming who can answer it, under a plain heading such as "🔥 Stuff we need to figure out". Not "Questions for the room".
- Cover what was done and why it works. Options you considered and dropped stay out.

## Words

- Write like Hemingway carving each word into his own back. Lead with what the thing is and does, in plain words.
- Gloss every term of art at first use, or swap it for a plain word. Shorthand the team shares reads as a private language to anyone else.
- **Plain labels.** A theme sets the look and the headline. Statuses, column headers, legends and sort names stay plain (Done, In progress, Blocked, Not started). The exception is a theme so apt that its words explain instead of decorate.
- Changes are stated as absolute facts ("added 2026-12-01"). "New since Friday" means nothing to a reader who never saw Friday's version.
- Refer to chart marks by meaning ("the dashed line"). Color names flip when dark mode inverts them.
- Say the title aloud once. Make sure it can't be read as innuendo or internet slang.

## Look

- **Not the default artifact look.** Pick one setting from the subject's own world (a light table, a QC hang tag, a vault door) and let it shape the palette and the headline.
- When a page goes to the people whose work it describes, pick a setting that doesn't suggest blame. Manila dossiers, scales of justice and a thumb on the scale all read as accusations.
- Body text uses a sturdy sans-serif. A thin serif in light text on dark is hard to read. Serifs can stay in headings.

## Build notes

- **Tabs that keep the intro in view:** give panels prefixed ids (`p-<key>`) that never equal the URL hash, and write the hash only when the user clicks a tab. A panel id that matches `#hash` triggers the browser's native anchor jump and scrolls the intro off-screen.
