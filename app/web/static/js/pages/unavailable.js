// Fallback pages (WP-23): unknown address and screens that are not part of this version yet.

import { el, replaceChildren } from "../dom.js";
import { emptyState } from "../components.js";

export const notFoundPage = {
  title: "Sayfa bulunamadı",
  render(container) {
    replaceChildren(container, emptyState("Sayfa bulunamadı", "Bu adreste bir ekran yok.",
      el("a", { href: "#/", class: "button" }, "Repository listesine dön")));
  },
};

export function notReadyPage(title) {
  return {
    title,
    render(container) {
      replaceChildren(container, emptyState(title, "Bu ekran henüz hazır değil.",
        el("a", { href: "#/", class: "button" }, "Repository listesine dön")));
    },
  };
}

export const noRepositoryPage = {
  title: "Repository seçin",
  render(container) {
    replaceChildren(container, emptyState("Önce bir repository seçin",
      "Bu ekran seçili repository'nin verisini gösterir.",
      el("a", { href: "#/", class: "button" }, "Repository listesine git")));
  },
};
