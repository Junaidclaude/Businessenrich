import Link from "next/link";
import CategoryMapClient from "@/components/admin/CategoryMapClient";
import { loadCategoryMap } from "./actions";

export const dynamic = "force-dynamic";

// Categories: which of YOUR subcategories (Category list) each Google category text means, and the default per
// search word. The layout already checked env, login and admin. (The old page: components/admin/CategoriesClient.tsx.)
export default async function CategoriesPage() {
  const r = await loadCategoryMap();
  return (
    <main className="space-y-4">
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold">Categories</h1>
          <p className="text-sm text-slate-600">
            Every business gets one subcategory of your category list (Business Category › Subcategory).
          </p>
        </div>
        <Link href="/admin/category-list" className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-sm text-slate-700 hover:bg-slate-50">
          Open the Category list</Link>
      </header>
      {r.error && (
        <div className="rounded bg-red-50 p-3 text-sm text-red-700">
          Could not read from Supabase: {r.error}
          {/does not exist|schema cache|Could not find/i.test(r.error) && <> — has <code>engine/sql/category_list_3.sql</code> been run?</>}
        </div>
      )}
      {r.data && <CategoryMapClient initial={r.data} />}
    </main>
  );
}
