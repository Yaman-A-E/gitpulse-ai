// The selected repository (WP-23). Only its id and name are kept, in sessionStorage of
// this tab; no tokens or other data are ever stored in the browser.

const KEY = "gitpulse.selectedRepository";
const listeners = new Set();

function storage() {
  try {
    return globalThis.sessionStorage || null;
  } catch {
    return null;
  }
}

export function getSelectedRepository() {
  const raw = storage()?.getItem(KEY);
  if (!raw) return null;
  try {
    const value = JSON.parse(raw);
    if (Number.isInteger(value?.id) && value.id > 0 && typeof value.full_name === "string") {
      return { id: value.id, full_name: value.full_name };
    }
  } catch {
    /* ignore a damaged value */
  }
  return null;
}

export function setSelectedRepository(repository) {
  const value =
    repository && Number.isInteger(repository.id) && repository.id > 0
      ? { id: repository.id, full_name: String(repository.full_name || "") }
      : null;
  const store = storage();
  if (store) {
    if (value) store.setItem(KEY, JSON.stringify(value));
    else store.removeItem(KEY);
  }
  for (const listener of listeners) listener(value);
}

export function onSelectedRepositoryChange(listener) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}
