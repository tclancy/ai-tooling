---
name: artifact-style
description: Use alongside artifact-design (if installed) when building, redesigning, or reviewing a shared page for humans—decision memos, explainers, PR walkthroughs, trackers, findings—especially when a page feels like AI-generated slop, buries its point, or looks like the default template. Covers anti-Claudese prose, hierarchy, and screen typography. Load references/data-display.md when the page shows numbers, comparisons, or charts.
---

# Artifact style

`artifact-design` holds the page contract (tokens, theming, libraries, layout limits) if your setup has it. This skill keeps shared pages **human-readable** so a coworker can actually read one and make a decision instead of feeding it to their own AI to summarize.

- For pages that show numbers, comparisons, or charts, also load [references/data-display.md](references/data-display.md).
- For pages that play a system step by step, also load `system-flow-page` if installed.

## Steps

1. **Name the reader, the decision, and the finding.** Write down who reads the page, whether a presenter is in the room, what decision is on the table, and the one sentence the reader should leave believing. Author reminders ("next for me", TODOs) stay off shared pages.
   Done when you can state each in one sentence.
2. **List the claims with their evidence.** Every claim points to a run, file, PR, or record. A claim with no source goes on the open-questions list, not in the body.
   If a number came from your own script, name the known case you checked the script against.
3. **Pick the form.** Prose for judgment and trade-offs; a worked example for mechanics; charts or tables only when the shape of the data *is* the finding (see `references/data-display.md`).
4. **Check the data may leave.** A hosted page is stored by a third party. Client data, and anything under an internal-hosting rule, stays off it—even for a proof of concept. Build locally instead.
5. **Build** the page in the target viewer or hosting flow.
6. **Cut.** Read every sentence aloud and strip Claudese (see below). A good cut takes a draft to about half its length.
7. **Cold read.** Have a zero-context reader posing as the real audience read the page file (use `cold-read` if installed). Fix what it confirms.

## Anti-Claudese

Write like Hemingway carving each word into his own back. Kill every AI-slop tell on sight:

- **No recap-of-recaps.** State the point once at the top; never close with a "Summary" or "Key Takeaways" that repeats what the reader just read.
- **No fake balance.** If the evidence leans one way, say so. Don't both-sides a settled question with "on one hand / on the other hand" just to sound neutral.
- **No hedging or throat-clearing.** Cut "it's worth noting", "importantly", "overall", "this highlights", and stacked qualifiers ("may potentially tend to").
- **No bullet soup.** A flat list of eight equal bullets forces the reader to do the sorting you skipped. Group by decision, rank by what matters, or cut to three.
- **No inflated labels.** Don't dress up ordinary engineering choices as "Strategic Pillars", "Key Considerations", or "Holistic Approach".
- **Plain words and exact dates.** Gloss every term of art at first use or swap it for a plain word. Write "added 2026-12-01", never "new since Friday".
- **Say what you did and why it works.** Drop options you considered and killed unless a reviewer is actively asking why you didn't pick one.
- **Say the title aloud once.** Make sure it can't be read as innuendo or internet slang.
- **Pass the coworker test.** If nobody would say a sentence out loud at a desk, rewrite it.

## Hierarchy & structure

- **The hierarchy shows on first load.** Before reading a word, a skimmer can tell what matters most, what supports it, and what is detail. Size, weight, and position carry that order. When everything has the same weight, nothing stands out.
- **Popovers hold detail, never the point.** Test: hide every popover, and the page still makes its case. Popovers hold what a skimmer can skip (inputs, outputs, sources, code)—never the finding or a caveat that changes it. One layer only.
- **One tab per section when sections are peers.** On a long scroll, readers treat later sections as less important and skip them.
- **Headings state the point** ("Two of six checks catch white text"), not a topic ("Results").
- **One worked example throughout.** Reuse the same sample record, PR, or incident in every section so the reader learns it once.
- **Open items are questions**, each naming who can answer it, under a plain heading such as "🔥 Stuff we need to figure out". Not "Questions for the room".
- **Caveats that don't change the finding** go in small muted footnotes under the section they qualify. A caveat that *does* change the finding stays in plain view beside it.

## Typography

Screen-adapted rules from Ellen Lupton, *Thinking with Type* (2nd rev. ed.):

- **Economy of signals.** Mark each hierarchy level consistently with spatial cues (indent, spacing, placement) or graphic cues (size, weight, style). Keep cues per level sparse (usually two, at most three). Inside body text, emphasize a word or phrase with **one** signal (italic is standard; bold or small caps work too)—never stack two or more, and avoid color alone unless it survives dark-mode inversion and contrast checks.
- **Match x-heights inline; pair for contrast across lines.** When mixing two faces on the same line or tier (e.g., inline code in prose), match x-heights optically (`font-size-adjust: ex-height` or a tuned `em` scale), not by point size. Across separate lines or tiers, pair faces or weights for clear contrast—never two that are "too close for comfort" (e.g., regular beside medium, or two look-alike serifs).
- **Tracking (`letter-spacing`).** Add a little space to all-caps and small-caps labels (`0.04em`–`0.08em`), and consider a slight bump (`0.01em`–`0.02em`) on light-on-dark reversed text. Never loosely track lowercase prose (especially italics), and avoid negative tracking at body sizes.
- **Line spacing.** Set body prose to `line-height: 1.4`–`1.6`; tighten headings to `1.1`–`1.25` as long as ascenders and descenders clear. (Print software's 120% auto default is too tight for long screen reading.) If mixed inline sizes stretch one line box, adjust inline `line-height` or `vertical-align`.
- **Alignment.**
  - **Flush left, ragged right** is the default: word spaces stay even. Set a readable measure (`max-width: 60–75ch`) and optionally `text-wrap: pretty` to avoid jagged edges.
  - **Justified** only in wide columns where word spacing won't leave gaps; avoid on narrow viewports. CSS `hyphens: auto` requires `lang="..."` on `<html>`.
  - **Centered** only for short titles or formal blocks. Use `text-wrap: balance` rather than hard `<br>` breaks that mangle narrow screens.
  - **Flush right, ragged left** only for short marginalia or captions tied to an adjacent column. Do not hack negative margins for hanging punctuation (browser support is uneven).
- **One paragraph signal.** Use **either** paragraph spacing (about half a line of space-after, usually best for skimmers on the web) **or** a first-line indent (`p + p { text-indent: 1em }`, never after a heading)—never both.
- **Use real quotes.** Curly quotes and apostrophes (`“ ” ‘ ’`) in prose; straight primes (`' "`) only for feet, inches, and code.
- **Keep essential captions adjacent.** If a caption is needed to understand a visual, put it right beside it in small muted type (a hairline rule or subtle tint at most; skip heavy boxes and overlays).

## Look & build notes

- **Not the default template look.** Pick one setting from the subject's own world (a light table, a QC hang tag, a vault door) and let it shape the palette and headline.
- **Don't imply blame.** When a page goes to the people whose work it describes, skip settings like manila dossiers, scales of justice, or a thumb on the scale.
- **Plain labels.** The theme sets the look and headline; statuses, column headers, legends, and sort names stay plain (Done, In progress, Blocked, Not started).
- **Body text uses a sturdy sans-serif.** A thin serif in light text on dark is hard to read. Serifs can stay in headings.
- **Refer to marks by meaning** ("the dashed line"), not color—dark mode flips color names.
- **Tabs that keep the intro in view:** give panels prefixed ids (`p-<key>`) that never equal the URL hash, and write the hash only when the user clicks a tab. A panel id matching `#hash` triggers a native anchor jump and scrolls the intro off-screen.
