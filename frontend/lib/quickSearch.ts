// Quick search (feuille de route n° 4, phase 5, lot E): Ctrl+K from any page finds videos, people and passages.
// Tested by frontend-tests: node --experimental-strip-types --test tests/quickSearch.test.mjs

/** Lower case, accents dropped (as `fold` in mentions.ts: the files tested by node import nothing). */
function fold(value: string): string {
  return value.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();
}

/** Below this many characters nothing is searched: one letter matches half the library. */
export const MIN_QUERY_CHARS = 2;
/** Results asked of the library search; videos and passages are both drawn from them. */
export const SEARCH_LIMIT = 8;
export const PEOPLE_LIMIT = 4;
/** Typing pauses this long before a search starts (each keystroke cancels the one before). */
export const SEARCH_DELAY_MS = 180;

export type FoundVideo = {
  id: string; original_filename: string;
  snippet?: { text: string; ranges: [number, number][]; source: string; start_seconds: number | null } | null;
};
export type FoundPerson = { id: number; name: string; videos: number };

export type QuickResult =
  | { kind: "video"; key: string; href: string; label: string }
  | { kind: "person"; key: string; href: string; label: string; videos: number }
  | { kind: "passage"; key: string; href: string; label: string; seconds: number; text: string; ranges: [number, number][]; source: string };

export const GROUP_LABELS: Record<QuickResult["kind"], string> = { video: "Vidéos", person: "Personnes", passage: "Passages" };

/** Ctrl+K, or Cmd+K on a Mac. */
export function isShortcut(event: { key: string; ctrlKey: boolean; metaKey: boolean; altKey: boolean; shiftKey: boolean }): boolean {
  return event.key.toLowerCase() === "k" && (event.ctrlKey || event.metaKey) && !event.altKey && !event.shiftKey;
}

/** The results in the order they are shown and walked with the arrows: videos whose title holds the query,
 * people, then the passages found in the transcripts (a video may be in both lists, opened at different places). */
export function quickResults(query: string, videos: FoundVideo[], people: FoundPerson[]): QuickResult[] {
  const wanted = fold(query.trim());
  if (wanted.length < MIN_QUERY_CHARS) return [];
  const titled: QuickResult[] = videos
    .filter(video => fold(video.original_filename).includes(wanted))
    .map(video => ({ kind: "video", key: video.id, href: `/videos/${video.id}`, label: video.original_filename }));
  const persons: QuickResult[] = people.slice(0, PEOPLE_LIMIT)
    .map(person => ({ kind: "person", key: String(person.id), href: `/entities/${person.id}`, label: person.name, videos: person.videos }));
  const passages: QuickResult[] = videos
    .filter(video => video.snippet && video.snippet.start_seconds != null)
    .map(video => {
      const seconds = Math.floor(video.snippet!.start_seconds!);
      return { kind: "passage", key: `${video.id}@${seconds}`, href: `/videos/${video.id}?t=${seconds}`, label: video.original_filename,
        seconds, text: video.snippet!.text, ranges: video.snippet!.ranges, source: video.snippet!.source };
    });
  return [...titled, ...persons, ...passages];
}
