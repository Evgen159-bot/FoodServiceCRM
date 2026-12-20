const rub = new Intl.NumberFormat("ru-RU", { style: "currency", currency: "RUB", maximumFractionDigits: 0 });
const num = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 2 });

export const formatRub = (v: string | number) => rub.format(Number(v));
export const formatNum = (v: string | number) => num.format(Number(v));

const SYMBOL: Record<string, string> = { USD: "$", EUR: "€", CNY: "¥", RUB: "₽" };
export const currencySymbol = (c: string) => SYMBOL[c] ?? c;

export function leadTime(days: number | null) {
  if (days == null) return "—";
  if (days <= 1) return "1 день";
  const last = days % 10;
  const teen = days % 100 >= 11 && days % 100 <= 14;
  if (!teen && last === 1) return `${days} день`;
  if (!teen && last >= 2 && last <= 4) return `${days} дня`;
  return `${days} дней`;
}
