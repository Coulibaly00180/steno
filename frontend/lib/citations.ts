// What an answer cites (feuille de route n° 4, phase 5, lot C): the moments of a video, or the numbered
// passages of the library, each once. Shared with the components that turn them into links.
// Tested by frontend-tests: node --experimental-strip-types --test tests/citations.test.mjs

// "[01:02:03]", "[02:03]" or a bare "01:02:03". A bare "14:30" is left alone:
// in a meeting summary it is usually a time of day, not a position in the video.
export const TIMESTAMP = /\[(\d{1,2}(?::\d{2}){1,2})\]|(?<![\d:])(\d{1,2}:\d{2}:\d{2})(?![\d:])/g;
// "[2]" or "[1, 3]": numbered passages of a library answer (n°19).
export const CITATION = /\[(\d{1,2}(?:\s*,\s*\d{1,2})*)\]/g;
// Two cited places this close in the same video are one passage.
export const MERGE_GAP_SECONDS = 30;

export type Source = { n: number; video_id: string; title: string; start_seconds: number; end_seconds: number };
export type CitedPassage = { numbers: number[]; video_id: string; title: string; start_seconds: number; end_seconds: number };

export function clockToSeconds(clock: string): number | null {
  const parts = clock.split(":").map(Number);
  if (parts.some(part => !Number.isInteger(part)) || parts.slice(1).some(part => part >= 60)) return null;
  return parts.reduce((total, part) => total * 60 + part, 0);
}

/** The moments an answer on one video cites, in the order it cites them, each once: a moment within
 * MERGE_GAP_SECONDS of one already listed is the same passage. Moments past the end are dropped
 * (the model may have made them up). */
export function citedMoments(text: string, duration: number): number[] {
  const moments: number[] = [];
  for (const match of text.matchAll(TIMESTAMP)) {
    const seconds = clockToSeconds(match[1] ?? match[2]);
    if (seconds === null || seconds > duration + 1) continue;
    if (!moments.some(moment => Math.abs(moment - seconds) <= MERGE_GAP_SECONDS)) moments.push(seconds);
  }
  return moments;
}

/** The passages a library answer cites, in the order it cites them. A number cited twice counts once,
 * and passages of the same video that overlap or nearly touch are joined. Unknown numbers are ignored,
 * as in the answer itself. */
export function citedPassages(text: string, sources: Source[]): CitedPassage[] {
  const byNumber = new Map(sources.map(source => [source.n, source]));
  const passages: CitedPassage[] = [];
  const seen = new Set<number>();
  for (const match of text.matchAll(CITATION)) {
    const numbers = match[1].split(",").map(value => Number(value.trim()));
    if (!numbers.every(number => byNumber.has(number))) continue;
    for (const number of numbers) {
      if (seen.has(number)) continue;
      seen.add(number);
      const source = byNumber.get(number)!;
      const near = passages.find(passage => passage.video_id === source.video_id
        && source.start_seconds <= passage.end_seconds + MERGE_GAP_SECONDS
        && passage.start_seconds <= source.end_seconds + MERGE_GAP_SECONDS);
      if (near) {
        near.numbers.push(number);
        near.start_seconds = Math.min(near.start_seconds, source.start_seconds);
        near.end_seconds = Math.max(near.end_seconds, source.end_seconds);
      } else {
        passages.push({ numbers: [number], video_id: source.video_id, title: source.title, start_seconds: source.start_seconds, end_seconds: source.end_seconds });
      }
    }
  }
  return passages;
}

// An excerpt under a cited moment stops after this many characters.
export const EXCERPT_CHARS = 160;

/** The transcript at a moment: the line being said then (segments in time order), cut to EXCERPT_CHARS. */
export function textAt(segments: { start_seconds: number; text: string }[], seconds: number): string {
  let low = 0, high = segments.length - 1, found = -1;
  while (low <= high) {
    const middle = (low + high) >> 1;
    if (segments[middle].start_seconds <= seconds + 0.5) { found = middle; low = middle + 1; } else high = middle - 1;
  }
  const text = (segments[Math.max(found, 0)]?.text ?? "").trim();
  return text.length > EXCERPT_CHARS ? `${text.slice(0, EXCERPT_CHARS - 1).trimEnd()}…` : text;
}
