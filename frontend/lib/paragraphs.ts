// Reading view of a transcript (feuille de route n° 4, phase 5, lot A): its lines grouped into paragraphs.
// Tested by frontend-tests: node --experimental-strip-types --test tests/paragraphs.test.mjs

export type TimedLine = { start?: number; end?: number; text: string; speaker?: string };
export type Paragraph = { first: number; last: number };

// A silence this long between two lines starts a new paragraph.
export const PAUSE_SECONDS = 2;
// Past this length, a paragraph ends at the next sentence end; past the second one, at the next line.
export const SOFT_CHARS = 600;
export const HARD_CHARS = 1200;
// Words read per minute, for the reading time.
export const WORDS_PER_MINUTE = 230;

const SENTENCE_END = /[.!?…»"]\s*$/;

/** Consecutive lines, as [first, last] indexes: a new paragraph at each change of speaker, at each pause,
 * and when a paragraph grows too long. Linear, for the 6 h transcripts. */
export function paragraphs(lines: TimedLine[]): Paragraph[] {
  const result: Paragraph[] = [];
  let first = 0;
  let length = 0;
  for (let index = 0; index < lines.length; index++) {
    const line = lines[index];
    if (index > first) {
      const previous = lines[index - 1];
      const pause = line.start !== undefined && previous.end !== undefined && line.start - previous.end >= PAUSE_SECONDS;
      const long = length >= HARD_CHARS || (length >= SOFT_CHARS && SENTENCE_END.test(previous.text));
      if (line.speaker !== previous.speaker || pause || long) {
        result.push({ first, last: index - 1 });
        first = index;
        length = 0;
      }
    }
    length += line.text.length + 1;
  }
  if (lines.length) result.push({ first, last: lines.length - 1 });
  return result;
}

/** Minutes to read the text, at least 1 when there is any. */
export function readingMinutes(lines: TimedLine[]): number {
  let words = 0;
  for (const line of lines) words += line.text.split(/\s+/).filter(Boolean).length;
  return words ? Math.max(1, Math.round(words / WORDS_PER_MINUTE)) : 0;
}

/** « 42 min », « 1 h 05 ». */
export function formatReading(minutes: number): string {
  if (minutes < 60) return `${minutes} min`;
  return `${Math.floor(minutes / 60)} h ${String(minutes % 60).padStart(2, "0")}`;
}
