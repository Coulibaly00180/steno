"""« Réfléchir » measure (feuille de route n° 4, phase 5): does qwen3's reasoning make chat answers more accurate,
and at what delay? Exit criterion of the roadmap: delivered only if it improves accuracy without doubling the delay.

Each question is asked as the video chat asks it (llm.video_answer_prompt, transcript in full), with the reasoning
off (the application today) and on. Answers are scored against expected facts (accents and case ignored) and kept
for a reading by hand.

Material:
- `reunion-fr` and `clip-fr` from the reference corpus: their real transcripts, as the quality runs cached them
  (data/corpus/.cache, current transcription version);
- `comite`: a short fictional meeting written for this measure. It holds what reasoning should help with: a decision
  changed later in the meeting, sums, dates to compute, something never said.

    docker compose exec -T api python -m bench.think [--runs 2] [--out /data/corpus/.cache/think.json]
"""
import argparse
import json
import re
import statistics
import time
import unicodedata

import httpx

from app import ai_models
from app.config import settings
from app.llm import CHAT_MAX_OUTPUT_TOKENS, CHAT_TEMPERATURE, SYSTEM_PROMPT, video_answer_prompt
from app.transcription import TRANSCRIPTION_VERSION

# Ollama counts the reasoning in num_predict: with the answer's own budget alone, it would be cut before answering.
THINK_MAX_OUTPUT_TOKENS = 4096

COMITE = """[00:00:05] Nadia Benali : Bonjour à tous, c'est le comité du mardi 4 mars. Ordre du jour : le salon de Nantes, le budget communication et le recrutement.
[00:00:20] Nadia Benali : Le salon de Nantes aura lieu trois semaines, jour pour jour, après ce comité.
[00:00:31] Paul Girard : Le stand coûte 4 800 euros, et il faut ajouter 1 200 euros de transport.
[00:00:44] Paul Girard : On avait prévu d'y envoyer quatre personnes.
[00:00:58] Léa Morel : Moi je ne pourrai pas venir, j'ai une formation cette semaine-là.
[00:01:10] Nadia Benali : Donc on envoie trois personnes : Paul, Karim et moi.
[00:01:25] Paul Girard : Chaque personne coûte environ 350 euros d'hôtel pour le salon.
[00:01:40] Nadia Benali : Passons au budget communication. L'année dernière, il était de 20 000 euros.
[00:01:55] Léa Morel : Je propose de l'augmenter de 15 %.
[00:02:10] Paul Girard : C'est trop, je propose plutôt 10 %.
[00:02:25] Nadia Benali : On tranche : on retient l'augmentation de 10 %.
[00:02:40] Léa Morel : D'accord, mais alors on supprime la campagne radio.
[00:02:55] Nadia Benali : Pour le recrutement, on cherche un développeur et un commercial.
[00:03:10] Karim Haddad : J'ai reçu douze candidatures pour le poste de développeur, et cinq pour le commercial.
[00:03:25] Karim Haddad : J'ai déjà écarté la moitié des candidatures de développeur.
[00:03:40] Nadia Benali : Les entretiens commenceront le lundi qui suit le salon.
[00:03:55] Karim Haddad : Je m'occupe des entretiens développeur, Léa des entretiens commercial.
[00:04:10] Léa Morel : Finalement, je reviens sur le salon : ma formation est annulée, je peux venir.
[00:04:22] Nadia Benali : Très bien, alors Léa remplace Karim au salon ; Karim reste ici pour préparer les entretiens.
[00:04:40] Paul Girard : Dernier point : l'imprimeur Imprimo nous facture les brochures 0,80 euro pièce.
[00:04:52] Paul Girard : On en commande 2 500.
[00:05:05] Nadia Benali : Prochain comité dans deux semaines, même jour. Merci à tous."""

ABSENT = ["pas (ete )?(mentionn|indiqu|precis|donn|evoqu|abord|dit|cite)", "n'(est|a) pas (ete )?(mentionn|indiqu|precis|donn|evoqu|dit)",
          "aucun", "ne (mentionne|precise|donne|dit|cite|parle)", "ne figure pas", "pas d'information"]

