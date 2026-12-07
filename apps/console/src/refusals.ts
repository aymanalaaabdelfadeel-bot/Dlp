import templates from "./refusals.json";

/**
 * Arabic for the refusals that carry a value.
 *
 * A refusal built from a value cannot be looked up by its English text, so the API sends a stable
 * code and the values that filled it (see services/management/app/refusals.py) and the sentence is
 * written here from the code. A code with no entry, or a template asking for a value the API did not
 * send, falls back to the sentence the server wrote: a half-filled dictionary never shows a sentence
 * with a hole in it.
 */
const arabic: Record<string, string> = templates;

export function refusalMessage(
  code: string,
  values: Record<string, unknown>,
): string {
  const template = arabic[code];
  if (!template) return "";
  let complete = true;
  const sentence = template.replace(/\{([a-z_]+)\}/g, (placeholder, name: string) => {
    if (!(name in values)) {
      complete = false;
      return placeholder;
    }
    return isolate(values[name]);
  });
  return complete ? sentence : "";
}

/**
 * A value keeps its own direction inside the Arabic sentence. A number the API computed reads in the
 * console's own digits; a path, a hostname, a phone number or a code is isolated instead, so it stays
 * left to right and does not drag the sentence around it.
 */
function isolate(value: unknown): string {
  if (typeof value === "number") return toArabicDigits(String(value));
  const text = value === null || value === undefined ? "" : String(value);
  if (!text) return "";
  if (/[\u0600-\u06FF]/.test(text)) return text;
  return `\u2068${text}\u2069`;
}

function toArabicDigits(text: string): string {
  return text.replace(/[0-9]/g, (digit) => String.fromCharCode(0x0660 + Number(digit)));
}
