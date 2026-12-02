import type { Metadata } from "next";
import Link from "next/link";
import { fetchPublicPlans, type PublicPlan } from "@/lib/api";

export const revalidate = 300;

const PAGE_URL = "https://linkori.org/vpn-key";
const PAGE_TITLE = "VPN-ключ в Telegram — как купить и подключить | Linkori";
const PAGE_DESCRIPTION =
  "Как купить VPN-ключ на сайте или в Telegram-боте @linkoribot: оплата СБП или криптовалютой, подключение на iOS, Android, Windows и macOS. Тарифы от 150 ₽.";

export const metadata: Metadata = {
  title: PAGE_TITLE,
  description: PAGE_DESCRIPTION,
  alternates: { canonical: "/vpn-key" },
  openGraph: {
    type: "website",
    url: PAGE_URL,
    title: PAGE_TITLE,
    description: PAGE_DESCRIPTION,
    images: [{ url: "/og.jpg", width: 1200, height: 630, alt: "Linkori VPN — VPN-ключ в Telegram" }],
  },
  twitter: {
    card: "summary_large_image",
    title: PAGE_TITLE,
    description: PAGE_DESCRIPTION,
    images: ["/og.jpg"],
  },
};

const STEPS = [
  {
    title: "Выберите тариф на сайте или в боте",
    text: "На сайте нажмите «Выбрать тариф», в Telegram откройте @linkoribot. Доступ один и тот же: ключ привязывается к вашему аккаунту.",
  },
  {
    title: "Укажите email, если покупаете на сайте",
    text: "Email нужен для чека и входа в личный кабинет на сайте. В Telegram-боте доступ привязан к аккаунту: email для входа не требуется.",
  },
  {
    title: "Оплатите удобным способом",
    text: "Обычные тарифы доступны по СБП или криптовалютой. Пробный период оплачивается только по СБП.",
  },
  {
    title: "Скопируйте персональную ссылку",
    text: "После оплаты ссылка появится в кабинете или в боте. Это и есть VPN-ключ: вставьте ее в Happ, v2RayTun, INCY или PrizrakBox.",
  },
];

function formatRub(kopeks: number): string {
  const rub = kopeks / 100;
  return Number.isInteger(rub) ? `${rub} ₽` : `${rub.toFixed(2)} ₽`;
}

function durationLabel(days: number): string {
  if (days >= 360 && days <= 366) return "12 месяцев";
  if (days % 30 === 0 && days >= 30) {
    const months = days / 30;
    if (months === 1) return "1 месяц";
    if (months >= 2 && months <= 4) return `${months} месяца`;
    return `${months} месяцев`;
  }
  if (days === 1) return "1 день";
  if (days >= 2 && days <= 4) return `${days} дня`;
  return `${days} дн.`;
}

function buildJsonLd(plans: PublicPlan[]) {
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
        "@type": "BreadcrumbList",
        "@id": `${PAGE_URL}/#breadcrumbs`,
        itemListElement: [
          {
            "@type": "ListItem",
            position: 1,
            name: "Главная",
            item: "https://linkori.org/",
          },
          {
            "@type": "ListItem",
            position: 2,
            name: "VPN-ключ в Telegram",
            item: PAGE_URL,
          },
        ],
      },
      {
        "@type": "HowTo",
        "@id": `${PAGE_URL}/#howto`,
        name: "Как купить VPN-ключ",
        description:
          "Пошаговая инструкция: выбрать тариф Linkori, оплатить СБП или криптовалютой и подключить персональную ссылку подписки.",
        totalTime: "PT5M",
        step: STEPS.map((step, index) => ({
          "@type": "HowToStep",
          position: index + 1,
          name: step.title,
          text: step.text,
        })),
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
    ],
  };
}

