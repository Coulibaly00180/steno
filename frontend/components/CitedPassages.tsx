import Link from "next/link";
import { formatDuration } from "../lib/api";
import { citedMoments, citedPassages, type Source } from "../lib/citations";
import { sourceHref } from "./SourceText";

/** Under an answer on one video (feuille de route n° 4, phase 5, lot C): the moments it cites, once each,
 * with what is said there. */
export function CitedMoments({ text, duration, onSeek, excerptAt }: {
  text: string; duration: number; onSeek?: (seconds: number) => void; excerptAt?: (seconds: number) => string;
}) {
  const moments = citedMoments(text, duration);
  if (!moments.length) return null;
  return <div className="ask-sources cited-passages">
    <p className="cited-title">{moments.length} passage{moments.length > 1 ? "s" : ""} cité{moments.length > 1 ? "s" : ""}</p>
    <ol>{moments.map(seconds => {
      const excerpt = excerptAt?.(seconds);
      return <li key={seconds}>
        {onSeek
          ? <button type="button" className="timestamp-link mono" onClick={() => onSeek(seconds)} title="Aller à ce moment de la vidéo">{formatDuration(seconds)}</button>
          : <span className="mono muted">{formatDuration(seconds)}</span>}
        {excerpt && <span className="cited-excerpt">« {excerpt} »</span>}
      </li>;
    })}</ol>
  </div>;
}

/** Under a library answer: the passages it cites, each once, neighbouring ones of a video joined. */
export function CitedLibraryPassages({ text, sources }: { text: string; sources: Source[] }) {
  const passages = citedPassages(text, sources);
  if (!passages.length) return null;
  return <div className="ask-sources cited-passages">
    <p className="cited-title">{passages.length} passage{passages.length > 1 ? "s" : ""} cité{passages.length > 1 ? "s" : ""}</p>
    <ol>{passages.map(passage => <li key={passage.numbers[0]}>
      <Link href={sourceHref({ n: passage.numbers[0], ...passage })}>
        {passage.numbers.map(number => <span key={number} className="citation">{number}</span>)} {passage.title} <span className="mono muted">{formatDuration(passage.start_seconds)}</span>
      </Link>
    </li>)}</ol>
  </div>;
}
