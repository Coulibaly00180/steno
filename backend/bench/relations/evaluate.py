"""Evaluation of the related videos (feuille de route n° 4, phase 2): precision of the top 5 on a library of 30.

The library (`briefs.json`) is 5 clusters of 6 recordings; a related video is relevant when it is in
the same cluster. The transcripts are written once by the local LLM (`generate`, kept in
`corpus.json` so that every run scores the same texts), then go through the application's own
entity extraction and passage embeddings (`features`, cached), then through `app.relations`
(`score`, `grid`). Nothing is written to the application's database.

    python -m bench.relations.evaluate generate   # missing transcripts only
    python -m bench.relations.evaluate features   # entities (qwen3) and centroids (bge-m3), cached
    python -m bench.relations.evaluate score      # the current weights, video by video
    python -m bench.relations.evaluate grid       # weights and threshold, best first
"""
import argparse
import hashlib
import itertools
import json
import os
import re
import sys
from pathlib import Path

import numpy as np

from app import ai_models, entities, relations
from app.config import settings
from app.llm import chat_completion
from app.retrieval import build_passages, centroid, embed_texts
from app.utils import timestamp

HERE = Path(__file__).resolve().parent
BRIEFS = HERE / "briefs.json"
CORPUS = HERE / "corpus.json"
CACHE = Path(os.environ.get("BENCH_CACHE", "/cache/bench")) / "relations-features.json"
TOP = 5
# The roadmap's exit criterion: at least 4 of the first 5 judged relevant.
GOOD = 4
WORDS_PER_SECOND = 2.5


