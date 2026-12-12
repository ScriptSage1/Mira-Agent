The first image is page $page_number of an anonymous answer sheet. The second image is the same page with $region_count numbered boxes drawn on it; each box was found automatically around a line or block of ink.

For every numbered box, return:
- `region_number`: the number drawn next to the box,
- `kind`: text, equation, figure (diagram or drawing), table, crossed_out (content the student struck out) or blank (no meaningful content),
- `transcription`: exactly what is written inside that box only (for figures, a short bracketed description),
- `legible`: yes, partly or no.

Also report the page `orientation` as the reader would need to rotate it to read normally (upright if text already reads left-to-right, top-to-bottom).

Return exactly one entry for each of the region numbers 1 to $region_count.
