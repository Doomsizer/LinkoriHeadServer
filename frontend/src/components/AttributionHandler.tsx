"use client";

import { usePathname } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import {
  captureAttributionFromUrl,
  clearPendingPromoCode,
  getPendingPromoCode,
} from "@/lib/attribution";
import {
  clearPendingRefCode,
  getPendingRefCode,
} from "@/lib/referral";

type Notice = {
  text: string;
  error: boolean;
};

function getCookie(name: string): string {
  const match = document.cookie.match(new RegExp(`(?:^|; )${name}=([^;]*)`));
  return match ? decodeURIComponent(match[1]) : "";
}

async function postJson(url: string, body: unknown): Promise<Response> {
  return fetch(url, {
    method: "POST",
    credentials: "include",
    headers: {
      "Content-Type": "application/json",
      "X-CSRFToken": getCookie("csrftoken"),
    },
    body: JSON.stringify(body),
  });
}

export function AttributionHandler() {
  const pathname = usePathname();
  const applying = useRef(false);
  const [notice, setNotice] = useState<Notice | null>(null);

  const applyPending = useCallback(async () => {
    if (applying.current) return;

    const promo = getPendingPromoCode();
    const ref = getPendingRefCode();
    if (!promo && !ref) return;

    applying.current = true;
    const messages: string[] = [];
    let successes = 0;

    try {
      const me = await fetch("/api/accounts/me/", {
        credentials: "include",
      });
      if (!me.ok) return;

      if (ref) {
        try {
          const response = await postJson("/api/accounts/apply-referral/", {
            referral_code: ref,
          });
          const data = await response.json().catch(() => ({}));
          if (response.ok) {
            clearPendingRefCode();
            successes += 1;
            messages.push(data.message || "Реферальный код применен.");
          } else if (response.status === 400 || response.status === 404) {
            clearPendingRefCode();
            const detail = String(data.detail || "");
            if (!/уже|already/i.test(detail)) {
              messages.push(detail || "Реферальный код не применен.");
            }
          }
        } catch {
          // Сеть недоступна: оставляем код до следующей попытки.
        }
      }

      if (promo) {
        try {
          const response = await postJson("/api/billing/web/promo/redeem/", {
            code: promo,
          });
          const data = await response.json().catch(() => ({}));
          if (response.ok) {
            clearPendingPromoCode();
            successes += 1;
            const days = typeof data.days === "number" ? data.days : null;
            const code = data.code || promo;
            messages.push(
              days
                ? `Промокод ${code} активирован: +${days} дн.`
                : `Промокод ${code} активирован.`,
            );
          } else if (response.status === 400 || response.status === 404) {
            clearPendingPromoCode();
            const detail =
              typeof data.detail === "string" ? data.detail : "";
            messages.push(detail || "Промокод не активирован.");
          }
        } catch {
          // Сеть недоступна: оставляем промокод до следующей попытки.
        }
      }

      if (messages.length) {
        setNotice({
          text: messages.join(" "),
          error: successes === 0,
        });
        window.dispatchEvent(new Event("linkori-attribution-applied"));
      }
    } finally {
      applying.current = false;
    }
  }, []);

  useEffect(() => {
    captureAttributionFromUrl();
    void applyPending();

    const onAuthChanged = () => {
      void applyPending();
    };
    window.addEventListener("linkori-auth-changed", onAuthChanged);

    return () => {
      window.removeEventListener("linkori-auth-changed", onAuthChanged);
    };
  }, [applyPending, pathname]);

  useEffect(() => {
    if (!notice) return;
    const timer = window.setTimeout(() => setNotice(null), 8000);
    return () => window.clearTimeout(timer);
  }, [notice]);

  if (!notice) return null;

  return (
    <div
      role="status"
      className={`fixed bottom-4 left-4 right-4 z-[60] rounded-[14px] border p-3.5 text-xs leading-relaxed shadow-[0_18px_50px_rgba(4,1,16,0.95)] backdrop-blur-md sm:left-auto sm:max-w-sm ${
        notice.error
          ? "border-[#ec5f49]/45 bg-[#2d1020]/95 text-[#ffb0a3]"
          : "border-[#2fbf8a]/45 bg-[#0d2720]/95 text-[#9cf5c9]"
      }`}
    >
      {notice.text}
    </div>
  );
}
