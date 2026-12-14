/** One place for the product's name and words, so a rename is a one-line change. */
export const BRAND = {
  name: "NetFinMantra",
  /** Split for the wordmark: the second part is drawn in the brand colour. */
  parts: ["NetFin", "Mantra"] as const,
  tagline: "Know your money. Grow your net worth.",
  /** First year of publication, for the copyright notice. */
  since: 2026,
  description:
    "A personal finance assistant for your own bank and fund data: spending, investments, tax and goals, with answers you can check.",
  /** Mark colours: fixed in both themes, so the logo always looks the same. */
  colors: { from: "#6366f1", to: "#3730a3", dot: "#fbbf24", ring: "#4f46e5" },
} as const;
