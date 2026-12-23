// Categories page: Google's category text -> OUR category (final_categories). Shared types + small helpers.

export type Suggestion = { final_id: string; name: string; why: string };

/** one Google category text (businesses.google_category) and what it maps to now */
export type GoogleCat = {
  google_category: string;
  businesses: number; // businesses with this Google category
  no_category: number; // of them, still without our category
  auto_set: number; // of them, category set from this Google category (field_sources 'auto: google category')
  final_id: string | null; // what the rule maps it to now (null = needs a choice)
  final_name: string | null;
  method: string | null; // admin choice / google map / overture map / same name
  suggestions: Suggestion[];
};

/** an own keyword (no category of its own) that found Google businesses */
export type KeywordCat = {
  keyword_id: number;
  keyword: string;
  default_category_id: string | null;
  default_name: string | null;
  businesses: number;
  no_category: number;
  suggestions: Suggestion[];
};

/** one node of the category structure (Main > Sub > Category); every node is one of our categories = one keyword */
export type TreeNode = {
  key: string; // "g:<final_id>" (Google list) or "o:<overture path>" (Overture list)
  parent: string | null;
  level: 1 | 2 | 3; // 1 = Main, 2 = Sub, 3 = Category
  name: string;
  final_id: string | null;
  family: "google" | "overture";
  businesses: number; // businesses whose category is exactly this one
  keyword: boolean; // searched on Google (keyword = category); false for places like Airport or School
};

/** what the picker is choosing for */
export type PickTarget =
  | { kind: "google"; text: string; count: number; current: string | null }
  | { kind: "keyword"; id: number; text: string; count: number; current: string | null };

export type ApplyResult = {
  set_new: number; changed: number; by_keyword: number; by_google_category: number; by_keyword_default: number;
  still_empty: number;
  // only from auto_categorize (category_4.sql)
  new_categories?: number; created?: string[]; skipped_texts?: string[]; keyword_defaults?: number;
};

/** one entry per category id, first reason wins (the SQL lists Overture evidence before similar names) */
export function uniqueSuggestions(xs: Suggestion[] | null | undefined): Suggestion[] {
  const seen = new Set<string>();
  return (xs ?? []).filter((s) => s?.final_id && !seen.has(s.final_id) && seen.add(s.final_id));
}

export function applyText(r: ApplyResult | null | undefined): string {
  if (!r) return "";
  const parts = [`${r.set_new + r.changed} business(es) got a category`];
  if (r.new_categories) parts.unshift(`${r.new_categories} new categor${r.new_categories === 1 ? "y" : "ies"} made`);
  if (r.changed) parts.push(`${r.changed} changed`);
  parts.push(`${r.still_empty.toLocaleString("en-US")} still without one`);
  return parts.join(" · ");
}
