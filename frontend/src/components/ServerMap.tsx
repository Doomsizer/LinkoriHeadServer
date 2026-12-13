"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import type { PublicServerStats } from "@/lib/api";
import { WORLD_DOTS } from "@/lib/worldDots";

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
const MAP_VIEWBOX_WIDTH = 1100;
const MAP_VIEWBOX_HEIGHT = 500;
const MAP_ASPECT = MAP_VIEWBOX_WIDTH / MAP_VIEWBOX_HEIGHT;
const MAX_SNAP_DISTANCE = 24;

// Канада и США находятся рядом, поэтому на карте разводим их по соседним точкам суши.
const MARKER_DOT_OVERRIDES: Record<string, readonly [number, number]> = {
  CA: [300, 130],
  US: [310, 160],
};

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
  { code: "PL", country: "Польша", city: "Варшава", lat: 52.2297, lon: 21.0122 },
  { code: "GB", country: "Великобритания", city: "Лондон", lat: 51.5074, lon: -0.1278 },
  { code: "US", country: "США", city: "Нью-Йорк", lat: 40.7128, lon: -74.006 },
  { code: "AT", country: "Австрия", city: "Вена", lat: 48.2082, lon: 16.3738 },
  { code: "ES", country: "Испания", city: "Мадрид", lat: 40.4168, lon: -3.7038 },
  { code: "IE", country: "Ирландия", city: "Дублин", lat: 53.3498, lon: -6.2603 },
  { code: "RO", country: "Румыния", city: "Бухарест", lat: 44.4268, lon: 26.1025 },
  { code: "HU", country: "Венгрия", city: "Будапешт", lat: 47.4979, lon: 19.0402 },
  { code: "SK", country: "Словакия", city: "Братислава", lat: 48.1486, lon: 17.1077 },
  { code: "BG", country: "Болгария", city: "София", lat: 42.6977, lon: 23.3219 },
  { code: "LU", country: "Люксембург", city: "Люксембург", lat: 49.6116, lon: 6.1319 },
  { code: "PT", country: "Португалия", city: "Лиссабон", lat: 38.7223, lon: -9.1393 },
  { code: "GR", country: "Греция", city: "Афины", lat: 37.9838, lon: 23.7275 },
  { code: "IS", country: "Исландия", city: "Рейкьявик", lat: 64.1466, lon: -21.9426 },
  { code: "TR", country: "Турция", city: "Стамбул", lat: 41.0082, lon: 28.9784 },
  { code: "JP", country: "Япония", city: "Токио", lat: 35.6762, lon: 139.6503 },
  { code: "SG", country: "Сингапур", city: "Сингапур", lat: 1.3521, lon: 103.8198 },
  { code: "HK", country: "Гонконг", city: "Гонконг", lat: 22.3193, lon: 114.1694 },
  { code: "KR", country: "Корея", city: "Сеул", lat: 37.5665, lon: 126.978 },
  { code: "AU", country: "Австралия", city: "Сидней", lat: -33.8688, lon: 151.2093 },
  { code: "BR", country: "Бразилия", city: "Сан-Паулу", lat: -23.5505, lon: -46.6333 },
  { code: "AR", country: "Аргентина", city: "Буэнос-Айрес", lat: -34.6037, lon: -58.3816 },
  { code: "KZ", country: "Казахстан", city: "Алматы", lat: 43.222, lon: 76.8512 },
  { code: "UA", country: "Украина", city: "Киев", lat: 50.4501, lon: 30.5234 },
  { code: "RS", country: "Сербия", city: "Белград", lat: 44.7866, lon: 20.4489 },
  { code: "HR", country: "Хорватия", city: "Загреб", lat: 45.815, lon: 15.9819 },
  { code: "SI", country: "Словения", city: "Любляна", lat: 46.0569, lon: 14.5058 },
  { code: "RU", country: "Россия", city: "Москва", lat: 55.7558, lon: 37.6173 },
  { code: "BY", country: "Беларусь", city: "Минск", lat: 53.9006, lon: 27.559 },
  { code: "AM", country: "Армения", city: "Ереван", lat: 40.1792, lon: 44.4991 },
  { code: "GE", country: "Грузия", city: "Тбилиси", lat: 41.7151, lon: 44.8271 },
  { code: "AZ", country: "Азербайджан", city: "Баку", lat: 40.4093, lon: 49.8671 },
  { code: "UZ", country: "Узбекистан", city: "Ташкент", lat: 41.2995, lon: 69.2401 },
  { code: "KG", country: "Киргизия", city: "Бишкек", lat: 42.8746, lon: 74.5698 },
  { code: "AE", country: "ОАЭ", city: "Дубай", lat: 25.2048, lon: 55.2708 },
  { code: "IN", country: "Индия", city: "Мумбаи", lat: 19.076, lon: 72.8777 },
  { code: "ID", country: "Индонезия", city: "Джакарта", lat: -6.2088, lon: 106.8456 },
  { code: "MY", country: "Малайзия", city: "Куала-Лумпур", lat: 3.139, lon: 101.6869 },
  { code: "TH", country: "Таиланд", city: "Бангкок", lat: 13.7563, lon: 100.5018 },
  { code: "VN", country: "Вьетнам", city: "Ханой", lat: 21.0278, lon: 105.8342 },
  { code: "PH", country: "Филиппины", city: "Манила", lat: 14.5995, lon: 120.9842 },
  { code: "TW", country: "Тайвань", city: "Тайбэй", lat: 25.033, lon: 121.5654 },
  { code: "NZ", country: "Новая Зеландия", city: "Окленд", lat: -36.8485, lon: 174.7633 },
  { code: "MX", country: "Мексика", city: "Мехико", lat: 19.4326, lon: -99.1332 },
  { code: "CL", country: "Чили", city: "Сантьяго", lat: -33.4489, lon: -70.6693 },
  { code: "CO", country: "Колумбия", city: "Богота", lat: 4.711, lon: -74.0721 },
  { code: "PE", country: "Перу", city: "Лима", lat: -12.0464, lon: -77.0428 },
  { code: "ZA", country: "ЮАР", city: "Йоханнесбург", lat: -26.2041, lon: 28.0473 },
  { code: "IL", country: "Израиль", city: "Тель-Авив", lat: 32.0853, lon: 34.7818 },
  { code: "SA", country: "Саудовская Аравия", city: "Эр-Рияд", lat: 24.7136, lon: 46.6753 },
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

