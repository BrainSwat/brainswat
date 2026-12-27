// Amounts of data in words, everywhere the same.
const MB = 1048576;
const number = (n: number): string => (n < 9.95 ? n.toFixed(1).replace(/\.0$/, "") : String(Math.round(n)));

export function size(bytes: number): string {
  if (bytes < MB) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  return bytes < 1000 * MB ? `${number(bytes / MB)} MB` : `${number(bytes / MB / 1024)} GB`;
}
/** How much of how much; only what is there where the total is not known. */
export function amount(bytes: number, total: number | null): string {
  if (!total) return size(bytes);
  const [, unit] = size(total).split(" "), by = unit === "GB" ? MB * 1024 : unit === "MB" ? MB : 1024;
  return `${number(bytes / by)} / ${size(total)}`;
}
