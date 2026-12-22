// Keywords in the category tree (from final_categories). Used by the server (placeOf) and KeywordPicker.
// g = level 1 (group), s = level 2 (sub-group, "" = directly under the group), t = keyword text.
export type KwItem = { t: string; g: string; s: string };

export const OWN = "Own keywords";

/** Level 1 / level 2 names for a keyword, from its final category row. */
export function placeOf(fc: {
  origin?: string | null; google_level?: string | null; google_primary?: string | null;
  google_subcategory?: string | null; overture_hierarchy?: string | null; name?: string | null;
} | null): { g: string; s: string } {
  if (!fc) return { g: OWN, s: "" };
  const nice = (x: string) => x.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());
  if (fc.origin === "google_base") {
    if (fc.google_level === "primary") return { g: fc.google_primary || fc.name || "", s: "" };
    if (fc.google_level === "subcategory") return { g: fc.google_primary || "", s: fc.name || "" };
    return { g: fc.google_primary || "", s: fc.google_subcategory || "" };
  }
  const parts = (fc.overture_hierarchy || "").split(" > ").filter(Boolean);
  return { g: `Overture · ${nice(parts[0] ?? "other")}`, s: parts.length > 2 ? nice(parts[1]) : "" };
}
