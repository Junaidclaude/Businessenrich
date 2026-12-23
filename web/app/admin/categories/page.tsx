import CategoriesClient from "@/components/admin/CategoriesClient";
import { loadCategories } from "./actions";

export const dynamic = "force-dynamic";

// Categories: which of OUR categories each Google category text means, and the default for own keywords.
// The layout already checked env, login and admin.
export default async function CategoriesPage() {
  const r = await loadCategories();
  return (
    <main className="space-y-4">
      <header>
        <h1 className="text-2xl font-semibold">Categories</h1>
        <p className="text-sm text-slate-600">
          Every business gets one of our categories. Overture rows get it when they are loaded; Google rows get it here.
        </p>
      </header>
      {r.error && (
        <div className="rounded bg-red-50 p-3 text-sm text-red-700">
          Could not read from Supabase: {r.error}
          {/does not exist|schema cache/i.test(r.error) && <> — have <code>engine/sql/category_1.sql</code> and <code>category_2.sql</code> been run?</>}
        </div>
      )}
      <CategoriesClient initialGoogle={r.data?.google ?? []} initialKeywords={r.data?.keywords ?? []}
        initialTree={r.data?.tree ?? []} />
    </main>
  );
}
