"use client";

import { createContext, useContext, useEffect, useState } from "react";
import type { PublicHoliday } from "@/lib/api";

const INACTIVE_HOLIDAY: PublicHoliday = {
  active: false,
  name: "",
  theme_enabled: false,
  banner_title: "",
  banner_text: "",
  discount_percent: 0,
  discount_label: "",
  starts_at: null,
  ends_at: null,
};

const HolidayContext = createContext<PublicHoliday>(INACTIVE_HOLIDAY);

export function HolidayProvider({ children }: { children: React.ReactNode }) {
  const [holiday, setHoliday] = useState<PublicHoliday>(INACTIVE_HOLIDAY);

  useEffect(() => {
    let active = true;

    fetch("/api/billing/holiday/", { cache: "no-store", credentials: "include" })
      .then((res) => (res.ok ? res.json() : null))
      .then((data) => {
        if (!active || !data || typeof data.active !== "boolean") return;
        setHoliday(data as PublicHoliday);
      })
      .catch(() => {
        // Оформление и баннер не обязательны для работы сайта.
      });

    return () => {
      active = false;
    };
  }, []);

  return <HolidayContext.Provider value={holiday}>{children}</HolidayContext.Provider>;
}

export function useHoliday(): PublicHoliday {
  return useContext(HolidayContext);
}