function dotToPercent(x: number, y: number) {
  return {
    left: (x / MAP_VIEWBOX_WIDTH) * 100,
    top: (y / MAP_VIEWBOX_HEIGHT) * 100,
  };
}

function snapToLand(point: { left: number; top: number }) {
  const x = (point.left / 100) * MAP_VIEWBOX_WIDTH;
  const y = (point.top / 100) * MAP_VIEWBOX_HEIGHT;
  let bestX = x;
  let bestY = y;
  let bestDistance = Number.POSITIVE_INFINITY;

  for (const [dotX, dotY] of WORLD_DOTS) {
    const distance = (dotX - x) ** 2 + (dotY - y) ** 2;
    if (distance < bestDistance) {
      bestDistance = distance;
      bestX = dotX;
      bestY = dotY;
    }
  }

  if (bestDistance > MAX_SNAP_DISTANCE ** 2) return point;
  return dotToPercent(bestX, bestY);
}

function markerPoint(lat: number, lon: number, code: string) {
  const override = MARKER_DOT_OVERRIDES[code];
  if (override) return dotToPercent(override[0], override[1]);
  return snapToLand(project(lat, lon));
}

function fitMapPoint(
  point: { left: number; top: number },
  width: number,
  height: number,
) {
  if (width <= 0 || height <= 0) return point;

  const containerAspect = width / height;
  let contentWidth = width;
  let contentHeight = height;
  let offsetX = 0;
  let offsetY = 0;

  if (containerAspect > MAP_ASPECT) {
    contentHeight = height;
    contentWidth = height * MAP_ASPECT;
    offsetX = (width - contentWidth) / 2;
  } else {
    contentWidth = width;
    contentHeight = width / MAP_ASPECT;
    offsetY = (height - contentHeight) / 2;
  }

  return {
    left: ((offsetX + (point.left / 100) * contentWidth) / width) * 100,
    top: ((offsetY + (point.top / 100) * contentHeight) / height) * 100,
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

function countriesLabel(count: number): string {
  const mod10 = count % 10;
  const mod100 = count % 100;
  if (mod10 === 1 && mod100 !== 11) return "стране";
  return "странах";
}

const MAP_ZOOM = 2.1;

export function ServerMap({ stats }: { stats: PublicServerStats | null }) {
  const [activeCode, setActiveCode] = useState("NL");
  const [isZoomed, setIsZoomed] = useState(false);
  const [liveStats, setLiveStats] = useState<PublicServerStats | null>(null);
  const [mapSize, setMapSize] = useState({ width: 0, height: 0 });
  const mapRef = useRef<HTMLDivElement | null>(null);

  // Страховка от устаревшей статической страницы: карта всегда добирает свежие данные.
  useEffect(() => {
    let active = true;

    fetch("/api/nodes/", { cache: "no-store" })
      .then((response) => (response.ok ? response.json() : null))
      .then((data: PublicServerStats | null) => {
        if (active && data && Array.isArray(data.locations)) {
          setLiveStats(data);
        }
      })
      .catch(() => {
        // Оставляем серверный снимок, если публичный API недоступен.
      });

    return () => {
      active = false;
    };
  }, []);

  const statsData = liveStats ?? stats;

  useEffect(() => {
    const element = mapRef.current;
    if (!element) return;

    const updateSize = () => {
      setMapSize({
        width: element.clientWidth,
        height: element.clientHeight,
      });
    };

    updateSize();
    const observer = new ResizeObserver(updateSize);
    observer.observe(element);
    window.addEventListener("resize", updateSize);

    return () => {
      observer.disconnect();
      window.removeEventListener("resize", updateSize);
    };
  }, [statsData]);

  const rows = useMemo<LocationRow[]>(() => {
    const apiByCode = new Map(
      (statsData?.locations ?? []).map((item) => [item.country_code.toUpperCase(), item]),
    );

    if (apiByCode.size === 0) {
      // Пока API не ответил, показываем только базовый набор, а не весь словарь.
      return COUNTRY_META.slice(0, 15).map((item) => ({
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
      const apiName =
        api.country_name && api.country_name.toUpperCase() !== meta.code
          ? api.country_name
          : "";
      result.push({
        ...meta,
        country: apiName || meta.country,
        lat: api.lat ?? meta.lat,
        lon: api.lon ?? meta.lon,
        servers: api.servers,
        configs: api.configs,
        latency: api.latency_ms,
      });
      seen.add(meta.code);
    }

    // Если на карте появилась новая страна, показываем ее хотя бы в списке.
    for (const [code, api] of Array.from(apiByCode.entries())) {
      if (seen.has(code)) continue;
      const apiName =
        api.country_name && api.country_name.toUpperCase() !== code
          ? api.country_name
          : "";
      result.push({
        code,
        country: apiName || META_BY_CODE.get(code)?.country || code,
        city: "",
        lat: api.lat ?? META_BY_CODE.get(code)?.lat ?? null,
        lon: api.lon ?? META_BY_CODE.get(code)?.lon ?? null,
        servers: api.servers,
        configs: api.configs,
        latency: api.latency_ms,
      });
    }

    return result;
  }, [statsData]);

  const active = rows.find((item) => item.code === activeCode) ?? rows[0];
  if (!active) return null;

  const locationsCount =
    statsData?.total_locations && statsData.total_locations > 0
      ? statsData.total_locations
      : 15;

  const activePoint =
    active.lat !== null && active.lon !== null
      ? fitMapPoint(
          markerPoint(active.lat, active.lon, active.code),
          mapSize.width,
          mapSize.height,
        )
      : null;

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
            Более 50 серверов в {locationsCount} {countriesLabel(locationsCount)}. Выберите
            точку на карте или в списке — карта приблизится к выбранной локации.
          </p>
        </div>

        <dl className="flex shrink-0 items-center gap-6">
          <div>
            <dd className="font-mono text-2xl font-semibold leading-none text-[#efeaff]">50+</dd>
            <dt className="mt-1.5 text-[11px] text-[#7e75ad]">серверов</dt>
          </div>
          <div className="h-9 w-px bg-[#8b5cf6]/25" />
          <div>
            <dd className="font-mono text-2xl font-semibold leading-none text-[#efeaff]">
              {locationsCount}
            </dd>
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
              const point = fitMapPoint(
                markerPoint(item.lat, item.lon, item.code),
                mapSize.width,
                mapSize.height,
              );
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
                statsData?.has_latency ? "bg-[#7ae9eb]" : "bg-[#f472b6]"
              }`}
            />
            {statsData?.has_latency ? "по замерам" : "ориентировочно"}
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