export default async function VpnKeyPage() {
  const plans = await fetchPublicPlans();
  const regularPlans = plans
    .filter((plan) => !plan.is_trial)
    .sort((a, b) => a.duration_days - b.duration_days);
  const minPrice = regularPlans.length
    ? Math.min(...regularPlans.map((plan) => plan.price_kopeks))
    : 15000;

  return (
    <>
      <script
        type="application/ld+json"
        dangerouslySetInnerHTML={{
          __html: JSON.stringify(buildJsonLd(plans)).replace(/</g, "\\u003c"),
        }}
      />

      <article className="mx-auto max-w-5xl px-4 py-12 sm:py-16">
        <nav aria-label="Хлебные крошки" className="text-xs text-[#7e75ad]">
          <Link href="/" className="transition hover:text-[#7ae9eb]">
            Главная
          </Link>
          <span className="mx-2 text-[#8b5cf6]/60">/</span>
          <span className="text-[#9e96cc]">VPN-ключ в Telegram</span>
        </nav>

        <header className="mt-6 max-w-3xl">
          <h1 className="text-3xl font-extrabold tracking-tight text-[#efeaff] sm:text-4xl">
            VPN-ключ в Telegram: как купить и подключить
          </h1>
          <p className="mt-4 text-base leading-relaxed text-[#9e96cc]">
            VPN-ключ Linkori — это персональная ссылка подписки, которая появляется в личном
            кабинете на сайте или в боте @linkoribot после оплаты. Один ключ работает до 10
            устройств и не требует ручной настройки серверов: приложение загружает их по ссылке.
          </p>
          <div className="mt-6 flex flex-wrap gap-3">
            <Link
              href="/#pricing"
              className="rounded-[14px] bg-[#7ae9eb] px-5 py-3 text-sm font-bold text-[#120b28] shadow-[0_0_24px_-6px_rgba(122,233,235,0.55)] transition hover:bg-[#9ef1f3]"
            >
              Купить на сайте
            </Link>
            <a
              href="https://t.me/linkoribot"
              target="_blank"
              rel="noreferrer"
              className="rounded-[14px] border border-[#8b5cf6]/35 bg-[#160e31] px-5 py-3 text-sm font-semibold text-[#d8d0ff] transition hover:border-[#7ae9eb]/45 hover:text-[#efeaff]"
            >
              Купить в Telegram
            </a>
          </div>
        </header>

        <div className="mt-10 grid gap-4 sm:grid-cols-3">
          <div className="rounded-[18px] border border-[#8b5cf6]/25 bg-[#160e31]/95 p-5">
            <div className="font-mono text-2xl font-semibold text-[#7ae9eb]">
              {formatRub(minPrice)}
            </div>
            <div className="mt-1 text-xs leading-relaxed text-[#9e96cc]">
              минимальная цена за месяц доступа
            </div>
          </div>
          <div className="rounded-[18px] border border-[#8b5cf6]/25 bg-[#160e31]/95 p-5">
            <div className="font-mono text-2xl font-semibold text-[#efeaff]">10</div>
            <div className="mt-1 text-xs leading-relaxed text-[#9e96cc]">
              устройств на одном VPN-ключе
            </div>
          </div>
          <div className="rounded-[18px] border border-[#8b5cf6]/25 bg-[#160e31]/95 p-5">
            <div className="font-mono text-2xl font-semibold text-[#efeaff]">1</div>
            <div className="mt-1 text-xs leading-relaxed text-[#9e96cc]">
              ссылка для всех приложений и платформ
            </div>
          </div>
        </div>

        <section className="mt-14">
          <h2 className="text-2xl font-bold text-[#efeaff]">Как купить VPN-ключ</h2>
          <p className="mt-3 max-w-3xl text-sm leading-relaxed text-[#9e96cc]">
            Покупка занимает несколько минут. Бот @linkoribot и сайт используют один аккаунт,
            поэтому ключ можно получить там, где удобнее, а продлить — в другом месте.
          </p>

          <ol className="mt-6 space-y-5">
            {STEPS.map((step, index) => (
              <li key={step.title} className="grid grid-cols-[2rem_1fr] gap-3">
                <span className="pt-0.5 font-mono text-xs text-[#f472b6]">0{index + 1}</span>
                <div className="border-l border-[#8b5cf6]/25 pl-4">
                  <h3 className="text-base font-semibold text-[#efeaff]">{step.title}</h3>
                  <p className="mt-1 text-sm leading-relaxed text-[#9e96cc]">{step.text}</p>
                </div>
              </li>
            ))}
          </ol>
        </section>

        <section className="mt-14">
          <h2 className="text-2xl font-bold text-[#efeaff]">Тарифы VPN-ключа</h2>
          <p className="mt-3 max-w-3xl text-sm leading-relaxed text-[#9e96cc]">
            Все тарифы включают безлимитный трафик и до 10 устройств. Цены указаны за весь
            срок подписки, без скрытых списаний.
          </p>

          <div className="mt-6 overflow-x-auto rounded-[18px] border border-[#8b5cf6]/25 bg-[#160e31]/95">
            <table className="w-full min-w-[560px] text-left text-sm">
              <thead className="border-b border-[#8b5cf6]/20 text-xs text-[#7e75ad]">
                <tr>
                  <th className="px-4 py-3 font-medium">Тариф</th>
                  <th className="px-4 py-3 font-medium">Срок</th>
                  <th className="px-4 py-3 font-medium">Цена</th>
                  <th className="px-4 py-3 font-medium">Устройства</th>
                </tr>
              </thead>
              <tbody>
                {regularPlans.map((plan) => (
                  <tr key={plan.id} className="border-b border-[#8b5cf6]/10 last:border-0">
                    <td className="px-4 py-3 font-semibold text-[#efeaff]">{plan.name}</td>
                    <td className="px-4 py-3 text-[#9e96cc]">
                      {durationLabel(plan.duration_days)}
                    </td>
                    <td className="px-4 py-3 font-mono text-[#7ae9eb]">
                      {formatRub(plan.price_kopeks)}
                    </td>
                    <td className="px-4 py-3 text-[#9e96cc]">до {plan.max_devices}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <p className="mt-3 text-xs leading-relaxed text-[#7e75ad]">
            Пробный период доступен новым пользователям и оплачивается только по СБП. Цены
            могут меняться: актуальные значения всегда показывает раздел тарифов и бот.
          </p>
        </section>

        <section className="mt-14">
          <h2 className="text-2xl font-bold text-[#efeaff]">Как подключить VPN-ключ</h2>
          <p className="mt-3 max-w-3xl text-sm leading-relaxed text-[#9e96cc]">
            Ссылка подписки — это и есть ключ. Скопируйте ее из кабинета или бота и добавьте в
            одно из приложений. После этого серверы и маршруты будут обновляться
            автоматически.
          </p>

          <div className="mt-6 grid gap-3 sm:grid-cols-2">
            {[
              ["Happ", "iOS, Android, Windows, macOS"],
              ["v2RayTun", "iOS, Android, Windows"],
              ["INCY", "iOS, Android, Windows"],
              ["PrizrakBox", "Windows, macOS, Linux, Android, iOS (бета)"],
            ].map(([app, platforms]) => (
              <div
                key={app}
                className="flex items-center justify-between gap-4 rounded-[16px] border border-[#8b5cf6]/20 bg-[#0d0720] px-4 py-3"
              >
                <span className="text-sm font-semibold text-[#efeaff]">{app}</span>
                <span className="text-right text-xs text-[#9e96cc]">{platforms}</span>
              </div>
            ))}
          </div>
        </section>

        <section className="mt-12 rounded-[22px] border border-[#7ae9eb]/30 bg-[#160e31]/95 p-6 text-center shadow-[0_18px_40px_-14px_rgba(6,3,20,0.85)]">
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
        </section>
      </article>
    </>
  );
}
