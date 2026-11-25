// Money rules for the screen (same spirit as backend/app/money.py):
// * Amounts travel as STRINGS such as "4550000.00", never as JavaScript numbers (numbers are floats and drift).
// * We only FORMAT, SUM and VALIDATE amounts here. All real calculation happens in the backend.

/** "4550000.5" -> "45,50,000.50" (Indian digit grouping). Negative amounts keep a leading minus, or brackets if asked. */
export function formatInr(
  amount: string,
  options: { symbol?: boolean; negativeInBrackets?: boolean } = {},
): string {
  const { symbol = true, negativeInBrackets = false } = options;
  const cleaned = amount.trim().replace(/,/g, "");
  if (!/^-?\d+(\.\d+)?$/.test(cleaned)) {
    throw new Error(`Not a valid amount: ${JSON.stringify(amount)}`);
  }
  const negative = cleaned.startsWith("-");
  const [wholeRaw, fractionRaw = ""] = cleaned.replace("-", "").split(".");

  // Round half up to paise using whole-number (BigInt) arithmetic - no floating point anywhere.
  const padded = fractionRaw + "000";
  const digits = BigInt(wholeRaw + padded.slice(0, 2));
  const roundUp = padded[2] >= "5" ? 1n : 0n;
  const paise = digits + roundUp;
  const whole = (paise / 100n).toString();
  const fraction = (paise % 100n).toString().padStart(2, "0");

  let grouped = whole;
  if (whole.length > 3) {
    let head = whole.slice(0, -3);
    const tail = whole.slice(-3);
    const parts: string[] = [];
    while (head.length > 2) {
      parts.unshift(head.slice(-2));
      head = head.slice(0, -2);
    }
    if (head) parts.unshift(head);
    grouped = [...parts, tail].join(",");
  }

  let text = `${grouped}.${fraction}`;
  if (symbol) text = `₹${text}`;
  if (!negative || paise === 0n) return text;
  return negativeInBrackets ? `(${text})` : `-${text}`;
}

/** An amount the backend will accept: digits with at most two decimals (commas allowed while typing). */
export function isValidAmount(text: string, options: { allowNegative?: boolean } = {}): boolean {
  const cleaned = text.trim().replace(/,/g, "");
  return (options.allowNegative ? /^-?\d+(\.\d{1,2})?$/ : /^\d+(\.\d{1,2})?$/).test(cleaned);
}

/** "1,00,000.5" -> "1000000.5": what we send to the backend. */
export function cleanAmount(text: string): string {
  return text.trim().replace(/,/g, "");
}

function toPaise(amount: string): bigint {
  const [whole, fraction = ""] = amount.replace(/,/g, "").split(".");
  const negative = whole.startsWith("-");
  const paise = BigInt(whole.replace("-", "") + (fraction + "00").slice(0, 2));
  return negative ? -paise : paise;
}

/** Add up amounts exactly (whole paise, BigInt). Null / empty entries count as nothing. */
export function sumAmounts(values: (string | null | undefined)[]): string {
  const total = values.reduce<bigint>((sum, v) => (v ? sum + toPaise(v) : sum), 0n);
  const negative = total < 0n;
  const abs = negative ? -total : total;
  return `${negative ? "-" : ""}${abs / 100n}.${(abs % 100n).toString().padStart(2, "0")}`;
}

/** Is a >= b, comparing exact amounts. */
export function amountAtLeast(a: string, b: string): boolean {
  return toPaise(a) >= toPaise(b);
}

/** Is `amount` more than `pct` percent of `base`? Exact (whole paise, BigInt); `pct` may carry up to 4 decimals, e.g. "5.0000". */
export function exceedsPercent(amount: string, base: string, pct: string): boolean {
  const [whole, fraction = ""] = pct.split(".");
  const scaled = BigInt(whole + (fraction + "0000").slice(0, 4)); // pct x 10,000
  return toPaise(amount) * 1_000_000n > toPaise(base) * scaled;
}
