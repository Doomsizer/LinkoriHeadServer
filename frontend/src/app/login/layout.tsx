import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "Вход в Linkori VPN — VPN-ключ по email или через Telegram-бот",
  description:
    "Вход в личный кабинет Linkori VPN по email-коду или через Telegram-бот @linkoribot.",
  alternates: { canonical: "/login" },
  robots: { index: false, follow: true },
};

export default function LoginLayout({ children }: { children: React.ReactNode }) {
  return <>{children}</>;
}
