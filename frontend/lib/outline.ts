// Table of contents of a summary (feuille de route n° 4, phase 5, lot B): its Markdown headings.
// Tested by frontend-tests: node --experimental-strip-types --test tests/outline.test.mjs

export type OutlineEntry = { line: number; title: string };

// Below this many sections, a table of contents adds nothing.
export const MIN_ENTRIES = 3;

const HEADING = /^(#{1,6})\s+(.+?)\s*#*\s*$/;

/** Plain title: no Markdown bold or italics, no trailing colon. */
function plain(title: string): string {
  return title.replace(/\*\*|__|(?<!\w)[*_](?!\s)|(?<!\s)[*_](?!\w)/g, "").replace(/\s*:\s*$/, "").trim();
}

/** The sections of a summary, as line indexes in `markdown.split("\n")`. Only one level is kept: the
 * highest one that has at least two headings (a lone « # Compte rendu » title above « ## » sections is
 * skipped). Empty when there are fewer than MIN_ENTRIES sections. */
export function summaryOutline(markdown: string): OutlineEntry[] {
  const headings: { line: number; level: number; title: string }[] = [];
  let fenced = false;
  markdown.split("\n").forEach((text, line) => {
    if (/^\s*```/.test(text)) fenced = !fenced;
    const match = fenced ? null : HEADING.exec(text);
    const title = match ? plain(match[2]) : "";
    if (match && title) headings.push({ line, level: match[1].length, title });
  });
  const counts = new Map<number, number>();
  for (const heading of headings) counts.set(heading.level, (counts.get(heading.level) ?? 0) + 1);
  const level = [...counts.keys()].sort((a, b) => a - b).find(candidate => (counts.get(candidate) ?? 0) >= 2);
  const entries = headings.filter(heading => heading.level === level).map(({ line, title }) => ({ line, title }));
  return entries.length >= MIN_ENTRIES ? entries : [];
}
