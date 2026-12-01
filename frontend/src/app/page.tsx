import type { Metadata } from "next";
import Image from "next/image";
import Link from "next/link";
import { PricingSection } from "@/components/PricingSection";
import { ServerMap } from "@/components/ServerMap";
import { fetchPublicPlans, fetchPublicServerStats, type PublicPlan } from "@/lib/api";

export const revalidate = 300;

export const metadata: Metadata = {
  title: "Linkori VPN — купить VPN-ключ в Telegram",
  description:
    "VPN-сервис Linkori: персональный VPN-ключ из Telegram-бота @linkoribot, до 10 устройств, безлимитный трафик и 15+ стран. Оплата СБП и криптовалютой.",
  alternates: { canonical: "/" },
};

const FEATURES = [
  {
    title: "Шифрование в открытых сетях",
    text: "Защита передаваемых данных в публичных Wi-Fi сетях кафе, отелей и аэропортов.",
  },
  {
    title: "Низкий пинг и высокая стабильность",
    text: "Выделенные каналы и прямые маршруты для онлайн-игр, созвонов и повседневных задач.",
  },
  {
    title: "Современные протоколы",
    text: "VPN-протоколы VLESS, TLS/CDN-маршрутизация и Hysteria 2 для высокой скорости на любом типе сети.",
  },
  {
    title: "До 10 устройств одновременно",
    text: "Подключайте смартфоны, ноутбуки и домашние ПК по одной персональной ссылке.",
  },
];

const HOW_STEPS = [
  {
    title: "Откройте @linkoribot",
    text: "Выберите тариф в Telegram или на сайте: доступ один и тот же, ключ привязывается к вашему аккаунту.",
  },
  {
    title: "Укажите email",
    text: "Он нужен для чека и входа в личный кабинет. Пароль не требуется.",
  },
  {
    title: "Оплатите доступ",
    text: "СБП или криптовалюта. Комиссия платежного шлюза показывается до подтверждения оплаты.",
  },
  {
    title: "Получите VPN-ключ",
    text: "Это персональная ссылка подписки. Вставьте ее в Happ, v2RayTun, INCY или PrizrakBox.",
  },
];

const FAQS = [
  {
    q: "Где купить VPN-ключ в Telegram?",
    a: "В боте @linkoribot: выберите тариф, укажите email и оплатите заказ. VPN-ключ — это персональная ссылка подписки, которая выдается после оплаты.",
  },
  {
    q: "Сколько стоит VPN-ключ Linkori?",
    a: "От 150 ₽ за месяц: 150 ₽ за 1 месяц, 390 ₽ за 3 месяца и 1200 ₽ за 12 месяцев. Актуальные цены — в разделе тарифов и в боте @linkoribot.",
  },
  {
    q: "На скольких устройствах работает один VPN-ключ?",
    a: "До 10 устройств одновременно на iOS, Android, Windows, macOS и Linux. Один ключ покрывает смартфоны, ноутбуки и домашние ПК.",
  },
  {
    q: "Как подключить VPN-ключ на iPhone, Android, Windows или macOS?",
    a: "Скопируйте персональную ссылку подписки из бота или кабинета и вставьте ее в приложение Happ, v2RayTun, INCY или PrizrakBox. Приложение само загрузит серверы.",
  },
  {
    q: "Можно ли оплатить VPN-ключ криптовалютой?",
    a: "Да, обычные тарифы можно оплатить СБП или криптовалютой. Пробный период доступен только по СБП.",
  },
  {
    q: "Чем VPN-ключ в Telegram отличается от подписки на сайте?",
    a: "Ничем: это один и тот же доступ. Ключ — персональная ссылка подписки, привязанная к аккаунту Linkori, а купить и продлить его можно и на сайте, и в боте.",
  },
];

