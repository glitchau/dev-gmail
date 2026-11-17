import { useState, type ReactNode } from "react";

import { Input, Label } from "@/components/ui";
import type { Category, RuleConditions } from "@/lib/api";
import { useCategories } from "@/lib/categories";
import { parseSenders } from "@/lib/rules";

const CATEGORIES: { value: Category; label: string }[] = [
  { value: "primary", label: "Primary" },
  { value: "social", label: "Social" },
  { value: "promotions", label: "Promotions" },
  { value: "updates", label: "Updates" },
  { value: "forums", label: "Forums" },
];

export const selectClass =
  "h-10 w-full rounded-lg border border-input bg-background px-3 text-sm focus-visible:border-ring focus-visible:outline-none";

export function Field({
  id,
  label,
  hint,
  children,
}: {
  id: string;
  label: string;
  hint?: string;
  children: ReactNode;
}) {
  return (
    <div className="flex flex-col gap-1.5">
      <Label htmlFor={id}>{label}</Label>
      {children}
      {hint && <p className="text-xs text-muted-foreground">{hint}</p>}
    </div>
  );
}

function numberOrNull(value: string): number | null {
  const n = Number(value);
  return value.trim() === "" || !Number.isFinite(n) || n <= 0 ? null : n;
}

export type ConditionValue = { conditions: RuleConditions; extra_query: string };

/** The "which emails" conditions of a rule (D-013), also used to build an archive search. */
export function ConditionFields({
  value,
  onChange,
  idPrefix = "",
  ai = false,
}: {
  value: ConditionValue;
  onChange: (next: ConditionValue) => void;
  idPrefix?: string;
  /** Offer the AI category (rules only: a Gmail search can't use it). */
  ai?: boolean;
}) {
  const categories = useCategories(ai);
  const [sendersText, setSendersText] = useState(value.conditions.senders.join(", "));
  const c = value.conditions;
  const id = (name: string) => `${idPrefix}${name}`;
  const setCond = <K extends keyof RuleConditions>(key: K, v: RuleConditions[K]) =>
    onChange({ ...value, conditions: { ...value.conditions, [key]: v } });

  return (
    <>
      <div className="md:col-span-2">
        <Field
          id={id("senders")}
          label="From"
          hint="Addresses or domains, separated by commas: jobs@seek.com.au, linkedin.com"
        >
          <Input
            id={id("senders")}
            value={sendersText}
            onChange={(e) => {
              setSendersText(e.target.value);
              setCond("senders", parseSenders(e.target.value));
            }}
          />
        </Field>
      </div>
      <Field id={id("subject")} label="Subject contains">
        <Input
          id={id("subject")}
          value={c.subject}
          onChange={(e) => setCond("subject", e.target.value)}
        />
      </Field>
      <Field
        id={id("words")}
        label="Words anywhere"
        hint='Searched by Gmail, bodies included. "Quotes" for a phrase.'
      >
        <Input
          id={id("words")}
          value={c.words}
          onChange={(e) => setCond("words", e.target.value)}
        />
      </Field>
      <Field id={id("category")} label="Gmail category">
        <select
          id={id("category")}
          className={selectClass}
          value={c.category ?? ""}
          onChange={(e) => setCond("category", (e.target.value || null) as Category | null)}
        >
          <option value="">Any</option>
          {CATEGORIES.map((cat) => (
            <option key={cat.value} value={cat.value}>
              {cat.label}
            </option>
          ))}
        </select>
      </Field>
      <Field id={id("label")} label="Has the Gmail label">
        <Input
          id={id("label")}
          value={c.label}
          onChange={(e) => setCond("label", e.target.value)}
        />
      </Field>
      <Field id={id("older")} label="Older than (days)">
        <Input
          id={id("older")}
          type="number"
          min={1}
          max={3650}
          inputMode="numeric"
          value={c.older_than_days ?? ""}
          onChange={(e) => setCond("older_than_days", numberOrNull(e.target.value))}
        />
      </Field>
      <Field id={id("larger")} label="Larger than (MB)">
        <Input
          id={id("larger")}
          type="number"
          min={0.1}
          max={50}
          step={0.1}
          value={c.larger_than_mb ?? ""}
          onChange={(e) => setCond("larger_than_mb", numberOrNull(e.target.value))}
        />
      </Field>
      <Field id={id("unread")} label="Read or unread">
        <select
          id={id("unread")}
          className={selectClass}
          value={c.unread === null ? "" : c.unread ? "unread" : "read"}
          onChange={(e) =>
            setCond("unread", e.target.value === "" ? null : e.target.value === "unread")
          }
        >
          <option value="">Either</option>
          <option value="unread">Unread only</option>
          <option value="read">Read only</option>
        </select>
      </Field>
      <label className="flex items-center gap-2 self-end pb-2 text-sm">
        <input
          type="checkbox"
          className="size-4 accent-[var(--primary)]"
          checked={c.has_attachment}
          onChange={(e) => setCond("has_attachment", e.target.checked)}
        />
        Has an attachment
      </label>
      {ai && (
        <>
          <Field
            id={id("ai")}
            label="AI category"
            hint="From the model on your PC; emails it hasn't sorted yet never match."
          >
            <select
              id={id("ai")}
              className={selectClass}
              value={c.ai_category ?? ""}
              onChange={(e) => setCond("ai_category", e.target.value || null)}
            >
              <option value="">Any</option>
              {(categories.data?.categories ?? []).map((cat) => (
                <option key={cat.key} value={cat.key}>
                  {cat.name}
                </option>
              ))}
            </select>
          </Field>
          {c.ai_category && (
            <Field id={id("ai-sure")} label="Only when the model is at least">
              <select
                id={id("ai-sure")}
                className={selectClass}
                value={String(c.ai_min_confidence)}
                onChange={(e) => setCond("ai_min_confidence", Number(e.target.value))}
              >
                <option value="0.6">60% sure</option>
                <option value="0.7">70% sure</option>
                <option value="0.8">80% sure</option>
                <option value="0.9">90% sure</option>
              </select>
            </Field>
          )}
        </>
      )}
      <details className="md:col-span-2">
        <summary className="cursor-pointer text-sm font-medium text-muted-foreground hover:text-foreground">
          Advanced: extra Gmail search terms
        </summary>
        <div className="mt-3">
          <Field
            id={id("extra")}
            label="Gmail search"
            hint="Added to the conditions, e.g. -from:boss@work.com or list:news.example.com"
          >
            <Input
              id={id("extra")}
              className="font-mono"
              value={value.extra_query}
              onChange={(e) => onChange({ ...value, extra_query: e.target.value })}
            />
          </Field>
        </div>
      </details>
    </>
  );
}
