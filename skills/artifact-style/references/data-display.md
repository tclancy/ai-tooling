# Data display (Tufte + Bertin)

Load this reference alongside `artifact-style/SKILL.md` only when a shared page shows numbers, comparisons, distributions, or tables. Skip it for pure decision memos or narrative walkthroughs.

The bar is Edward Tufte for clarity and density, and Jacques Bertin for matching visual channel to data type.

## Choose the visual channel (Bertin)

Readers compare **quantitative** values most accurately when encoded in this order:

1. **Position on a common scale** — dot plots, scatter plots, aligned bars. Default to this.
2. **Length** — bars on separate baselines, small segmented meters in table rows.
3. **Angle or area** — pie/donut slices, bubble sizes. Use sparingly; humans judge area poorly.
4. **Value (lightness), color hue, or shape** — great for **categories, grouping, or intensity**, poor for precise numbers.

If the exact difference between two values matters, use position or length—not color saturation or circle area.

## Forms that scan fast

- **Label data directly** at the line, bar, or dot. A separate legend forces the reader to look back and forth.
- **Sorted tables and small multiples** beat rows of stat tiles. Sort rows by the value that matters. A small segmented meter or dot matrix inside a table row scans faster than a wall of KPI boxes.
- **Show holes as rows.** A known gap gets its own row with empty cells—never hide it in a footnote.
- **One chart, one comparison.** If you have to explain how to read the chart in a paragraph, split it into small multiples sharing one axis.

## Tables & numerals (Lupton + Tufte)

- **No "cell prisons."** Skip heavy vertical and horizontal borders around every cell. Let aligned columns imply the grid, and keep rules to minimal horizontal hairlines.
- **Tabular lining numerals.** Set `font-variant-numeric: tabular-nums lining-nums` on tables, metrics, and aligned numeric columns so digits line up vertically.
- **Right-align numbers, left-align text.** Align column headers the same way as their cells.

## Evidence & caveats

- **Evidence weight beside each claim**, in small muted type: `"n = 20 filings"`, `"1 run, not repeated"`, `"design only"`.
- **Caveats go in small footnotes** under the section they qualify—unless the caveat changes the finding, in which case keep it right next to the number.
- **Check dark mode.** Refer to marks by meaning ("the dashed line", "the open circle"), not by color name.
