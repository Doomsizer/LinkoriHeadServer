"use client";

import { useMemo, useRef, useState } from "react";
import type { PublicServerStats } from "@/lib/api";

type CountryMeta = {
  code: string;
  country: string;
  city: string;
  lat: number;
  lon: number;
};

type LocationRow = {
  code: string;
  country: string;
  city: string;
  lat: number | null;
  lon: number | null;
  servers: number | null;
  configs: number | null;
  latency: number | null;
};

const MAP_TOP = 83;
const MAP_BOTTOM = -58;
const LATENCY_RANGE = "180–220";

const COUNTRY_META: CountryMeta[] = [
  { code: "NL", country: "Нидерланды", city: "Амстердам", lat: 52.3676, lon: 4.9041 },
  { code: "DE", country: "Германия", city: "Франкфурт-на-Майне", lat: 50.1109, lon: 8.6821 },
  { code: "FI", country: "Финляндия", city: "Хельсинки", lat: 60.1699, lon: 24.9384 },
  { code: "SE", country: "Швеция", city: "Стокгольм", lat: 59.3293, lon: 18.0686 },
  { code: "LV", country: "Латвия", city: "Рига", lat: 56.9496, lon: 24.1052 },
  { code: "BE", country: "Бельгия", city: "Брюссель", lat: 50.8503, lon: 4.3517 },
  { code: "CA", country: "Канада", city: "Торонто", lat: 43.6532, lon: -79.3832 },
  { code: "CH", country: "Швейцария", city: "Цюрих", lat: 47.3769, lon: 8.5417 },
  { code: "CZ", country: "Чехия", city: "Прага", lat: 50.0755, lon: 14.4378 },
  { code: "DK", country: "Дания", city: "Копенгаген", lat: 55.6761, lon: 12.5683 },
  { code: "EE", country: "Эстония", city: "Таллин", lat: 59.437, lon: 24.7536 },
  { code: "FR", country: "Франция", city: "Париж", lat: 48.8566, lon: 2.3522 },
  { code: "IT", country: "Италия", city: "Милан", lat: 45.4642, lon: 9.19 },
  { code: "LT", country: "Литва", city: "Вильнюс", lat: 54.6872, lon: 25.2797 },
  { code: "MD", country: "Молдова", city: "Кишинев", lat: 47.0105, lon: 28.8638 },
  { code: "NO", country: "Норвегия", city: "Осло", lat: 59.9139, lon: 10.7522 },
];

const META_BY_CODE = new Map(COUNTRY_META.map((item) => [item.code, item]));

function flagEmoji(code: string): string {
  if (!/^[A-Z]{2}$/.test(code)) return "🌐";
  return String.fromCodePoint(
    ...code.split("").map((char) => 0x1f1e6 + char.charCodeAt(0) - 65),
  );
}

function project(lat: number, lon: number) {
  return {
    left: ((lon + 180) / 360) * 100,
    top: ((MAP_TOP - lat) / (MAP_TOP - MAP_BOTTOM)) * 100,
  };
}

function formatCoord(value: number, axis: "lat" | "lon"): string {
  const direction = axis === "lat" ? (value >= 0 ? "N" : "S") : value >= 0 ? "E" : "W";
  return `${Math.abs(value).toFixed(2)}° ${direction}`;
}

function latencyValue(latency: number | null): string {
  return latency === null ? `~${LATENCY_RANGE}` : `${latency}`;
}

function listLatency(latency: number | null): string {
  return latency === null ? "—" : `${latency}`;
}

const MAP_ZOOM = 2.1;