# Each expected group is a list of alternatives (regular expressions on the folded answer); all groups must match.
QUESTIONS = [
    ("comite", "Qui va au salon de Nantes ?", [["paul"], ["nadia"], ["lea"]], "update"),
    ("comite", "Combien de personnes iront au salon de Nantes ?", [[r"\btrois\b", r"\b3\b"]], "update"),
    ("comite", "Combien coûtera le salon au total, stand, transport et hôtels compris ?", [[r"7[\s .]?050"]], "calcul"),
    ("comite", "Quel sera le budget communication cette année ?", [[r"22[\s .]?000"]], "calcul"),
    ("comite", "Quelle est la date du salon ?", [[r"25 mars"]], "date"),
    ("comite", "Quand commencent les entretiens ?", [[r"31 mars"]], "date"),
    ("comite", "Quand aura lieu le prochain comité ?", [[r"18 mars"]], "date"),
    ("comite", "Combien de candidatures de développeur restent après le premier tri ?", [[r"\bsix\b", r"\b6\b"]], "calcul"),
    ("comite", "Combien coûtera la commande de brochures ?", [[r"2[\s .]?000"]], "calcul"),
    ("comite", "Quelle campagne est supprimée, et pourquoi ?", [["radio"], ["10 ?%", "augmentation", "budget"]], "lecture"),
    ("comite", "Qui fait passer les entretiens pour le poste de commercial ?", [["lea"]], "lecture"),
    ("comite", "Quel est le nom du futur directeur commercial ?", [ABSENT], "absent"),
    ("reunion-fr", "Comment s'appelle l'intervenante et quel est son poste ?", [["[ae]mbar", "anne-barr"], ["analyste"]], "lecture"),
    ("reunion-fr", "Combien de stratégies principales sont présentées, et lesquelles ?",
     [["cinq", r"\b5\b"], ["besoin"], ["humain"], ["repetition"], ["assistance", "securite"]], "énumération"),
    ("reunion-fr", "Quelles sont les étapes du processus présenté pour les nouveaux arrivants ?", [["attraction", "attirer"], ["transition"], ["retention"]], "énumération"),
    ("reunion-fr", "Dans quelles langues l'interprétation est-elle proposée ?", [["espagnol"], ["francais"], ["arabe"]], "lecture"),
    ("reunion-fr", "Quels pays sont cités à propos du manque de temps des bénévoles ?", [["australie"], ["philippin"]], "lecture"),
    ("reunion-fr", "Quelle première tâche les organisateurs donnent-ils souvent aux nouveaux arrivants, et pourquoi ?",
     [["page (d'|de l')?utilisat"], ["sur", "safe", "securi"]], "lecture"),
    ("reunion-fr", "Quelle recherche est citée à propos des remerciements, et que montre-t-elle ?", [["new york"], ["plus long", "plus longtemps", "longues"]], "lecture"),
    ("reunion-fr", "Combien de participants étaient connectés à la réunion ?", [ABSENT], "absent"),
    ("reunion-fr", "L'intervenante a-t-elle des exemples de réussite pour l'édition sur téléphone portable ?", [["pas encore", r"\bnon\b", "pas d'exemple", "aucun"]], "lecture"),
    ("reunion-fr", "Quels canaux hors wiki sont cités pour rester en contact ?", [["whatsapp"], ["discord"], ["telegram"]], "énumération"),
    ("reunion-fr", "Pourquoi déconseille-t-on aux débutants de commencer par éditer Wikipédia ?", [["avance", "difficile", "complexe"]], "lecture"),
    ("reunion-fr", "Quelles organisations font partie du réseau ?", [["uk", "royaume"], ["argentin"], ["ghana"]], "énumération"),
    ("clip-fr", "Qui a formulé la tragédie des communs, et en quelle année ?", [["1968"], ["ardyn", "hardin"]], "lecture"),
    ("clip-fr", "Combien de conditions Ostrom pose-t-elle à l'émergence d'un commun ?", [["sept", r"\b7\b"]], "énumération"),
    ("clip-fr", "Quels sont les deux exemples de communs présentés ?", [["openlaw", "open law"], ["wikispeed", "wiki speed"]], "lecture"),
    ("clip-fr", "Quand un bien est-il un commun, et pas seulement un bien commun ?", [["collecti"], ["appropriation", "etat", "prive"]], "lecture"),
]


def fold(text: str) -> str:
    return unicodedata.normalize("NFD", text).encode("ascii", "ignore").decode().lower().replace("’", "'")


def score(answer: str, groups: list[list[str]]) -> float:
    folded = fold(answer)
    return sum(any(re.search(pattern, folded) for pattern in group) for group in groups) / len(groups)


