import { setPendingRefCode } from "./referral";

const PROMO_STORAGE_KEY = "linkori_promo_code";

function readStorage(key: string): string {
  if (typeof window === "undefined") return "";
  try {
    return (window.localStorage.getItem(key) || "").trim();
  } catch {
    return "";
  }
}

function writeStorage(key: string, value: string): void {
  try {
    window.localStorage.setItem(key, value);
  } catch {
    // Игнорируем недоступное хранилище.
  }
}

function removeStorage(key: string): void {
  try {
    window.localStorage.removeItem(key);
  } catch {
    // Игнорируем недоступное хранилище.
  }
}

export function getPendingPromoCode(): string {
  return readStorage(PROMO_STORAGE_KEY);
}

export function clearPendingPromoCode(): void {
  removeStorage(PROMO_STORAGE_KEY);
}

export function captureAttributionFromUrl(): void {
  if (typeof window === "undefined") return;

  try {
    const url = new URL(window.location.href);
    const promo = (url.searchParams.get("promo") || "").trim();
    const ref = (url.searchParams.get("ref") || "").trim();

    if (promo) {
      writeStorage(PROMO_STORAGE_KEY, promo.toUpperCase());
    }
    if (ref) {
      setPendingRefCode(ref);
    }

    let changed = false;
    if (url.searchParams.has("promo")) {
      url.searchParams.delete("promo");
      changed = true;
    }
    if (url.searchParams.has("ref")) {
      url.searchParams.delete("ref");
      changed = true;
    }

    if (changed) {
      window.history.replaceState(
        {},
        "",
        `${url.pathname}${url.search}${url.hash}`,
      );
    }
  } catch {
    // Некорректный URL или недоступное хранилище не должны ломать страницу.
  }
}
