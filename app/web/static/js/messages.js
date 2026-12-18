// User-facing texts for API errors and coverage notes (WP-23; FR-065, NFR-007/008).
// The API's own message is never shown raw; each code maps to a plain Turkish explanation.

const ERRORS = {
  NETWORK_ERROR: ["Sunucuya ulaşılamadı", "GitPulse servisi çalışmıyor olabilir. Bağlantıyı kontrol edip tekrar deneyin."],
  CLIENT_TIMEOUT: ["İstek zaman aşımına uğradı", "Yanıt beklenenden uzun sürdü. Biraz sonra tekrar deneyin."],
  ABORTED: ["İstek iptal edildi", "Sayfa değiştiği için istek durduruldu."],
  BAD_RESPONSE: ["Beklenmeyen yanıt", "Sunucudan okunamayan bir yanıt geldi. Tekrar deneyin."],
  INVALID_CLIENT_REQUEST: ["Geçersiz istek", "Arayüz geçersiz bir adres oluşturdu."],
  DATABASE_UNAVAILABLE: ["Veritabanına ulaşılamıyor", "GitPulse veritabanı çalışmıyor ya da henüz hazır değil. Docker'da yalnız GitPulse servislerinin çalıştığını kontrol edin."],
  REPOSITORY_NOT_FOUND: ["Repository bulunamadı", "Bu kimlikle kayıtlı bir repository yok. Repository listesinden seçin."],
  GITHUB_REPOSITORY_UNAVAILABLE: ["GitHub'da bulunamadı", "Repository yok, private ya da erişime kapalı. Yalnız herkese açık repository'ler eklenebilir."],
  INVALID_REPOSITORY_INPUT: ["Geçersiz repository adresi", "owner/repo ya da https://github.com/owner/repo biçiminde yazın."],
  GITHUB_RATE_LIMITED: ["GitHub istek sınırı doldu", "GitHub API limiti doldu. Sınır sıfırlanınca tekrar deneyin; GITHUB_TOKEN tanımlamak limiti artırır."],
  GITHUB_AUTH_FAILED: ["GitHub anahtarı reddedildi", "Tanımlı GITHUB_TOKEN geçersiz. Sunucu ayarlarını kontrol edin."],
  GITHUB_UPSTREAM_ERROR: ["GitHub yanıt vermedi", "GitHub'dan geçerli bir yanıt alınamadı. Biraz sonra tekrar deneyin."],
  UPSTREAM_TIMEOUT: ["Dış servis zaman aşımı", "GitHub ya da yapay zekâ servisi zamanında yanıt vermedi. Tekrar deneyin."],
  SYNC_ALREADY_ACTIVE: ["Senkronizasyon zaten sürüyor", "Bu repository için çalışan bir senkronizasyon var; bitmesini bekleyin."],
  SYNC_RUN_NOT_FOUND: ["Senkronizasyon kaydı yok", "Bu senkronizasyon kaydı bulunamadı."],
  SYNC_UNAVAILABLE: ["Senkronizasyon başlatılamıyor", "Senkronizasyon servisi şu anda kullanılamıyor."],
  NO_SYNC_DATA: ["Henüz veri yok", "Bu repository için kullanılabilir senkronizasyon verisi yok. Önce senkronizasyonu başlatın."],
  DATE_RANGE_INCOMPLETE: ["Tarih aralığı eksik", "Başlangıç ve bitiş tarihini birlikte seçin ya da ikisini de boş bırakın."],
  INVALID_DATE_RANGE: ["Geçersiz tarih aralığı", "Başlangıç tarihi bitiş tarihinden sonra olamaz."],
  DATE_RANGE_TOO_LARGE: ["Tarih aralığı çok uzun", "En çok 366 günlük bir dönem seçin."],
  VALIDATION_ERROR: ["Geçersiz giriş", "Girilen değerlerden biri kabul edilmedi. Alanları kontrol edin."],
  ORIGIN_NOT_ALLOWED: ["İstek reddedildi", "Değişiklik istekleri yalnız GitPulse sayfasının kendisinden kabul edilir."],
  LLM_NOT_CONFIGURED: ["Yapay zekâ yapılandırılmamış", "Sunucuda GROQ_API_KEY (ya da seçilen sağlayıcının anahtarı) tanımlı değil. Analiz, zaman çizelgesi ve eski raporlar çalışmaya devam eder."],
  LLM_UNAVAILABLE: ["Yapay zekâ servisi kullanılamıyor", "Sağlayıcı anahtarı ya da modeli reddetti veya servis kapalı. Diğer ekranlar çalışmaya devam eder."],
  LLM_UPSTREAM_ERROR: ["Yapay zekâ servisi hata verdi", "Sağlayıcıdan geçerli bir yanıt alınamadı. Biraz sonra tekrar deneyin."],
  LLM_BAD_OUTPUT: ["Cevap doğrulanamadı", "Modelin cevabı kaynak denetiminden geçmedi; doğrulanmamış bir cevap gösterilmedi. Soruyu farklı sözcüklerle tekrar deneyin."],
  RATE_LIMITED: ["Kısa bir bekleme gerekiyor", "Yapay zekâ için dakikalık kullanım sınırı doldu."],
  SESSION_NOT_FOUND: ["Sohbet bulunamadı", "Bu sohbet oturumu kayıtlı değil."],
  STALE_SESSION_CONTEXT: ["Sohbet başka repository'ye ait", "Bu oturum seçili repository'ye ait değil; yeni bir sohbet başlatın."],
  REPORT_NOT_FOUND: ["Rapor bulunamadı", "Bu kimlikle kayıtlı bir rapor yok."],
  NOT_FOUND: ["Bulunamadı", "İstenen kaynak yok."],
};

