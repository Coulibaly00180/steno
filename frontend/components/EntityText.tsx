"use client";

import Link from "next/link";
import { Fragment } from "react";
import { splitEntities, type EntityMatcher } from "../lib/entityLinks";

/** Text in which the people, organisations and places of the video open their page (feuille de route n° 4, phase 2). */
export default function EntityText({ text, matcher }: { text: string; matcher?: EntityMatcher | null }) {
  if (!matcher) return <>{text}</>;
  return <>{splitEntities(text, matcher).map((piece, index) => typeof piece === "string"
    ? <Fragment key={index}>{piece}</Fragment>
    : <Link key={index} href={`/entities/${piece.entity.id}`} className="entity-link"
      title={`${piece.entity.kind_label} · ${piece.entity.videos > 1 ? `${piece.entity.videos} vidéos` : "cette vidéo seulement"}`}>{piece.text}</Link>)}</>;
}
