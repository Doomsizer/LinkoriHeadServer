import { getInternalApiBase, type PublicPlan } from "@/lib/api";

export const dynamic = "force-dynamic";

const HEADERS = {
  "Content-Type": "text/markdown; charset=utf-8",
  "Cache-Control": "no-store",
};

function rub(kopeks: number): string {
  const value = kopeks / 100;
  return Number.isInteger(value) ? `${value} ₽` : `${value.toFixed(2)} ₽`;
}

function unavailable(): Response {
  return new Response(
    "# Pricing — Linkori VPN\n\nЦены временно недоступны. Повторите запрос позже.\n",
    { status: 503, headers: HEADERS },
  );
}

export async function GET(): Promise<Response> {
  try {
    const res = await fetch(`${getInternalApiBase()}/api/billing/plans/`, {
      cache: "no-store",
    });
    if (!res.ok) return unavailable();

    const plans = (await res.json()) as PublicPlan[];
    if (!Array.isArray(plans) || plans.length === 0) return unavailable();

    const lines: string[] = [
      "# Pricing — Linkori VPN",
      "",
      `Обновлено: ${new Date().toISOString()}`,
      "",
      "Цены указаны в рублях и поступают из публичного API linkori.org.",
      "",
    ];

    for (const plan of plans) {
      lines.push(`## ${plan.name}`);
      lines.push("");
      lines.push(`- Цена: ${rub(plan.price_kopeks)}`);
      if (plan.discount_percent && plan.original_price_kopeks) {
        lines.push(
          `- Скидка: −${plan.discount_percent}% (обычная цена ${rub(plan.original_price_kopeks)})`,
        );
      }
      lines.push(`- Срок: ${plan.duration_days} дн.`);
      lines.push(`- Устройств: до ${plan.max_devices}`);
      lines.push(
        `- Трафик: ${plan.traffic_limit_gb ? `${plan.traffic_limit_gb} ГБ` : "без ограничений"}`,
      );
      lines.push("- Протоколы: VLESS, Hysteria 2");
      if (plan.description) lines.push(`- Описание: ${plan.description}`);
      if (plan.is_trial) lines.push("- Пробный тариф: да");
      lines.push("");
    }

    lines.push("Подробности и оплата: https://linkori.org/#pricing");

    return new Response(`${lines.join("\n")}\n`, { headers: HEADERS });
  } catch {
    return unavailable();
  }
}
