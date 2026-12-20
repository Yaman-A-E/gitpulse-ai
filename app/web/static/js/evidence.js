// Evidence ids in the interface (WP-26; AI_AND_EVIDENCE §2.1). "pr:12" -> "PR #12" and the
// record's GitHub address, built only from the repository name and a canonical id; the
// result is checked again by safeGithubUrl before it becomes a link.

import { safeGithubUrl } from "./dom.js";

const ID = /^(commit:[0-9a-f]{40,64}|pr:[1-9][0-9]{0,9}|issue:[1-9][0-9]{0,9})$/;
const FULL_NAME = /^[A-Za-z0-9-]{1,39}\/[A-Za-z0-9._-]{1,100}$/;

export function isEvidenceId(value) {
  return typeof value === "string" && ID.test(value);
}

export function evidenceLabel(value) {
  if (!isEvidenceId(value)) return String(value ?? "");
  const [kind, key] = value.split(":");
  if (kind === "pr") return `PR #${key}`;
  if (kind === "issue") return `Issue #${key}`;
  return `Commit ${key.slice(0, 7)}`;
}

export function evidenceUrl(fullName, value) {
  if (!isEvidenceId(value) || typeof fullName !== "string" || !FULL_NAME.test(fullName)) return null;
  const [kind, key] = value.split(":");
  const path = kind === "pr" ? `pull/${key}` : kind === "issue" ? `issues/${key}` : `commit/${key}`;
  return safeGithubUrl(`https://github.com/${fullName}/${path}`);
}

export const TYPE_TEXT = { commit: "Commit", pull_request: "PR", issue: "Issue" };