function buildPageJsonLd(plans: PublicPlan[]) {
  const offers = plans
    .filter((plan) => !plan.is_trial)
    .map((plan) => ({
      "@type": "Offer",
      name: plan.name,
      price: plan.price_kopeks / 100,
      priceCurrency: "RUB",
      url: "https://linkori.org/#pricing",
      availability: "https://schema.org/InStock",
    }));

  return {
    "@context": "https://schema.org",
    "@graph": [
      {
        "@type": "WebApplication",
        "@id": "https://linkori.org/#app",
        name: "Linkori VPN",
        alternateName: ["Linkori proxy"],
        url: "https://linkori.org",
        applicationCategory: "VPN",
        operatingSystem: ["iOS", "Android", "Windows", "macOS", "Linux"],
        description:
          "VPN-сервис Linkori для приватного подключения и шифрования трафика: защита в публичных Wi-Fi сетях и VPN-ключ из Telegram-бота.",
        featureList: [
          "Шифрование трафика",
          "VPN-ключ из Telegram-бота @linkoribot",
          "До 10 устройств по одной ссылке",
          "Безлимитный трафик",
          "Более 50 серверов в более чем 15 странах",
          "VLESS, Hysteria 2 и TLS/CDN-маршрутизация",
          "Поддержка iOS, Android, Windows, macOS и Linux",
        ],
        offers,
      },
      {
        "@type": "Service",
        "@id": "https://linkori.org/#service",
        name: "Linkori VPN",
        serviceType: "VPN-подписка",
        provider: { "@id": "https://linkori.org/#organization" },
        availableChannel: {
          "@type": "ServiceChannel",
          serviceUrl: "https://t.me/linkoribot",
          availableLanguage: "ru",
        },
        offers,
      },
      {
        "@type": "FAQPage",
        "@id": "https://linkori.org/#faq",
        mainEntity: FAQS.map((item) => ({
          "@type": "Question",
          name: item.q,
          acceptedAnswer: { "@type": "Answer", text: item.a },
        })),
      },
    ],
  };
}

