"""Quiz measure (feuille de route n° 4, phase 3, lot A): questions on two recordings of the reference corpus.

Reads the transcripts the quality runs cached (data/corpus/.cache, rows of the current transcription
version), generates questions as the application does, and writes every question, kept or discarded
with its reason, for a judgement by hand.

    python -m bench.quiz [--count 40] [--out /cache/bench/quiz.json] [cours-fr conference-en]
"""
import argparse
import json
import time
from dataclasses import asdict
from pathlib import Path

from app import quiz
from app.analysis_options import language_name
from app.config import settings
from app.transcription import TRANSCRIPTION_VERSION


def cached_rows(key: str) -> tuple[list, str]:
    found = sorted((settings.data_dir / "corpus" / ".cache").glob(f"{key}--*--v{TRANSCRIPTION_VERSION}.json"))
    if not found:
        raise SystemExit(f"{key} : pas de transcription en cache (lancer un suivi de qualité d'abord)")
    data = json.loads(found[-1].read_text(encoding="utf-8"))
    return data["rows"], data["language"]


def clock(seconds: float) -> str:
    seconds = int(seconds)
    return f"{seconds // 3600}:{seconds // 60 % 60:02d}:{seconds % 60:02d}"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("keys", nargs="*", default=["cours-fr", "conference-en"])
    parser.add_argument("--count", type=int, default=40)
    parser.add_argument("--out", default="/cache/bench/quiz.json")
    args = parser.parse_args()
    result = {}
    for key in args.keys:
        rows, language = cached_rows(key)
        rejected: list[quiz.Rejected] = []
        begin = time.perf_counter()
        kept = quiz.generate(rows, language_name(language) or "français", args.count, rejected=rejected,
                             on_progress=lambda done, total: print(f"{key} : section {done}/{total}", flush=True))
        seconds = time.perf_counter() - begin
        reasons: dict[str, int] = {}
        for item in rejected:
            reasons[item.reason] = reasons.get(item.reason, 0) + 1
        result[key] = {
            "kept": [asdict(item) for item in kept], "rejected": [asdict(item) for item in rejected],
            "reasons": reasons, "seconds": round(seconds, 1),
        }
        print(f"\n{key} : {len(kept)} gardées, {len(rejected)} écartées {reasons}, {seconds:.0f} s\n", flush=True)
        for number, item in enumerate(kept, 1):
            choices = f" [{' | '.join(item.choices)}]" if item.kind == "qcm" else ""
            print(f"{number}. ({item.kind}) {item.question}{choices}\n   → {item.answer}\n"
                  f"   ▶ {clock(item.start_seconds)} « {item.excerpt} »\n", flush=True)
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