export function ServerMap({ stats }: { stats: PublicServerStats | null }) {
  const [activeCode, setActiveCode] = useState("NL");
  const [isZoomed, setIsZoomed] = useState(false);
  const mapRef = useRef<HTMLDivElement | null>(null);

  const rows = useMemo<LocationRow[]>(() => {
    const apiByCode = new Map(
      (stats?.locations ?? []).map((item) => [item.country_code.toUpperCase(), item]),
    );

    if (apiByCode.size === 0) {
      return COUNTRY_META.map((item) => ({
        ...item,
        servers: null,
        configs: null,
        latency: null,
      }));
    }

    const result: LocationRow[] = [];
    const seen = new Set<string>();

    // Наши страны идут в привычном порядке приоритета.
    for (const meta of COUNTRY_META) {
      const api = apiByCode.get(meta.code);
      if (!api) continue;
      result.push({
        ...meta,
        servers: api.servers,
        configs: api.configs,
        latency: api.latency_ms,
      });
      seen.add(meta.code);
    }

    // Если на карте появилась новая страна, показываем ее хотя бы в списке.
    for (const [code, api] of Array.from(apiByCode.entries())) {
      if (seen.has(code)) continue;
      result.push({
        code,
        country: META_BY_CODE.get(code)?.country ?? code,
        city: "",
        lat: META_BY_CODE.get(code)?.lat ?? null,
        lon: META_BY_CODE.get(code)?.lon ?? null,
        servers: api.servers,
        configs: api.configs,
        latency: api.latency_ms,
      });
    }

    return result;
  }, [stats]);

  const active = rows.find((item) => item.code === activeCode) ?? rows[0];
  if (!active) return null;

  const activePoint =
    active.lat !== null && active.lon !== null ? project(active.lat, active.lon) : null;

  const mapLocations = rows.filter(
    (item): item is LocationRow & { lat: number; lon: number } =>
      item.lat !== null && item.lon !== null,
  );

  const zoomOffset =
    activePoint && isZoomed
      ? {
          x: Math.min(0, Math.max(100 - MAP_ZOOM * 100, 50 - activePoint.left * MAP_ZOOM)),
          y: Math.min(0, Math.max(100 - MAP_ZOOM * 100, 50 - activePoint.top * MAP_ZOOM)),
        }
      : { x: 0, y: 0 };

  function selectLocation(code: string, scrollToMap = false) {
    setActiveCode(code);
    setIsZoomed(true);

    if (
      scrollToMap &&
      typeof window !== "undefined" &&
      window.matchMedia("(max-width: 1023px)").matches
    ) {
      requestAnimationFrame(() => {
        mapRef.current?.scrollIntoView({ behavior: "smooth", block: "center" });
      });
    }
  }

  return (
    <section id="servers" className="mx-auto max-w-6xl px-4 py-16">
      <div className="flex flex-col gap-6 sm:flex-row sm:items-end sm:justify-between">
        <div className="max-w-2xl">
          <h2 className="text-2xl font-bold text-[#efeaff] sm:text-3xl">
            Серверы Linkori VPN на карте
          </h2>
          <p className="mt-3 text-sm leading-relaxed text-[#9e96cc]">
            Более 50 серверов в 15 странах. Выберите точку на карте или в списке — карта
            приблизится к выбранной локации.
          </p>
        </div>

        <dl className="flex shrink-0 items-center gap-6">
          <div>
            <dd className="font-mono text-2xl font-semibold leading-none text-[#efeaff]">50+</dd>
            <dt className="mt-1.5 text-[11px] text-[#7e75ad]">серверов</dt>
          </div>
          <div className="h-9 w-px bg-[#8b5cf6]/25" />
          <div>
            <dd className="font-mono text-2xl font-semibold leading-none text-[#efeaff]">15</dd>
            <dt className="mt-1.5 text-[11px] text-[#7e75ad]">стран</dt>
          </div>
        </dl>
      </div>

      <div className="mt-9 overflow-hidden rounded-[24px] border border-[#8b5cf6]/25 bg-[#0d0720]">
        <div
          ref={mapRef}
          className="relative h-[240px] w-full overflow-hidden sm:h-[300px] lg:h-[360px]"
          style={{ clipPath: "inset(0)" }}
        >
          <div
            className="atlas-map-layer absolute inset-0"
            style={{
              transform: `translate(${zoomOffset.x}%, ${zoomOffset.y}%) scale(${
                isZoomed ? MAP_ZOOM : 1
              })`,
              transformOrigin: "0 0",
            }}
          >
            <img
              src="/world-dots.svg"
              alt="Карта мира с локациями серверов Linkori VPN"
              className="atlas-dots absolute inset-0 h-full w-full select-none"
              draggable={false}
            />
            <div className="atlas-grid absolute inset-0" />

            {activePoint && (
              <>
                <span
                  className="atlas-crosshair-v absolute bottom-0 top-0 w-px"
                  style={{ left: `${activePoint.left}%` }}
                />
                <span
                  className="atlas-crosshair-h absolute left-0 right-0 h-px"
                  style={{ top: `${activePoint.top}%` }}
                />
              </>
            )}

            {mapLocations.map((item) => {
              const point = project(item.lat, item.lon);
              const isActive = item.code === active.code;
              const size = 7 + Math.min(item.servers ?? 1, 10) * 0.55;

              return (
                <button
                  key={item.code}
                  type="button"
                  aria-label={`${item.country}, ${item.city || "локация сети"}: ${
                    item.servers ?? "нет данных"
                  } серверов`}
                  aria-pressed={isActive}
                  onClick={() => selectLocation(item.code)}
                  className="group absolute z-10 -translate-x-1/2 -translate-y-1/2 rounded-full outline-none focus-visible:ring-2 focus-visible:ring-[#f472b6]"
                  style={{ left: `${point.left}%`, top: `${point.top}%` }}
                >
                  <span
                    className={`atlas-node block ${isActive ? "atlas-node-active" : ""}`}
                    style={{ width: size, height: size }}
                  />
                </button>
              );
            })}
          </div>

          <div className="pointer-events-none absolute left-4 top-4 flex items-center gap-2 rounded-full border border-[#8b5cf6]/25 bg-[#0d0720]/80 px-2.5 py-1 text-[10px] text-[#9e96cc] backdrop-blur-sm">
            <span
              className={`h-1.5 w-1.5 rounded-full ${
                stats?.has_latency ? "bg-[#7ae9eb]" : "bg-[#f472b6]"
              }`}
            />
            {stats?.has_latency ? "по замерам" : "ориентировочно"}
          </div>

          {isZoomed && (
            <button
              type="button"
              onClick={() => setIsZoomed(false)}
              className="absolute right-4 top-4 z-20 rounded-full border border-[#8b5cf6]/30 bg-[#0d0720]/85 px-3 py-1 text-[10px] font-semibold text-[#d8d0ff] backdrop-blur-sm transition hover:border-[#7ae9eb]/45 hover:text-[#efeaff]"
            >
              Вся карта
            </button>
          )}

          <div className="pointer-events-none absolute bottom-4 left-4 flex flex-wrap items-center gap-x-4 gap-y-1 text-[10px] text-[#7e75ad]">
            <span className="flex items-center gap-1.5">
              <span className="h-1.5 w-1.5 rotate-45 bg-[#7ae9eb]" />
              локация
            </span>
            <span className="flex items-center gap-1.5">
              <span className="h-1.5 w-1.5 rotate-45 bg-[#f472b6]" />
              выбрано
            </span>
          </div>
        </div>

        <div className="grid border-t border-[#8b5cf6]/20 lg:grid-cols-[300px_1fr]">
          <div
            aria-live="polite"
            className="border-b border-[#8b5cf6]/20 p-5 lg:border-b-0 lg:border-r"
          >
            <div className="flex items-start justify-between gap-4">
              <div>
                <div className="flex items-center gap-2 text-[11px] text-[#7e75ad]">
                  <span>{flagEmoji(active.code)}</span>
                  <span className="font-mono tracking-[0.12em]">{active.code}</span>
                </div>
                <h3 className="mt-2 text-2xl font-bold leading-tight text-[#efeaff]">
                  {active.country}
                </h3>
                <div className="mt-1 text-sm text-[#9e96cc]">{active.city || "Локация сети"}</div>
              </div>

              <div className="shrink-0 text-right font-mono text-[10px] leading-relaxed text-[#7e75ad]">
                {active.lat !== null && active.lon !== null ? (
                  <>
                    {formatCoord(active.lat, "lat")}
                    <br />
                    {formatCoord(active.lon, "lon")}
                  </>
                ) : (
                  "координаты —"
                )}
              </div>
            </div>

            <dl className="mt-4 grid grid-cols-3 gap-2">
              <div>
                <dt className="text-[11px] text-[#7e75ad]">Серверы</dt>
                <dd className="mt-1 font-mono text-lg font-semibold text-[#efeaff]">
                  {active.servers ?? "—"}
                </dd>
              </div>
              <div>
                <dt className="text-[11px] text-[#7e75ad]">Конфигурации</dt>
                <dd className="mt-1 font-mono text-lg font-semibold text-[#efeaff]">
                  {active.configs ?? "—"}
                </dd>
              </div>
              <div>
                <dt className="text-[11px] text-[#7e75ad]">Задержка</dt>
                <dd className="mt-1 font-mono text-lg font-semibold text-[#7ae9eb]">
                  {latencyValue(active.latency)}
                </dd>
              </div>
            </dl>
            <div className="mt-1 text-[10px] text-[#7e75ad]">
              {active.latency === null ? "ориентировочно" : "по замерам, мс"}
            </div>
          </div>

          <div className="p-5">
            <div className="flex items-center justify-between border-b border-[#8b5cf6]/20 pb-2 text-[11px] text-[#7e75ad]">
              <span>Локации</span>
              <span>мс</span>
            </div>

            <div className="mt-1.5 grid grid-cols-2 gap-x-6 sm:grid-cols-3 xl:grid-cols-4">
              {rows.map((item) => {
                const isActive = item.code === active.code;
                return (
                  <button
                    key={item.code}
                    type="button"
                    onClick={() => selectLocation(item.code, true)}
                    aria-pressed={isActive}
                    className={`flex items-center justify-between gap-2 border-b border-[#8b5cf6]/10 py-1.5 text-left text-[11px] transition ${
                      isActive ? "text-[#efeaff]" : "text-[#9e96cc] hover:text-[#efeaff]"
                    }`}
                  >
                    <span className="flex min-w-0 items-center gap-1.5">
                      <span
                        className={`h-1 w-1 shrink-0 rotate-45 ${
                          isActive ? "bg-[#f472b6]" : "bg-[#7ae9eb]/70"
                        }`}
                      />
                      <span className="truncate">{item.country}</span>
                    </span>
                    <span className="shrink-0 font-mono tabular-nums text-[#7e75ad]">
                      {listLatency(item.latency)}
                    </span>
                  </button>
                );
              })}
            </div>

          </div>
        </div>
      </div>
    </section>
  );
}
