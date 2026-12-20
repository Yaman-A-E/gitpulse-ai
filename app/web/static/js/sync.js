// Starting and following a sync run (WP-24; FR-007, FR-059, API_CONTRACT §4, NFR-006).
//
// The POST answers 202 at once; the run is then followed with GET /api/sync-runs/{id}
// every 2 s, every 5 s after the first minute, until a terminal status. A second start
// while a run is active (409 SYNC_ALREADY_ACTIVE) follows the running one instead.
// Short network problems are retried a few times before giving up.

import { ApiError } from "./api.js";

export const TERMINAL = new Set(["success", "partial", "failed", "interrupted"]);
export const MAX_POLL_FAILURES = 5;

export const STAGE_TEXT = {
  queued: "Sırada bekliyor",
  commits: "Commit'ler okunuyor",
  pull_requests: "Pull request'ler okunuyor",
  issues: "Issue'lar okunuyor",
  relations: "İlişkiler kuruluyor",
  finalizing: "Sonuçlar kaydediliyor",
  completed: "Bitti",
};

export const RESULT_TEXT = {
  success: "Senkronizasyon tamamlandı. Bütün bölümler eksiksiz alındı.",
  partial: "Senkronizasyon kısmi tamamlandı. Kullanılabilir veri kaydedildi ama bazı bölümler eksik; analizlerde kısmi veri uyarısı görünecek.",
  failed: "Senkronizasyon başarısız oldu. Daha önce kaydedilmiş veriler korunuyor.",
  interrupted: "Senkronizasyon yarıda kaldı (uygulama yeniden başlamış olabilir). Daha önce kaydedilmiş veriler korunuyor; yeniden başlatabilirsiniz.",
};

export function pollDelay(elapsedMs) {
  return elapsedMs < 60000 ? 2000 : 5000;
}

export function sleep(ms, signal) {
  return new Promise((resolve, reject) => {
    if (signal?.aborted) {
      reject(new ApiError({ code: "ABORTED" }));
      return;
    }
    const timer = setTimeout(resolve, ms);
    signal?.addEventListener("abort", () => {
      clearTimeout(timer);
      reject(new ApiError({ code: "ABORTED" }));
    }, { once: true });
  });
}

// Waiting between polls; tests replace it to run without real delays.
export const timing = { wait: sleep };

// Start a run; a run that is already active is followed instead of failing.
export async function startSync(api, repositoryId, { signal } = {}) {
  try {
    const accepted = await api.post(`/api/repositories/${repositoryId}/sync`, {}, { signal });
    return { runId: accepted.sync_run_id, alreadyActive: false };
  } catch (error) {
    const runId = error?.details?.sync_run_id;
    if (error?.code === "SYNC_ALREADY_ACTIVE" && Number.isInteger(runId) && runId > 0) {
      return { runId, alreadyActive: true };
    }
    throw error;
  }
}

// Follow a run until it ends. onUpdate(run) is called with every answer.
export async function watchSync(api, runId, { signal, onUpdate = () => {}, onRetry = () => {}, wait = timing.wait, now = Date.now } = {}) {
  const started = now();
  let failures = 0;
  const stopIfLeft = () => {
    if (signal?.aborted) throw new ApiError({ code: "ABORTED" });
  };
  for (;;) {
    stopIfLeft();
    let run;
    try {
      run = await api.get(`/api/sync-runs/${runId}`, { signal });
      failures = 0;
    } catch (error) {
      if (error?.code === "ABORTED" || !error?.retryable || ++failures >= MAX_POLL_FAILURES) throw error;
      onRetry(error, failures);
      stopIfLeft();
      await wait(pollDelay(now() - started), signal);
      continue;
    }
    onUpdate(run);
    if (TERMINAL.has(run.status)) return run;
    stopIfLeft();
    await wait(pollDelay(now() - started), signal);
  }
}
