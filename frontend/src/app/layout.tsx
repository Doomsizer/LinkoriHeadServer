import type { Metadata } from "next";
import { ConsentGate } from "@/components/ConsentGate";
import { Footer } from "@/components/Footer";
import { Navbar } from "@/components/Navbar";
import { AttributionHandler } from "@/components/AttributionHandler";
import { HolidayDecor } from "@/components/HolidayDecor";
import { HolidayProvider } from "@/components/HolidayProvider";
import "./globals.css";

const SITE_URL = "https://linkori.org";
const SITE_TITLE = "Linkori VPN";
const SITE_DESCRIPTION =
  "Linkori VPN: персональный VPN-ключ на сайте или в Telegram-боте @linkoribot, до 10 устройств, безлимитный трафик и 15 стран. Оплата СБП и криптовалютой.";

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
    siteName: "Linkori VPN",
    title: SITE_TITLE,
    description: SITE_DESCRIPTION,
    images: [{ url: "/og.jpg", width: 1200, height: 630, alt: "Linkori VPN — VPN-ключ в Telegram" }],
  },
  twitter: {
    card: "summary_large_image",
    title: SITE_TITLE,
    description: SITE_DESCRIPTION,
    images: ["/og.jpg"],
  },
  robots: {
    index: true,
    follow: true,
    googleBot: {
      index: true,
      follow: true,
      "max-image-preview": "large",
      "max-snippet": -1,
      "max-video-preview": -1,
    },
  },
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
      name: "Linkori VPN",
      alternateName: ["Linkori proxy"],
      inLanguage: "ru",
      description: SITE_DESCRIPTION,
      publisher: { "@id": `${SITE_URL}/#organization` },
    },
    {
      "@type": "Organization",
      "@id": `${SITE_URL}/#organization`,
      name: "Linkori VPN",
      alternateName: ["Linkori", "Linkori proxy"],
      url: SITE_URL,
      logo: `${SITE_URL}/icon.png`,
      sameAs: ["https://t.me/linkoribot", "https://t.me/Linkorisupport"],
      email: "support@linkori.org",
      contactPoint: {
        "@type": "ContactPoint",
        contactType: "customer support",
        email: "support@linkori.org",
        url: "https://t.me/Linkorisupport",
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
        <HolidayProvider>
          <Navbar />
          <main className="flex-1">{children}</main>
          <Footer />
          <ConsentGate />
          <AttributionHandler />
          <HolidayDecor />
        </HolidayProvider>
      </body>
    </html>
  );
}