def load(path: Path, default):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def save(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def briefs() -> list[dict]:
    return load(BRIEFS, {})["videos"]


# --- transcripts ---------------------------------------------------------------------------------------


def prompt_for(brief: dict) -> str:
    return (
        f"Écris la transcription brute d'un enregistrement en français : {brief['kind']}.\n"
        f"Contenu : {brief['brief']}\n\n"
        "Consignes :\n"
        "- environ 500 mots, à l'oral : phrases parlées, quelques hésitations, une ou plusieurs voix, sans indiquer qui parle ;\n"
        "- cite naturellement les noms donnés dans le contenu, sans en inventer d'autres célèbres ;\n"
        "- une phrase par ligne, sans titre, sans puces, sans horodatage, sans mise en forme."
    )


def clean_lines(text: str) -> list[str]:
    lines = []
    for raw in text.splitlines():
        line = re.sub(r"^[\s\-*•\d.)]+", "", raw).strip().strip('"')
        if len(line) >= 3 and not line.startswith("#"):
            lines.append(line)
    return lines


def generate() -> None:
    corpus = load(CORPUS, {"model": None, "videos": {}})
    model = ai_models.llm_model()
    for brief in briefs():
        if brief["id"] in corpus["videos"]:
            continue
        answer, reason = chat_completion(prompt_for(brief), temperature=0.7, max_output_tokens=1600)
        lines = clean_lines(answer)
        corpus["videos"][brief["id"]] = {"lines": lines}
        corpus["model"] = model
        save(CORPUS, corpus)
        print(f"{brief['id']}: {len(lines)} lignes, {sum(len(line.split()) for line in lines)} mots ({reason})", flush=True)


SPEAKER_PREFIX = re.compile(r"^[A-ZÀ-Ý][\w'’.\- ]{1,40}\s?:\s+")
SENTENCE_END = re.compile(r"(?<=[.!?…])\s+(?=[A-ZÀ-Ý«])")


def spoken(lines: list[str]) -> list[str]:
    """As Whisper gives them: one sentence a segment, no speaker names (diarization labels them « Intervenant 1 »)."""
    sentences = []
    for line in lines:
        line = SPEAKER_PREFIX.sub("", line)
        sentences.extend(part.strip() for part in SENTENCE_END.split(line) if part.strip())
    return sentences


def segments(lines: list[str]) -> list[tuple[float, float, str]]:
    """Timed like speech: about 2.5 words a second."""
    rows, start = [], 0.0
    for line in spoken(lines):
        end = start + max(2.0, len(line.split()) / WORDS_PER_SECOND)
        rows.append((start, end, line))
        start = end
    return rows


def transcript(lines: list[str]) -> str:
    return "\n".join(f"[{timestamp(start)}] {text}" for start, _, text in segments(lines))


# --- features ------------------------------------------------------------------------------------------


def features() -> dict:
    corpus = load(CORPUS, {"videos": {}})["videos"]
    cache = load(CACHE, {})
    llm, embedder = ai_models.llm_model(), settings.embedding_model
    for brief in briefs():
        video_id = brief["id"]
        if video_id not in corpus:
            sys.exit(f"{video_id} : transcription absente, lancer « generate » d'abord")
        text = transcript(corpus[video_id]["lines"])
        key = hashlib.sha256(f"{llm}|{embedder}|{text}".encode()).hexdigest()
        if cache.get(video_id, {}).get("key") == key:
            continue
        found = entities.extract(text, vocabulary=[])
        drafts = build_passages(segments(corpus[video_id]["lines"]))
        vectors = embed_texts([draft.plain for draft in drafts])
        cache[video_id] = {
            "key": key, "llm": llm, "embedding_model": embedder,
            "entities": sorted({(item.kind, item.key, item.name) for item in found}),
            "centroid": centroid(vectors),
        }
        save(CACHE, cache)
        names = ", ".join(name for kind, _, name in cache[video_id]["entities"] if kind in relations.LINKED_KINDS)
        print(f"{video_id}: {len(drafts)} passages ; {names}", flush=True)
    return cache


# --- deep extraction (« Chercher plus de connexions ») ------------------------------------------------


DEEP_SIZES = (12000, 6000, 4000, 3000)
NORMAL_SIZE = 12000


def deep(cache: dict) -> dict:
    """Smaller blocks on long recordings: the six transcripts of a cluster read as one (about 15 000 characters).

    The reference is what the extraction finds in each short transcript read alone (the features cache):
    the share of it found again, by block size, with the time taken. « Chercher plus de connexions » adds
    to what the normal reading found: `union` is the share found by the two readings together.
    """
    import time

    corpus = load(CORPUS, {"videos": {}})["videos"]
    clusters: dict[str, list[dict]] = {}
    for brief in briefs():
        clusters.setdefault(brief["cluster"], []).append(brief)
    results = {}
    for cluster, members in clusters.items():
        lines = [line for brief in members for line in corpus[brief["id"]]["lines"]]
        text = transcript(lines)
        reference = {(kind, key) for brief in members for kind, key, _ in cache[brief["id"]]["entities"]}
        row = {"characters": len(text), "reference": len(reference), "sizes": {}}
        normal: set = set()
        for size in DEEP_SIZES:
            begin = time.perf_counter()
            calls = []
            found = entities.extract(text, vocabulary=[], chunk_chars=size, on_block=lambda _, total: calls.append(total))
            seconds = time.perf_counter() - begin
            keys = {(item.kind, item.key) for item in found}
            names = {(item.kind, item.key): item.name for item in found}
            if size == NORMAL_SIZE:
                normal = keys
            union = keys | normal
            row["sizes"][str(size)] = {
                "blocks": calls[-1] if calls else 0, "seconds": round(seconds, 1), "found": len(keys),
                "recall": round(len(keys & reference) / len(reference), 3) if reference else 0.0,
                "union_found": len(union),
                "union_recall": round(len(union & reference) / len(reference), 3) if reference else 0.0,
                "outside_reference": sorted(f"{kind}:{names[(kind, key)]}" for kind, key in keys - reference),
            }
            stats = row["sizes"][str(size)]
            print(f"{cluster} ({len(text)} car.) blocs de {size} : {stats['blocks']} appels, {stats['seconds']} s, "
                  f"{stats['found']} entités, rappel {stats['recall']:.0%} de {len(reference)}, avec la lecture normale "
                  f"{stats['union_recall']:.0%} ({stats['union_found']} entités) ; hors référence : "
                  f"{', '.join(stats['outside_reference']) or 'aucune'}", flush=True)
        results[cluster] = row
    print()
    for size in DEEP_SIZES:
        rows = [row["sizes"][str(size)] for row in results.values()]
        recall = sum(row["recall"] for row in rows) / len(rows)
        union = sum(row["union_recall"] for row in rows) / len(rows)
        print(f"Blocs de {size} : rappel moyen {recall:.0%}, avec la lecture normale {union:.0%} ; "
              f"{sum(row['found'] for row in rows)} entités, {sum(row['union_found'] for row in rows)} avec la lecture normale ; "
              f"{sum(row['blocks'] for row in rows)} appels, {sum(row['seconds'] for row in rows):.0f} s")
    return results


# --- suggested tags (feuille de route n° 4, phase 2, lot E) --------------------------------------------


def suggested_tags() -> dict:
    """The 30 recordings in the order of a real library (topics interleaved), every suggestion accepted.

    « cold »: each recording alone, no library tags shown. « warm »: the tags accepted so far are shown,
    as in the application. A good tag is shared within a topic and not across topics.
    """
    import time
    from app import tag_suggestions

    corpus = load(CORPUS, {"videos": {}})["videos"]
    by_cluster: dict[str, list[dict]] = {}
    for brief in briefs():
        by_cluster.setdefault(brief["cluster"], []).append(brief)
    order = [brief for group in itertools.zip_longest(*by_cluster.values()) for brief in group if brief]
    results = {}
    for mode in ("cold", "warm"):
        known: list[str] = []
        tags: dict[str, list[str]] = {}
        seconds = []
        for brief in order:
            begin = time.perf_counter()
            raw = tag_suggestions.ask(transcript(corpus[brief["id"]]["lines"]), known if mode == "warm" else [])
            seconds.append(time.perf_counter() - begin)
            names = tag_suggestions.clean(raw, known)
            tags[brief["id"]] = names
            known += [name for name in names if name not in known]
            print(f"{mode} {brief['cluster']:8} {brief['id']}: {', '.join(names) or '(aucune)'}  [{', '.join(raw)}]", flush=True)
        cluster = {brief["id"]: brief["cluster"] for brief in order}
        folded = {vid: {tag_suggestions._fold(name) for name in names} for vid, names in tags.items()}
        within = sum(any(folded[vid] & folded[other] for other in folded if other != vid and cluster[other] == cluster[vid]) for vid in folded)
        across = sum(any(folded[vid] & folded[other] for other in folded if cluster[other] != cluster[vid]) for vid in folded)
        distinct = len({name for names in folded.values() for name in names})
        row = {
            "videos": len(folded), "shares_within_topic": within, "shares_across_topics": across,
            "distinct_tags": distinct, "tags_per_video": round(sum(map(len, folded.values())) / len(folded), 2),
            "seconds_median": round(sorted(seconds)[len(seconds) // 2], 2), "seconds_max": round(max(seconds), 2), "tags": tags,
        }
        results[mode] = row
        print(f"\n{mode} : {within}/{len(folded)} partagent une étiquette avec leur sujet, {across}/{len(folded)} avec un autre sujet ; "
              f"{distinct} étiquettes différentes, {row['tags_per_video']} par vidéo ; {row['seconds_median']} s par appel "
              f"(max {row['seconds_max']} s)\n", flush=True)
    return results


# --- scoring -------------------------------------------------------------------------------------------


def library(cache: dict):
    """The inputs of relations.compute_links, as the database would give them."""
    ids: dict[str, int] = {}
    names: dict[int, str] = {}
    entity_sets, centroids, series = {}, {}, {}
    for brief in briefs():
        video_id = brief["id"]
        row = cache[video_id]
        found = set()
        for kind, key, name in row["entities"]:
            if kind in relations.LINKED_KINDS:
                found.add(ids.setdefault(key, len(ids) + 1))
                names.setdefault(ids[key], name)
        entity_sets[video_id] = found
        vector = np.asarray(row["centroid"], dtype=np.float32)
        centroids[video_id] = vector / np.linalg.norm(vector)
        series[video_id] = brief.get("series")
    return entity_sets, centroids, series, names


def evaluate(cache: dict, *, entity: float, topic: float, same_series: float, min_score: float, detail: bool = False) -> dict:
    relations.ENTITY_WEIGHT, relations.TOPIC_WEIGHT, relations.SERIES_WEIGHT = entity, topic, same_series
    relations.MIN_SCORE = min_score
    cluster = {brief["id"]: brief["cluster"] for brief in briefs()}
    entity_sets, centroids, series, names = library(cache)
    weights = relations.weights_for(entity_sets)
    per_video, shown = {}, 0
    for video_id in cluster:
        links = relations.compute_links(video_id, entity_sets, centroids, series, weights)[:TOP]
        relevant = sum(1 for link in links if cluster[link.other_id] == cluster[video_id])
        per_video[video_id] = relevant
        shown += len(links)
        if detail:
            print(f"\n{video_id} ({cluster[video_id]}) : {relevant}/{TOP}")
            for link in links:
                mark = "✓" if cluster[link.other_id] == cluster[video_id] else "✗"
                shared = ", ".join(names[entity_id] for entity_id in link.shared[:4])
                print(f"  {mark} {link.other_id:9} {link.score:.3f}  entités {link.entity_score:.2f}  sujet {link.topic_score:.2f}"
                      f"{'  série' if link.same_series else ''}{'  [' + shared + ']' if shared else ''}")
    clusters = sorted(set(cluster.values()))
    return {
        # An empty slot counts as a miss: the criterion asks for 4 relevant videos among the first 5.
        "precision": sum(per_video.values()) / (TOP * len(per_video)),
        # Among the videos actually shown: how often a shown video is a wrong one.
        "shown_precision": sum(per_video.values()) / shown if shown else 0.0,
        "shown": shown,
        "good": sum(1 for value in per_video.values() if value >= GOOD),
        "videos": len(per_video),
        "by_cluster": {name: sum(per_video[v] for v in per_video if cluster[v] == name) / (TOP * sum(1 for v in cluster if cluster[v] == name))
                       for name in clusters},
        "per_video": per_video,
    }


def current() -> dict:
    return {"entity": relations.ENTITY_WEIGHT, "topic": relations.TOPIC_WEIGHT,
            "same_series": relations.SERIES_WEIGHT, "min_score": relations.MIN_SCORE}


def report(label: str, result: dict) -> None:
    clusters = "  ".join(f"{name} {value:.0%}" for name, value in result["by_cluster"].items())
    print(f"{label} : précision {result['precision']:.1%}, {result['good']}/{result['videos']} vidéos à 4/5 ou mieux, "
          f"{result['shown']} affichées dont {result['shown_precision']:.0%} justes ; {clusters}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["generate", "features", "score", "grid", "deep", "tags"])
    parser.add_argument("--json", help="write the results there")
    args = parser.parse_args()
    if args.command == "generate":
        generate()
        return
    if args.command == "tags":
        result = suggested_tags()
        if args.json:
            save(Path(args.json), result)
        return
    cache = features()
    if args.command == "deep":
        result = deep(cache)
        if args.json:
            save(Path(args.json), result)
        return
    if args.command == "score":
        params = current()
        result = evaluate(cache, **params, detail=True)
        print()
        report(f"Poids actuels {params}", result)
        if args.json:
            save(Path(args.json), {"params": params, **result})
        return
    rows = []
    steps = [round(value * 0.1, 1) for value in range(11)]
    for entity_weight, series_weight, min_score in itertools.product(steps, (0.0, 0.1, 0.2), (0.05, 0.08, 0.12, 0.16, 0.2)):
        topic_weight = round(1 - entity_weight - series_weight, 2)
        if topic_weight < 0:
            continue
        params = {"entity": entity_weight, "topic": topic_weight, "same_series": series_weight, "min_score": min_score}
        rows.append((params, evaluate(cache, **params)))
    rows.sort(key=lambda row: (-row[1]["precision"], -row[1]["good"]))
    for params, result in rows[:15]:
        report(str(params), result)
    if args.json:
        save(Path(args.json), [{"params": params, **result} for params, result in rows])


if __name__ == "__main__":
    main()
