import type { Metadata } from "next";
import Link from "next/link";
import { fetchLegalDocs } from "@/lib/api";

export const dynamic = "force-dynamic";

export const metadata: Metadata = {
  title: "Пользовательское соглашение — Linkori",
  description:
    "Условия использования приватного прокси-сервиса Linkori: тарифы, лимит устройств, оплата, возвраты и ответственность. Актуальная редакция — linkori.org/terms.",
  alternates: { canonical: "/terms" },
};

export default async function TermsPage() {
  const docs = await fetchLegalDocs();
  const title = docs?.terms_of_service.title || "Пользовательское соглашение";
  const text =
    docs?.terms_of_service.text ||
    "Пользовательское соглашение сервиса Linkori (linkori.org). Использование приватного прокси-сервиса лежит полностью на Пользователе. Поддержка: support@linkori.org, @Linkorisupport. Бот: @linkoribot.";

  return (
    <section className="mx-auto max-w-4xl px-4 py-14">
      <Link href="/" className="text-sm text-[#7ae9eb] hover:underline">
        ← На главную
      </Link>
      <h1 className="mt-4 text-3xl font-bold text-[#efeaff]">{title}</h1>
      <div className="mt-6 whitespace-pre-wrap rounded-[22px] border border-[#8b5cf6]/25 bg-[#160e31]/95 p-6 text-sm leading-relaxed text-[#d8d0ff] shadow-[0_20px_50px_-15px_rgba(6,3,20,0.9)] sm:p-8">
        {text}
      </div>
    </section>
  );
}