export default async function HomePage() {
  const plans = await fetchPublicPlans();
  const serverStats = await fetchPublicServerStats();

  return (
    <>
      <script
        type="application/ld+json"
        dangerouslySetInnerHTML={{
          __html: JSON.stringify(buildPageJsonLd(plans)).replace(/</g, "\\u003c"),
        }}
      />

      <section className="border-b border-[#8b5cf6]/20">
        <div className="mx-auto grid max-w-6xl items-center gap-10 px-4 py-14 lg:grid-cols-[1fr_340px] lg:py-20">
          <div>
            <h1 className="text-4xl font-extrabold tracking-tight text-[#efeaff] sm:text-5xl">
              Linkori VPN — приватное подключение и VPN-ключ в Telegram
            </h1>
            <p className="mt-5 max-w-2xl text-base leading-relaxed text-[#9e96cc] sm:text-lg">
              Шифрование соединения, низкий пинг и стабильное подключение на iOS, Android,
              Windows и macOS. Более 50 серверов в 15+ странах, до 10 устройств по одной
              ссылке.
            </p>
            <div className="mt-8 flex flex-wrap items-center gap-3.5">
              <Link
                href="/#pricing"
                className="rounded-[14px] bg-[#7ae9eb] px-6 py-3.5 text-sm font-bold text-[#120b28] shadow-[0_0_26px_-6px_rgba(122,233,235,0.6)] transition hover:bg-[#9ef1f3]"
              >
                Выбрать тариф
              </Link>
              <a
                href="https://t.me/linkoribot"
                target="_blank"
                rel="noreferrer"
                className="rounded-[14px] border border-[#7ae9eb]/35 bg-[#7ae9eb]/10 px-6 py-3.5 text-sm font-semibold text-[#7ae9eb] transition hover:bg-[#7ae9eb]/20 hover:shadow-[0_0_22px_-6px_rgba(122,233,235,0.45)]"
              >
                Открыть бота @linkoribot
              </a>
              <Link
                href="/vpn-key"
                className="rounded-[14px] border border-[#8b5cf6]/30 bg-[#160e31] px-6 py-3.5 text-sm font-medium text-[#d8d0ff] transition hover:border-[#f472b6]/50 hover:text-[#fbcfe8]"
              >
                Как купить VPN-ключ
              </Link>
            </div>
          </div>

          <div className="relative mx-auto flex w-full max-w-[300px] items-center justify-center lg:max-w-[340px]">
            <div
              className="pointer-events-none absolute inset-0 rounded-full blur-3xl"
              style={{
                background:
                  "radial-gradient(circle at 48% 42%, rgba(244, 114, 182, 0.28) 0%, rgba(122, 233, 235, 0.24) 48%, rgba(18, 11, 40, 0) 76%)",
              }}
            />
            <div
              className="relative -rotate-2 overflow-hidden rounded-[28px] border border-[#7ae9eb]/20 p-2 transition-transform duration-500 hover:rotate-0"
              style={{
                background:
                  "radial-gradient(circle at 50% 45%, rgba(34, 21, 72, 0.72) 0%, rgba(14, 8, 34, 0.96) 82%)",
                boxShadow:
                  "0 26px 60px -14px rgba(5, 2, 18, 0.95), 0 0 38px -14px rgba(122, 233, 235, 0.35), inset 0 0 36px rgba(10, 5, 26, 0.92)",
              }}
            >
              <Image
                src="/linkori-mascot.png"
                alt="Маскот Linkori VPN"
                width={700}
                height={1139}
                priority
                sizes="(min-width: 1024px) 340px, 300px"
                className="relative z-10 h-auto w-full object-contain"
                style={{
                  maskImage:
                    "radial-gradient(ellipse 90% 90% at 50% 46%, #000 62%, transparent 100%)",
                  WebkitMaskImage:
                    "radial-gradient(ellipse 90% 90% at 50% 46%, #000 62%, transparent 100%)",
                  filter: "drop-shadow(0 0 22px rgba(122, 233, 235, 0.22))",
                }}
              />
            </div>
          </div>
        </div>
      </section>

      <section id="features" className="mx-auto max-w-6xl px-4 py-14">
        <h2 className="text-2xl font-bold text-[#efeaff] sm:text-3xl">Преимущества</h2>
        <div className="mt-8 grid gap-5 sm:grid-cols-2">
          {FEATURES.map((item) => (
            <div
              key={item.title}
              className="rounded-[22px] border border-[#8b5cf6]/25 bg-[#160e31]/95 p-6 shadow-[0_18px_40px_-14px_rgba(6,3,20,0.85)] transition hover:border-[#7ae9eb]/35"
            >
              <h3 className="text-lg font-semibold text-[#efeaff]">{item.title}</h3>
              <p className="mt-2 text-sm leading-relaxed text-[#9e96cc]">{item.text}</p>
            </div>
          ))}
        </div>
      </section>

      <section id="how" className="mx-auto max-w-6xl px-4 py-14">
        <div className="grid gap-8 lg:grid-cols-[0.85fr_1.15fr] lg:gap-12">
          <div>
            <h2 className="text-2xl font-bold text-[#efeaff] sm:text-3xl">
              VPN-ключ в Telegram за четыре шага
            </h2>
            <p className="mt-3 max-w-xl text-sm leading-relaxed text-[#9e96cc]">
              Один и тот же доступ можно купить на сайте или в боте @linkoribot. VPN-ключ —
              это персональная ссылка подписки: ее не нужно настраивать вручную, достаточно
              вставить в приложение.
            </p>
            <Link
              href="/vpn-key"
              className="mt-5 inline-flex text-sm font-semibold text-[#7ae9eb] underline-offset-4 hover:underline"
            >
              Подробная инструкция по VPN-ключу
            </Link>
          </div>

          <ol className="space-y-5">
            {HOW_STEPS.map((step, index) => (
              <li key={step.title} className="grid grid-cols-[2rem_1fr] gap-3">
                <span className="pt-0.5 font-mono text-xs text-[#f472b6]">
                  0{index + 1}
                </span>
                <div className="border-l border-[#8b5cf6]/25 pl-4">
                  <h3 className="text-base font-semibold text-[#efeaff]">{step.title}</h3>
                  <p className="mt-1 text-sm leading-relaxed text-[#9e96cc]">{step.text}</p>
                </div>
              </li>
            ))}
          </ol>
        </div>
      </section>

      <PricingSection plans={plans} />

      <ServerMap stats={serverStats} />

      <section id="faq" className="mx-auto max-w-4xl px-4 py-14">
        <h2 className="text-center text-2xl font-bold text-[#efeaff] sm:text-3xl">
          Частые вопросы
        </h2>
        <div className="mt-8 space-y-4">
          {FAQS.map((item) => (
            <div
              key={item.q}
              className="rounded-[22px] border border-[#8b5cf6]/25 bg-[#160e31]/95 p-5 shadow-[0_14px_32px_-12px_rgba(6,3,20,0.8)]"
            >
              <h3 className="text-base font-semibold text-[#efeaff]">{item.q}</h3>
              <p className="mt-2 text-sm leading-relaxed text-[#9e96cc]">{item.a}</p>
            </div>
          ))}
        </div>
      </section>

      <section className="mx-auto max-w-4xl px-4 pb-14">
        <div className="rounded-[22px] border border-[#7ae9eb]/30 bg-[#160e31]/95 p-6 text-center shadow-[0_18px_40px_-14px_rgba(6,3,20,0.85)]">
          <h2 className="text-xl font-bold text-[#efeaff] sm:text-2xl">Готовы подключиться?</h2>
          <p className="mx-auto mt-2 max-w-xl text-sm leading-relaxed text-[#9e96cc]">
            Выберите тариф, оплатите и вставьте персональную ссылку в приложение.
          </p>
          <Link
            href="/#pricing"
            className="mt-5 inline-flex rounded-[14px] bg-[#7ae9eb] px-6 py-3 text-sm font-bold text-[#120b28] shadow-[0_0_26px_-6px_rgba(122,233,235,0.6)] transition hover:bg-[#9ef1f3]"
          >
            Выбрать тариф
          </Link>
        </div>
      </section>
    </>
  );
}
