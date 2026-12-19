"use client";

import Link from "next/link";
import { useHoliday } from "./HolidayProvider";

function formatEndsAt(value?: string | null): string {
  if (!value) return "";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  return new Intl.DateTimeFormat("ru-RU", {
    day: "numeric",
    month: "long",
  }).format(date);
}

export function HolidayBanner() {
  const holiday = useHoliday();

  if (!holiday.active || !holiday.theme_enabled) {
    return null;
  }

  const title = (holiday.banner_title || "").trim();
  const percent = holiday.discount_percent > 0 ? holiday.discount_percent : 0;
  const text = (holiday.banner_text || "")
    .split("{percent}")
    .join(percent > 0 ? String(percent) : "")
    .replace(/\s{2,}/g, " ")
    .replace(/\s+([.,!?])/g, "$1")
    .trim();
  const label = (holiday.discount_label || "Скидка").trim();
  const endsAt = formatEndsAt(holiday.ends_at);

  if (!title && !text && percent <= 0) {
    return null;
  }

  return (
    <section className="mx-auto max-w-6xl px-4 pt-6">
      <div className="holiday-banner relative overflow-hidden rounded-[22px] border border-[#7ae9eb]/35 bg-gradient-to-r from-[#231447] via-[#2b1852] to-[#122342] p-6 pt-7 shadow-[0_22px_55px_-18px_rgba(6,3,20,0.95),0_0_38px_-16px_rgba(122,233,235,0.45)] sm:p-7 sm:pt-8">
        <div
          aria-hidden="true"
          className="pointer-events-none absolute inset-x-3 top-1.5 flex justify-between"
        >
          {Array.from({ length: 18 }).map((_, index) => (
            <span
              key={index}
              className="holiday-bulb"
              style={{ animationDelay: `${(index % 6) * 0.3}s` }}
            />
          ))}
        </div>

        <div className="relative flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
          <div>
            {title && (
              <h2 className="text-2xl font-extrabold tracking-tight text-[#efeaff] sm:text-3xl">
                {title}
              </h2>
            )}
            {text && (
              <p className="mt-2 max-w-2xl text-sm leading-relaxed text-[#cfc6ff]">
                {text}
              </p>
            )}
          </div>

          <div className="flex shrink-0 flex-col items-start gap-2 sm:items-end">
            {percent > 0 && (
              <span className="rounded-full border border-[#f472b6]/45 bg-[#f472b6]/15 px-3 py-1 text-xs font-bold text-[#fbcfe8]">
                {label} −{percent}%
              </span>
            )}
            {endsAt && (
              <span className="text-[11px] text-[#9e96cc]">До {endsAt}</span>
            )}
            <Link
              href="/#pricing"
              className="rounded-[12px] bg-[#7ae9eb] px-4 py-2 text-xs font-bold text-[#120b28] shadow-[0_0_22px_-6px_rgba(122,233,235,0.6)] transition hover:bg-[#9ef1f3]"
            >
              Выбрать тариф
            </Link>
          </div>
        </div>
      </div>
    </section>
  );
}
