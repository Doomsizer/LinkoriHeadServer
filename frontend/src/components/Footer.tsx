import Link from "next/link";

export function Footer() {
  return (
    <footer className="border-t border-[#8b5cf6]/20 bg-[#100924]/90">
      <div className="mx-auto max-w-6xl px-4 py-10">
        <div className="grid gap-8 sm:grid-cols-2 md:grid-cols-4">
          <div>
            <div className="flex items-center gap-2 text-lg font-extrabold text-[#efeaff]">
              <span className="h-2 w-2 rounded-full bg-[#7ae9eb] shadow-[0_0_10px_#7ae9eb]" />
              <span>Linkori VPN</span>
            </div>
            <p className="mt-3 max-w-xs text-xs leading-relaxed text-[#7e75ad]">
              Приватное подключение и шифрование трафика. VPN-ключ из Telegram-бота
              @linkoribot для iOS, Android, Windows, macOS и Linux.
            </p>
          </div>

          <div>
            <div className="text-sm font-semibold text-[#efeaff]">Сервис</div>
            <ul className="mt-3 space-y-2 text-sm text-[#9e96cc]">
              <li>
                <Link href="/#features" className="transition hover:text-[#7ae9eb]">
                  Возможности
                </Link>
              </li>
              <li>
                <Link href="/#servers" className="transition hover:text-[#7ae9eb]">
                  Серверы на карте
                </Link>
              </li>
              <li>
                <Link href="/#pricing" className="transition hover:text-[#7ae9eb]">
                  Тарифы
                </Link>
              </li>
              <li>
                <Link href="/vpn-key" className="transition hover:text-[#7ae9eb]">
                  VPN-ключ в Telegram
                </Link>
              </li>
            </ul>
          </div>

          <div>
            <div className="text-sm font-semibold text-[#efeaff]">Документы</div>
            <ul className="mt-3 space-y-2 text-sm text-[#9e96cc]">
              <li>
                <Link href="/privacy" className="transition hover:text-[#7ae9eb]">
                  Политика конфиденциальности
                </Link>
              </li>
              <li>
                <Link href="/terms" className="transition hover:text-[#7ae9eb]">
                  Пользовательское соглашение
                </Link>
              </li>
              <li>
                <a href="/sitemap.xml" className="transition hover:text-[#7ae9eb]">
                  Карта сайта
                </a>
              </li>
            </ul>
          </div>

          <div>
            <div className="text-sm font-semibold text-[#efeaff]">Поддержка</div>
            <ul className="mt-3 space-y-2 text-sm text-[#9e96cc]">
              <li>
                Telegram-бот:{" "}
                <a
                  href="https://t.me/linkoribot"
                  target="_blank"
                  rel="noreferrer"
                  className="text-[#7ae9eb] hover:underline"
                >
                  @linkoribot
                </a>
              </li>
              <li>
                Поддержка:{" "}
                <a
                  href="https://t.me/Linkorisupport"
                  target="_blank"
                  rel="noreferrer"
                  className="text-[#7ae9eb] hover:underline"
                >
                  @Linkorisupport
                </a>
              </li>
              <li>
                Email:{" "}
                <a href="mailto:support@linkori.org" className="text-[#7ae9eb] hover:underline">
                  support@linkori.org
                </a>
              </li>
            </ul>
          </div>
        </div>

        <div className="mt-8 border-t border-[#8b5cf6]/15 pt-6 text-xs text-[#7e75ad]">
          <span>© 2026 Linkori VPN. Все права защищены.</span>
        </div>
      </div>
    </footer>
  );
}