export function describeError(error) {
  const code = error && typeof error.code === "string" ? error.code : "UNKNOWN";
  const [title, text] = ERRORS[code] || ["Beklenmeyen bir hata oluştu", "İşlem tamamlanamadı. Tekrar deneyin."];
  let hint = "";
  if (typeof error?.retryAfter === "number" && error.retryAfter > 0) {
    hint = `Yaklaşık ${error.retryAfter} saniye sonra tekrar deneyebilirsiniz.`;
  }
  return { code, title, text, hint, retryable: Boolean(error?.retryable) };
}

const NOTES = {
  requested_period_outside_sync_window: "Seçilen dönemin bir kısmı senkronize edilen aralığın dışında; o günler için veri eksik olabilir.",
  previous_period_outside_sync_window: "Karşılaştırılan önceki dönem tam senkronize edilmedi; farklar güvenilir olmayabilir.",
  sync_data_stale: "Veri 24 saatten eski; güncel durum için senkronizasyonu yenileyin.",
  insufficient_data_for_signal: "Bazı sinyal kuralları yeterli veri olmadığı için değerlendirilemedi.",
  commit_activity_drop_not_evaluated: "Commit düşüşü kuralı değerlendirilemedi (önceki dönem eksik ya da commit yok).",
  open_prs_without_merge_in_period_not_evaluated: "Merge edilmeyen PR kuralı değerlendirilemedi (PR verisi eksik).",
  signals_truncated: "Sinyal listesi kısaltıldı.",
  timeline_relations_truncated: "Bazı olayların ilişki listesi kısaltıldı.",
  evidence_recent_events_only: "Soruda belirgin bir anahtar sözcük olmadığı için dönemin en yeni kayıtları kullanıldı.",
  evidence_budget_reached: "Kanıt sınırı doldu; daha az ilgili kayıtlar dahil edilmedi.",
  evidence_candidate_limit_reached: "Aday kayıt sınırına ulaşıldı.",
  evidence_url_rejected: "Doğrulanamayan bağlantılı kayıtlar dışarıda bırakıldı.",
  evidence_trimmed_for_model: "Bazı kayıtlar model bütçesine sığmadığı için anlatıya dahil edilmedi.",
  narrative_sentences_removed: "Kayıtlarla doğrulanamayan bazı cümleler anlatıdan çıkarıldı.",
  narrative_unknown_evidence_ids: "Model geçersiz kaynak kimlikleri verdi; bunlar gösterilmedi.",
  narrative_uncited_highlights_removed: "Kaynağı olmayan önemli değişiklik maddeleri çıkarıldı.",
  narrative_urls_removed: "Anlatıdaki doğrulanmamış bağlantılar kaldırıldı.",
  no_period_events: "Bu dönemde kayıtlı bir olay yok.",
  diff_unavailable: "Değişiklik ayrıntısı (diff) alınamadı.",
  diff_partly_skipped: "Bazı dosya değişiklikleri boyut ya da bütçe nedeniyle dahil edilmedi.",
};

const SECTIONS = {
  commits: "commit", pull_requests: "pull request", issues: "issue", relations: "ilişki",
  commit_details: "commit ayrıntısı", repository: "repository bilgisi",
};
const SECTION_STATES = {
  failed: "alınamadı", cap_reached: "sınıra ulaştı", incomplete: "eksik kaldı",
  skipped: "atlandı", items_rejected: "bazı kayıtları reddedildi",
};

export function noteText(code) {
  if (typeof code !== "string") return "";
  if (NOTES[code]) return NOTES[code];
  for (const [section, label] of Object.entries(SECTIONS)) {
    for (const [state, verb] of Object.entries(SECTION_STATES)) {
      if (code === `${section}_${state}`) return `Senkronizasyonda ${label} verisi ${verb}.`;
    }
  }
  return `Kapsam notu: ${code}`;
}

export const SYNC_STATUS_TEXT = {
  never_synced: "Hiç senkronize edilmedi",
  queued: "Sırada",
  running: "Çalışıyor",
  success: "Tamamlandı",
  partial: "Kısmi tamamlandı",
  failed: "Başarısız",
  interrupted: "Yarıda kaldı",
};
