// Chart.js adapters (WP-25; FR-030, FR-060). The chart shows exactly the series the API
// returns - nothing is recalculated here. A table with the same numbers is always
// available, so the data stays readable without the chart (screen readers, a missing
// library or a broken series).

import { formatDay } from "./format.js";

// { labels, values } or null when the series cannot be shown faithfully.
export function activitySeries(activity, interval) {
  if (!Array.isArray(activity)) return null;
  const labels = [];
  const values = [];
  for (const bucket of activity) {
    const count = bucket?.commit_count;
    if (typeof bucket?.bucket_start !== "string" || !Number.isInteger(count) || count < 0) return null;
    const day = formatDay(bucket.bucket_start);
    labels.push(interval === "week" ? `${day} haftası` : day);
    values.push(count);
  }
  return { labels, values };
}

export function seriesSummary(series, interval) {
  if (!series || !series.values.length) return "Bu dönem için grafik verisi yok.";
  const total = series.values.reduce((sum, value) => sum + value, 0);
  const peak = Math.max(...series.values);
  const unit = interval === "week" ? "hafta" : "gün";
  const at = series.labels[series.values.indexOf(peak)];
  return total === 0
    ? `Bu dönemde varsayılan dalda commit yok (${series.values.length} ${unit}).`
    : `${series.values.length} ${unit}, toplam ${total} commit; en yüksek ${peak} commit (${at}).`;
}

function cssColor(name, fallback) {
  try {
    const value = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
    return value || fallback;
  } catch {
    return fallback;
  }
}

// Draws a bar chart into the canvas; returns the chart (destroy() it later) or null.
export function drawActivityChart(canvas, series, ChartImpl = globalThis.Chart) {
  if (!series || typeof ChartImpl !== "function") return null;
  try {
    return new ChartImpl(canvas, {
      type: "bar",
      data: {
        labels: series.labels,
        datasets: [{ label: "Commit", data: series.values, backgroundColor: cssColor("--accent", "#1d5bbf") }],
      },
      options: {
        animation: false,
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { display: false } },
        scales: { y: { beginAtZero: true, ticks: { precision: 0 } } },
      },
    });
  } catch {
    return null;
  }
}
