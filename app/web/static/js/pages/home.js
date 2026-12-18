// Home: service status (WP-23). Repository management is added to this page later.

import { api } from "../api.js";
import { el, replaceChildren } from "../dom.js";
import { errorPanel, loading, pageHeader } from "../components.js";
import { formatDateTime } from "../format.js";

export const homePage = {
  title: "Repository'ler",
  render(container, { signal }) {
    const status = el("section", { class: "panel", "aria-labelledby": "status-title" },
      el("h2", { id: "status-title" }, "Servis durumu"), loading("Servis durumu kontrol ediliyor…"));
    replaceChildren(container,
      pageHeader("GitPulse AI", "Herkese açık GitHub repository'lerinin geliştirme geçmişini kanıta dayalı olarak inceleyin."),
      status);

    const load = async () => {
      replaceChildren(status, el("h2", { id: "status-title" }, "Servis durumu"), loading("Servis durumu kontrol ediliyor…"));
      try {
        const health = await api.get("/api/health", { signal });
        replaceChildren(status,
          el("h2", { id: "status-title" }, "Servis durumu"),
          el("dl", { class: "facts" },
            el("dt", {}, "Uygulama"), el("dd", {}, health.status === "ok" ? "Çalışıyor" : String(health.status)),
            el("dt", {}, "Veritabanı"), el("dd", {}, health.database === "ok" ? "Erişilebilir" : String(health.database)),
            el("dt", {}, "Kontrol zamanı"), el("dd", {}, formatDateTime(health.timestamp))));
      } catch (error) {
        if (error.code === "ABORTED") return;
        replaceChildren(status, el("h2", { id: "status-title" }, "Servis durumu"), errorPanel(error, { onRetry: load }));
      }
    };
    load();
  },
};
