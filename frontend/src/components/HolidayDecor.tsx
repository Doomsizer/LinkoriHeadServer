"use client";

import { useHoliday } from "./HolidayProvider";

const SNOWFLAKES = [
  { left: 4, size: 4, delay: -2, duration: 15, opacity: 0.55 },
  { left: 10, size: 6, delay: -9, duration: 19, opacity: 0.7 },
  { left: 17, size: 3, delay: -5, duration: 13, opacity: 0.5 },
  { left: 24, size: 5, delay: -12, duration: 21, opacity: 0.65 },
  { left: 31, size: 4, delay: -1, duration: 16, opacity: 0.5 },
  { left: 38, size: 6, delay: -7, duration: 22, opacity: 0.7 },
  { left: 45, size: 3, delay: -14, duration: 14, opacity: 0.55 },
  { left: 52, size: 5, delay: -4, duration: 18, opacity: 0.6 },
  { left: 59, size: 4, delay: -10, duration: 17, opacity: 0.5 },
  { left: 66, size: 6, delay: -3, duration: 23, opacity: 0.65 },
  { left: 73, size: 3, delay: -8, duration: 15, opacity: 0.5 },
  { left: 80, size: 5, delay: -13, duration: 20, opacity: 0.65 },
  { left: 87, size: 4, delay: -6, duration: 16, opacity: 0.55 },
  { left: 94, size: 5, delay: -11, duration: 19, opacity: 0.6 },
];

export function HolidayDecor() {
  const holiday = useHoliday();

  if (!holiday.active || !holiday.theme_enabled) {
    return null;
  }

  return (
    <div
      aria-hidden="true"
      className="holiday-decor pointer-events-none fixed inset-0 z-[35] overflow-hidden"
    >
      {SNOWFLAKES.map((flake, index) => (
        <span
          key={index}
          className="holiday-snow"
          style={{
            left: `${flake.left}%`,
            width: `${flake.size}px`,
            height: `${flake.size}px`,
            opacity: flake.opacity,
            animationDelay: `${flake.delay}s`,
            animationDuration: `${flake.duration}s`,
          }}
        />
      ))}
    </div>
  );
}
