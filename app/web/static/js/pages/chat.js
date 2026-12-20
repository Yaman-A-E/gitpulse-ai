// AI Assistant (WP-27; FR-040-FR-049, FR-063, FR-065, AI_AND_EVIDENCE §8).
//
// Ask about the selected repository; the answer shows its verified sources, uncertainty
// notes and whether the evidence was enough. A sourced answer, an answer without enough
// evidence and a model error look different. Past sessions of this repository can be
// reopened; their sources come from the stored snapshot.

import { api, withQuery } from "../api.js";
import { el, githubLink, replaceChildren } from "../dom.js";
import { badge, coverageNotice, emptyState, errorPanel, loading, pageHeader } from "../components.js";
import { evidenceLabel, TYPE_TEXT } from "../evidence.js";
import { formatDateTime } from "../format.js";
import { periodProblem } from "../period.js";

const MIN_CHARS = 3;
const MAX_CHARS = 2000;
export const PRIVACY_NOTE =
  "Seçili public GitHub kayıtlarının ilgili bölümleri ve yazdığınız soru, yanıt oluşturmak için haricî dil modeli sağlayıcısına gönderilir. Kişisel ya da gizli bilgi yazmayın.";

function sourceList(sources) {
  if (!sources.length) return null;
  return el("div", { class: "sources" },
    el("h4", {}, "Kaynaklar"),
    el("ul", {}, sources.map((s) => el("li", {},
      githubLink(s.html_url ?? s.url, s.title ? `${evidenceLabel(s.evidence_id)} — ${s.title}` : evidenceLabel(s.evidence_id)),
      s.event_at ? el("span", { class: "muted" }, ` · ${formatDateTime(s.event_at)}`) : null))));
}

function answerKind(insufficient, sources) {
  if (insufficient) return badge("Kanıt yetersiz", "warning");
  return sources.length ? badge("Kaynaklı cevap", "ok") : badge("Kaynaksız cevap", "warning");
}

function userMessage(text, at) {
  return el("li", { class: "message message--user" },
    el("p", { class: "message__who" }, "Siz", at ? el("span", { class: "muted" }, ` · ${formatDateTime(at)}`) : null),
    el("p", { class: "message__text" }, text));
}

function assistantMessage({ answer, sources = [], notes = [], insufficient = null, modelId = null, at = null }) {
  return el("li", { class: "message message--assistant" },
    el("p", { class: "message__who" }, "GitPulse AI ",
      insufficient === null ? null : answerKind(insufficient, sources),
      at ? el("span", { class: "muted" }, ` · ${formatDateTime(at)}`) : null),
    el("p", { class: "message__text" }, answer),
    notes.length ? el("div", { class: "uncertainty" }, el("h4", {}, "Belirsizlikler"),
      el("ul", {}, notes.map((n) => el("li", {}, n)))) : null,
    sourceList(sources),
    modelId ? el("p", { class: "muted message__model" }, `Model: ${modelId}`) : el("p", { class: "muted message__model" }, "Model kullanılmadı"));
}

