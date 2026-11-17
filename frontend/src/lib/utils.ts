import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";

export function cn(...inputs: ClassValue[]): string {
  return twMerge(clsx(inputs));
}

const UNITS = ["B", "KB", "MB", "GB", "TB"];

/** 1536 -> "1.5 KB". */
export function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return "0 B";
  const exponent = Math.min(Math.floor(Math.log(bytes) / Math.log(1024)), UNITS.length - 1);
  const value = bytes / 1024 ** exponent;
  return `${value >= 10 || exponent === 0 ? Math.round(value) : value.toFixed(1)} ${UNITS[exponent]}`;
}

export function formatNumber(value: number): string {
  return new Intl.NumberFormat("en-AU").format(value);
}

const DATE = new Intl.DateTimeFormat("en-AU", {
  day: "2-digit",
  month: "2-digit",
  year: "2-digit",
});
const DATE_TIME = new Intl.DateTimeFormat("en-AU", {
  day: "2-digit",
  month: "2-digit",
  year: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
});

/** "17/11/26" (Australian order). */
export function formatDate(iso: string | null | undefined): string {
  return iso ? DATE.format(new Date(iso)) : "—";
}

export function formatDateTime(iso: string | null | undefined): string {
  return iso ? DATE_TIME.format(new Date(iso)) : "—";
}

export function formatPercent(share: number): string {
  return `${Math.round(share * 100)}%`;
}

/** A Gmail search for everything from one sender, in the browser. */
export function gmailSearchUrl(query: string): string {
  return `https://mail.google.com/mail/u/0/#search/${encodeURIComponent(query)}`;
}

const TIME = new Intl.DateTimeFormat("en-AU", { hour: "2-digit", minute: "2-digit" });

/** "today at 14:05", "tomorrow at 06:30", or the date and time further out. */
export function formatWhen(iso: string, now = new Date()): string {
  const when = new Date(iso);
  const day = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  const days = Math.round((day(when) - day(now)) / 86_400_000);
  if (days === 0) return `today at ${TIME.format(when)}`;
  if (days === 1) return `tomorrow at ${TIME.format(when)}`;
  return formatDateTime(iso);
}

/** "every 6 hours", "every hour", "every day", or "off". */
export function formatInterval(hours: number): string {
  if (hours <= 0) return "off";
  if (hours === 1) return "every hour";
  if (hours === 24) return "every day";
  return `every ${hours} hours`;
}
