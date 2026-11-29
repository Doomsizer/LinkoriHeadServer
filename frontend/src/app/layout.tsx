import type { Metadata } from "next";
import { ConsentGate } from "@/components/ConsentGate";
import { Footer } from "@/components/Footer";
import { Navbar } from "@/components/Navbar";
import "./globals.css";

const SITE_URL = "https://linkori.org";
const SITE_TITLE = "Linkori — приватный прокси-сервис с ключом доступа";
const SITE_DESCRIPTION =
  "Защищенное соединение, шифрование в публичном Wi-Fi и персональная ссылка подписки из Telegram-бота. До 10 устройств, безлимитный трафик, VLESS и Hysteria 2.";

export const metadata: Metadata = {
  metadataBase: new URL(SITE_URL),
  title: SITE_TITLE,
  description: SITE_DESCRIPTION,
  applicationName: "Linkori",
  alternates: { canonical: "/" },
  openGraph: {
    type: "website",
    locale: "ru_RU",
    url: SITE_URL,
    siteName: "Linkori",
    title: SITE_TITLE,
    description: SITE_DESCRIPTION,
    images: [{ url: "/icon.png", alt: "Linkori" }],
  },
  twitter: {
    card: "summary_large_image",
    title: SITE_TITLE,
    description: SITE_DESCRIPTION,
    images: ["/icon.png"],
  },
  robots: { index: true, follow: true },
  icons: {
    icon: "/icon.png",
    shortcut: "/icon.png",
    apple: "/icon.png",
  },
};

const SITE_JSON_LD = {
  "@context": "https://schema.org",
  "@graph": [
    {
      "@type": "WebSite",
      "@id": `${SITE_URL}/#website`,
      url: SITE_URL,
      name: "Linkori",
      inLanguage: "ru",
      description: SITE_DESCRIPTION,
      publisher: { "@id": `${SITE_URL}/#organization` },
    },
    {
      "@type": "Organization",
      "@id": `${SITE_URL}/#organization`,
      name: "Linkori",
      url: SITE_URL,
      email: "support@linkori.org",
      contactPoint: {
        "@type": "ContactPoint",
        contactType: "customer support",
        email: "support@linkori.org",
        availableLanguage: ["Russian"],
      },
    },
  ],
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="ru">
      <body className="flex min-h-screen flex-col antialiased">
        <script
          type="application/ld+json"
          dangerouslySetInnerHTML={{ __html: JSON.stringify(SITE_JSON_LD).replace(/</g, "\\u003c") }}
        />
        <Navbar />
        <main className="flex-1">{children}</main>
        <Footer />
        <ConsentGate />
      </body>
    </html>
  );
}