export const chatPage = {
  title: "AI asistan",
  render(container, { params, signal, navigate, repository }) {
    const repoId = params.id;
    let sessionId = params.sessionId || null;
    const sessionsBox = el("nav", { class: "panel sessions", "aria-labelledby": "sessions-title" });
    const thread = el("ol", { class: "thread", "aria-live": "polite" });
    const status = el("div", { class: "chat-status", "aria-live": "assertive" });
    const question = el("textarea", { id: "chat-question", name: "question", rows: "3", maxlength: String(MAX_CHARS),
      required: true, "aria-describedby": "chat-help chat-privacy" });
    const counter = el("span", { class: "muted", id: "chat-help" }, `${MIN_CHARS}–${MAX_CHARS} karakter`);
    const from = el("input", { id: "chat-from", name: "date_from", type: "date" });
    const to = el("input", { id: "chat-to", name: "date_to", type: "date" });
    const typeBoxes = Object.entries(TYPE_TEXT).map(([value, label]) =>
      el("label", { class: "check" }, el("input", { type: "checkbox", name: "types", value, checked: true }), ` ${label}`));
    const diff = el("input", { id: "chat-diff", type: "checkbox", name: "include_diff" });
    const send = el("button", { type: "submit" }, "Sor");
    const form = el("form", { class: "panel chat-form", "aria-label": "Soru sor", on: { submit: onAsk } },
      el("div", { class: "field" }, el("label", { for: "chat-question" }, "Sorunuz"), question, counter),
      el("details", {}, el("summary", {}, "Kapsam (isteğe bağlı)"),
        el("div", { class: "form-row" },
          el("div", { class: "field" }, el("label", { for: "chat-from" }, "Başlangıç (UTC)"), from),
          el("div", { class: "field" }, el("label", { for: "chat-to" }, "Bitiş (UTC)"), to)),
        el("fieldset", { class: "checks" }, el("legend", {}, "Kayıt türleri"), typeBoxes),
        el("label", { class: "check", for: "chat-diff" }, diff, " Commit değişikliklerini (diff) de kullan")),
      el("p", { class: "field__help", id: "chat-privacy" }, PRIVACY_NOTE),
      send, status);

    replaceChildren(container,
      pageHeader("AI asistan", repository ? repository.full_name : null,
        el("a", { href: `#/repos/${repoId}/chat`, class: "button button--secondary" }, "Yeni sohbet")),
      el("div", { class: "chat-layout" }, sessionsBox,
        el("section", { class: "chat-main", "aria-label": "Sohbet" }, thread, form)));

    async function loadSessions() {
      replaceChildren(sessionsBox, el("h2", { id: "sessions-title" }, "Sohbetler"), loading());
      try {
        const data = await api.get(withQuery(`/api/repositories/${repoId}/chat-sessions`, { per_page: 50 }), { signal });
        const items = data.items || [];
        replaceChildren(sessionsBox, el("h2", { id: "sessions-title" }, "Sohbetler"),
          items.length
            ? el("ul", { class: "list" }, items.map((s) => el("li", { class: s.id === sessionId ? "is-selected" : null },
              el("a", { href: `#/repos/${repoId}/chat/${s.id}`, "aria-current": s.id === sessionId ? "page" : null }, s.title),
              el("p", { class: "muted" }, `${s.message_count} mesaj · ${formatDateTime(s.updated_at)}`))))
            : el("p", { class: "muted" }, "Bu repository için kayıtlı sohbet yok."));
      } catch (error) {
        if (error.code === "ABORTED") return;
        replaceChildren(sessionsBox, el("h2", { id: "sessions-title" }, "Sohbetler"), errorPanel(error, { onRetry: loadSessions }));
      }
    }

    async function loadMessages() {
      if (!sessionId) {
        replaceChildren(thread, el("li", { class: "message message--hint" },
          emptyState("Yeni sohbet", "Seçili repository hakkında bir soru sorun. Cevaplar yalnız kayıtlı GitHub verisine dayanır ve kaynaklarıyla gösterilir.")));
        return;
      }
      replaceChildren(thread, el("li", {}, loading("Mesajlar yükleniyor…")));
      try {
        let data = await api.get(withQuery(`/api/chat-sessions/${sessionId}/messages`, { per_page: 100 }), { signal });
        if (data.session.repository_id !== repoId) {
          replaceChildren(thread, el("li", {}, errorPanel({ code: "STALE_SESSION_CONTEXT" })));
          sessionId = null;
          return;
        }
        const pages = data.pagination?.total_pages || 1;
        if (pages > 1) {
          data = await api.get(withQuery(`/api/chat-sessions/${sessionId}/messages`, { per_page: 100, page: pages }), { signal });
        }
        replaceChildren(thread,
          pages > 1 ? el("li", { class: "muted" }, "Daha eski mesajlar gösterilmiyor; son mesajlar aşağıda.") : null,
          data.items.map((m) => m.role === "user"
            ? userMessage(m.content, m.created_at)
            : assistantMessage({ answer: m.content, sources: m.evidence || [], modelId: m.model_id, at: m.created_at })));
      } catch (error) {
        if (error.code === "ABORTED") return;
        replaceChildren(thread, el("li", {}, errorPanel(error, { onRetry: loadMessages })));
      }
    }

    async function onAsk(event) {
      event.preventDefault();
      const text = question.value.trim();
      if (text.length < MIN_CHARS || text.length > MAX_CHARS) {
        replaceChildren(status, el("p", { class: "form-error" }, `Soru ${MIN_CHARS}–${MAX_CHARS} karakter olmalı.`));
        return;
      }
      const period = { date_from: from.value, date_to: to.value };
      const problem = periodProblem(period);
      if (problem) {
        replaceChildren(status, el("p", { class: "form-error" }, problem));
        return;
      }
      const types = typeBoxes.map((label) => label.firstChild).filter((box) => box.checked).map((box) => box.value);
      if (!types.length) {
        replaceChildren(status, el("p", { class: "form-error" }, "En az bir kayıt türü seçin."));
        return;
      }
      const body = { question: text, types, include_diff: Boolean(diff.checked) };
      if (sessionId) body.session_id = sessionId;
      if (period.date_from) Object.assign(body, period);
      if (thread.firstChild?.classList?.contains?.("message--hint")) replaceChildren(thread);
      thread.appendChild(userMessage(text, null));
      send.disabled = true;
      replaceChildren(status, loading("Kanıt seçiliyor ve cevap hazırlanıyor…"));
      try {
        const answer = await api.post(`/api/repositories/${repoId}/chat`, body, { signal, timeoutMs: 90000 });
        thread.appendChild(assistantMessage({
          answer: answer.answer, sources: answer.sources || [], notes: answer.uncertainty_notes || [],
          insufficient: answer.insufficient_evidence, modelId: answer.model_id,
        }));
        replaceChildren(status, coverageNotice(answer.coverage));
        question.value = "";
        rememberSession(answer.session_id);
      } catch (error) {
        if (error.code === "ABORTED") return;
        replaceChildren(status, errorPanel(error));
        rememberSession(error.details?.session_id);
      } finally {
        send.disabled = false;
      }
    }

    // A new session gets its own address without reloading the screen.
    function rememberSession(id) {
      if (!Number.isInteger(id) || id <= 0 || id === sessionId) return;
      sessionId = id;
      globalThis.history?.replaceState?.(null, "", `#/repos/${repoId}/chat/${id}`);
      loadSessions();
    }

    loadSessions();
    loadMessages();
    return () => {};
  },
};
