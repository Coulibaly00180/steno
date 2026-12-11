"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";
import type { Question } from "../lib/quiz";

/**
 * One quiz question (feuille de route n° 4, phase 3), shared by the Quiz tab and the « Réviser » page:
 * the choices, or a card to turn over, then the verdict and the passage that holds the answer.
 * Give it a new `key` for each question: it starts unanswered.
 */
export default function QuizCard({ question, hint, source, takeFocus, onAnswered, onReport, nextLabel, onNext, after }: {
  question: Question;
  hint: string;
  // Before the excerpt: a time to play, or a link to the video at that moment.
  source?: ReactNode;
  // After a step (not on the first load): the question text takes the focus.
  takeFocus: boolean;
  onAnswered: (correct: boolean, answer: { choice?: string; known?: boolean }) => void;
  onReport?: () => void;
  nextLabel: string;
  onNext: () => void;
  // Shown with the verdict, such as the next review.
  after?: ReactNode;
}) {
  // The choice made, or "shown" for a card whose answer is shown, then "known" / "unknown" once assessed.
  const [picked, setPicked] = useState<string | null>(null);
  const answered = picked !== null && picked !== "shown";
  // The control that had the focus disappears at each step: the focus moves to what comes next.
  const heading = useRef<HTMLParagraphElement>(null);
  const knownButton = useRef<HTMLButtonElement>(null);
  const nextButton = useRef<HTMLButtonElement>(null);
  const acted = useRef(false);
  const focusOnMount = useRef(takeFocus);
  useEffect(() => { if (focusOnMount.current) heading.current?.focus(); }, []);
  useEffect(() => {
    if (!acted.current) return;
    if (picked === "shown") knownButton.current?.focus();
    else if (picked !== null) nextButton.current?.focus();
  }, [picked]);

  // Set at once, unlike `picked`: a double click answers only once.
  const done = useRef(false);

  function choose(choice: string) {
    if (done.current) return;
    done.current = acted.current = true;
    setPicked(choice);
    onAnswered(choice === question.answer, { choice });
  }

  function assess(known: boolean) {
    if (done.current) return;
    done.current = acted.current = true;
    setPicked(known ? "known" : "unknown");
    onAnswered(known, { known });
  }

  return <div className="quiz-question">
    <p className="field-hint">{hint}{question.kind === "vrai_faux" ? " · vrai ou faux" : ""}</p>
    <p className="quiz-text" ref={heading} tabIndex={-1}>{question.question}</p>
    {question.kind === "carte"
      ? picked === null && <button type="button" className="btn small" onClick={() => { acted.current = true; setPicked("shown"); }}>Voir la réponse</button>
      : <div className="quiz-choices">{question.choices.map(choice => {
        const state = picked === null ? "" : choice === question.answer ? " right" : choice === picked ? " wrong" : "";
        return <button type="button" key={choice} className={`btn quiz-choice${state}`} onClick={() => choose(choice)}
          disabled={picked !== null}>{choice}</button>;
      })}</div>}
    {picked !== null && <div className="quiz-answer" aria-live="polite">
      {question.kind === "carte"
        ? <p><strong>Réponse :</strong> {question.answer}</p>
        : <p className={picked === question.answer ? "quiz-verdict right" : "quiz-verdict wrong"}>
          {picked === question.answer ? "Bonne réponse." : `La réponse était : ${question.answer}.`}</p>}
      <p className="quiz-source">{source}{source ? " " : ""}« {question.excerpt} »</p>
      {question.kind === "carte" && picked === "shown" && <div className="row">
        <button type="button" ref={knownButton} className="btn small" onClick={() => assess(true)}>Je savais</button>
        <button type="button" className="btn small" onClick={() => assess(false)}>Je ne savais pas</button>
      </div>}
      {answered && after}
    </div>}
    <div className="spread quiz-actions">
      {onReport ? <button type="button" className="text-link link-button" onClick={onReport}
        title="Question fausse ou ambiguë : elle ne sera plus posée">Signaler</button> : <span />}
      {answered && <button type="button" ref={nextButton} className="btn small primary" onClick={onNext}>{nextLabel}</button>}
    </div>
  </div>;
}
