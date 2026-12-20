// Fallback pages (WP-23): unknown address and repository screens without a selection.

import { el, replaceChildren } from "../dom.js";
import { emptyState } from "../components.js";

export const notFoundPage = {
  title: "Sayfa bulunamadı",
  render(container) {
    replaceChildren(container, emptyState("Sayfa bulunamadı", "Bu adreste bir ekran yok.",
      el("a", { href: "#/", class: "button" }, "Repository listesine dön")));
  },
};

export const noRepositoryPage = {
  title: "Repository seçin",
  render(container) {
    replaceChildren(container, emptyState("Önce bir repository seçin",
      "Bu ekran seçili repository'nin verisini gösterir.",
      el("a", { href: "#/", class: "button" }, "Repository listesine git")));
  },
};
