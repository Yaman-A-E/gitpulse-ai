// Report narrative as safe DOM (WP-27; FR-052, FR-053, AI_AND_EVIDENCE §9).
//
// The stored narrative is plain text with fixed section titles and "- " items. Model text
// stays text; an inline citation such as [pr:12] becomes a link only when that id is one of
// the report's stored, backend-verified sources - otherwise it stays as written.

import { el, githubLink } from "./dom.js";
import { evidenceLabel } from "./evidence.js";

export const SECTION_TITLES = ["Özet", "Önemli değişiklikler", "Gözlenen sinyaller", "Belirsizlikler"];
const CITATION = /\[(commit:[0-9a-f]{40,64}|pr:[1-9][0-9]{0,9}|issue:[1-9][0-9]{0,9})\]/g;

export function withCitations(text, sources) {
  const urls = new Map();
  for (const source of Array.isArray(sources) ? sources : []) {
    const url = source?.html_url ?? source?.url;
    if (typeof source?.evidence_id === "string" && typeof url === "string") urls.set(source.evidence_id, url);
  }
  const parts = [];
  let position = 0;
  for (const match of String(text).matchAll(CITATION)) {
    if (match.index > position) parts.push(text.slice(position, match.index));
    const id = match[1];
    parts.push(urls.has(id) ? githubLink(urls.get(id), evidenceLabel(id)) : match[0]);
    position = match.index + match[0].length;
  }
  if (position < String(text).length) parts.push(String(text).slice(position));
  return parts;
}

export function renderNarrative(text, sources) {
  const blocks = [];
  let list = null;
  for (const raw of String(text || "").split("\n")) {
    const line = raw.trim();
    if (!line) {
      list = null;
      continue;
    }
    if (SECTION_TITLES.includes(line)) {
      list = null;
      blocks.push(el("h3", {}, line));
    } else if (line.startsWith("- ")) {
      if (!list) {
        list = el("ul", {});
        blocks.push(list);
      }
      list.appendChild(el("li", {}, withCitations(line.slice(2), sources)));
    } else {
      list = null;
      blocks.push(el("p", {}, withCitations(line, sources)));
    }
  }
  return el("div", { class: "narrative" }, blocks);
}
