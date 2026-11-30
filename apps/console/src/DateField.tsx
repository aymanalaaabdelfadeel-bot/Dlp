import { useEffect, useState } from "react";
import { useLang } from "./lang";

/**
 * A date field a person can read in Arabic.
 *
 * A native date input draws its placeholder in the browser's own locale, which put "mm/dd/yyyy" in
 * the middle of an Arabic panel and could not be restyled. This field shows and accepts the Arabic
 * order (day/month/year), also accepts the year-first form the rest of the console uses, and holds
 * the value as an ISO date so the API never sees a second format.
 *
 * An unreadable date is reported as unreadable rather than passed on as empty. A filter that
 * silently lost its range would widen an audit export without saying so.
 */
export function parseDate(text: string): { iso: string; ok: boolean } {
  const value = (text || "").trim();
  if (!value) return { iso: "", ok: true };
  const real = (y: number, m: number, d: number) => {
    if (m < 1 || m > 12 || d < 1 || d > 31) return false;
    const probe = new Date(Date.UTC(y, m - 1, d));
    return probe.getUTCFullYear() === y && probe.getUTCMonth() === m - 1 && probe.getUTCDate() === d;
  };
  let match = /^(\d{4})-(\d{1,2})-(\d{1,2})$/.exec(value);
  if (match) {
    const [y, m, d] = [Number(match[1]), Number(match[2]), Number(match[3])];
    if (!real(y, m, d)) return { iso: "", ok: false };
    return { iso: `${match[1]}-${String(m).padStart(2, "0")}-${String(d).padStart(2, "0")}`, ok: true };
  }
  match = /^(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{4})$/.exec(value);
  if (match) {
    const [d, m, y] = [Number(match[1]), Number(match[2]), Number(match[3])];
    if (!real(y, m, d)) return { iso: "", ok: false };
    return { iso: `${y}-${String(m).padStart(2, "0")}-${String(d).padStart(2, "0")}`, ok: true };
  }
  return { iso: "", ok: false };
}

/** The ISO value as the field shows it: day/month/year. */
export function showDate(iso: string): string {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec((iso || "").trim());
  return match ? `${match[3]}/${match[2]}/${match[1]}` : iso || "";
}

export default function DateField({
  label,
  value,
  onChange,
  disabled,
}: {
  label: string;
  value: string;
  onChange: (iso: string, ok: boolean) => void;
  disabled?: boolean;
}) {
  const { t } = useLang();
  const [text, setText] = useState(showDate(value));
  const [bad, setBad] = useState(false);

  useEffect(() => {
    setText(showDate(value));
    setBad(false);
  }, [value]);

  function edit(next: string) {
    setText(next);
    const parsed = parseDate(next);
    setBad(!parsed.ok);
    onChange(parsed.iso, parsed.ok);
  }

  return (
    <label style={{ display: "block" }}>
      <span>{label}</span>
      <input
        type="text"
        inputMode="numeric"
        dir="ltr"
        disabled={disabled}
        placeholder={t("day/month/year", "يوم/شهر/سنة")}
        value={text}
        onChange={(event) => edit(event.target.value)}
        style={{
          width: "100%",
          textAlign: "right",
          borderColor: bad ? "var(--danger, #b3261e)" : undefined,
        }}
        aria-invalid={bad}
        aria-label={label}
      />
      {bad && (
        <small style={{ color: "var(--danger, #b3261e)", display: "block", marginTop: 4 }}>
          {t(
            "This date cannot be read. Write it as 30/11/2026 or 2026-11-30.",
            "لا يمكن قراءة هذا التاريخ. اكتبه ٣٠/١١/٢٠٢٦ أو 2026-11-30.",
          )}
        </small>
      )}
    </label>
  );
}
