/** Display helpers for labels that arrive as data (agent `ui` payloads, SQL column names). */

const MINOR = new Set(["a", "an", "and", "as", "at", "by", "for", "in", "of", "on", "or", "per", "the", "to", "vs"]);

/**
 * Title-case a label: "monthly cost" → "Monthly Cost", "total_spent" → "Total Spent",
 * "Spending by category" → "Spending by Category". Words that already carry capitals
 * (HRA, FY, iPhone) are left alone; minor words stay lowercase except at the start.
 */
export function titleCase(text: string): string {
  return text
    .replace(/_/g, " ")
    .split(/(\s+)/)
    .map((word, i) => {
      if (!word.trim() || /[A-Z]/.test(word)) return word;
      if (i > 0 && MINOR.has(word)) return word;
      return word.charAt(0).toUpperCase() + word.slice(1);
    })
    .join("");
}
