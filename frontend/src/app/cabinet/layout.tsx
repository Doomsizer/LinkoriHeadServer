import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "Личный кабинет — Linkori",
  description: "Управление ключом доступа, устройствами и подпиской Linkori.",
  alternates: { canonical: "/cabinet" },
  robots: { index: false, follow: false },
};

export default function CabinetLayout({ children }: { children: React.ReactNode }) {
  return <>{children}</>;
}
