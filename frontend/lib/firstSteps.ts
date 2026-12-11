// First steps on the home page (feuille de route n° 4, phase 5): four things to try, ticked from the library.
// Tested by frontend-tests: node --experimental-strip-types --test tests/firstSteps.test.mjs

export type StepKey = "import" | "ask" | "rename" | "review";
export type FirstStepsState = { hidden: boolean; steps: Record<StepKey, boolean> };

export type FirstStep = { key: StepKey; label: string; hint: string; href: string | null; action: string | null };

/** The steps in the order they make sense; the import is done on the home page itself, below the list. */
export function firstSteps(latestVideoId: string | null): FirstStep[] {
  return [
    { key: "import", label: "Importer une vidéo ou un fichier audio", hint: "Ci-dessous, ou en enregistrant une réunion.", href: null, action: null },
    { key: "ask", label: "Poser une question", hint: "Sur une vidéo ou sur toute la bibliothèque.", href: "/ask", action: "Demander" },
    { key: "rename", label: "Renommer un intervenant", hint: "« Intervenant 1 » devient un nom, partout dans la transcription.",
      href: latestVideoId ? `/videos/${latestVideoId}` : "/library", action: "Ouvrir une vidéo" },
    { key: "review", label: "Réviser un quiz", hint: "Questions tirées d'une vidéo, revues à intervalles croissants.", href: "/review", action: "Réviser" },
  ];
}

export function doneCount(state: FirstStepsState): number {
  return Object.values(state.steps).filter(Boolean).length;
}

/** Shown until hidden by the reader or done entirely; never on an unknown state (the API did not answer). */
export function showFirstSteps(state: FirstStepsState | null): boolean {
  return !!state && !state.hidden && doneCount(state) < Object.keys(state.steps).length;
}