def clock(seconds: float) -> str:
    seconds = int(seconds)
    return f"{seconds // 3600:02d}:{seconds // 60 % 60:02d}:{seconds % 60:02d}"


def transcripts() -> dict[str, str]:
    texts = {"comite": COMITE}
    for key in ("reunion-fr", "clip-fr"):
        found = sorted((settings.data_dir / "corpus" / ".cache").glob(f"{key}--*--v{TRANSCRIPTION_VERSION}.json"))
        if not found:
            raise SystemExit(f"{key} : pas de transcription en cache (lancer un suivi de qualité d'abord)")
        rows = json.loads(found[-1].read_text(encoding="utf-8"))["rows"]
        texts[key] = "\n".join(f"[{clock(start)}] {text}" for start, _, text in rows)
    return texts


def ask(prompt: str, think: bool) -> dict:
    """Streams one answer; times the first visible word and the whole answer."""
    payload = {
        "model": ai_models.llm_model(),
        "messages": [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": prompt}],
        "stream": True, "think": think,
        "options": {"temperature": CHAT_TEMPERATURE, "num_ctx": settings.llm_num_ctx,
                    "num_predict": THINK_MAX_OUTPUT_TOKENS if think else CHAT_MAX_OUTPUT_TOKENS},
    }
    start, first, answer, thinking, last = time.monotonic(), None, [], [], {}
    with httpx.Client(timeout=600) as client, client.stream("POST", f"{settings.ollama_url}/api/chat", json=payload) as response:
        response.raise_for_status()
        for line in response.iter_lines():
            if not line.strip():
                continue
            chunk = json.loads(line)
            message = chunk.get("message") or {}
            if message.get("thinking"):
                thinking.append(message["thinking"])
            if message.get("content"):
                if first is None and "".join(answer + [message["content"]]).strip():
                    first = time.monotonic() - start
                answer.append(message["content"])
            if chunk.get("done"):
                last = chunk
    return {
        "answer": "".join(answer).strip(), "thinking_chars": len("".join(thinking)),
        "first_word_s": round(first if first is not None else time.monotonic() - start, 2),
        "total_s": round(time.monotonic() - start, 2), "tokens": last.get("eval_count"), "done_reason": last.get("done_reason"),
    }


def summary(rows: list[dict]) -> dict:
    return {
        "score": round(100 * statistics.mean(row["score"] for row in rows), 1),
        "exact": sum(row["score"] == 1 for row in rows),
        "first_word_s": round(statistics.median(row["first_word_s"] for row in rows), 2),
        "total_s": round(statistics.median(row["total_s"] for row in rows), 2),
        "total_mean_s": round(statistics.mean(row["total_s"] for row in rows), 2),
        "cut": sum(row["done_reason"] == "length" for row in rows),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs", type=int, default=2)
    parser.add_argument("--out", default=str(settings.data_dir / "corpus" / ".cache" / "think.json"))
    args = parser.parse_args()
    texts = transcripts()
    ask(video_answer_prompt("Bonjour", texts["clip-fr"], []), False)  # loads the model: not counted
    rows = []
    for run in range(args.runs):
        for think in (False, True):
            for key, question, groups, kind in QUESTIONS:
                prompt = video_answer_prompt(question, f"TRANSCRIPTION :\n{texts[key]}", [])
                result = ask(prompt, think)
                rows.append({"run": run, "think": think, "content": key, "kind": kind, "question": question,
                             "score": score(result["answer"], groups), **result})
                print(f"{'réfléchir' if think else 'direct   '} {run} {key:10} {rows[-1]['score']:.2f} "
                      f"{result['first_word_s']:6.1f} s {result['total_s']:6.1f} s  {question[:60]}", flush=True)
    report = {"model": ai_models.llm_model(), "num_ctx": settings.llm_num_ctx, "runs": args.runs,
              "direct": summary([row for row in rows if not row["think"]]), "think": summary([row for row in rows if row["think"]]),
              "by_kind": {kind: {mode: summary([row for row in rows if row["kind"] == kind and row["think"] == think])
                                 for mode, think in (("direct", False), ("think", True))}
                          for kind in sorted({row["kind"] for row in rows})},
              "rows": rows}
    with open(args.out, "w", encoding="utf-8") as handle:
        json.dump(report, handle, ensure_ascii=False, indent=1)
    print(json.dumps({key: report[key] for key in ("model", "direct", "think", "by_kind")}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
