import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "Личный кабинет — Linkori VPN",
  description: "Управление VPN-ключом, устройствами и подпиской Linkori VPN.",
  alternates: { canonical: "/cabinet" },
  robots: { index: false, follow: false },
};

export default function CabinetLayout({ children }: { children: React.ReactNode }) {
  return <>{children}</>;
}
