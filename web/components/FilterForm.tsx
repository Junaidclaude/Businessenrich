import { SOURCES, STATES, type Filters } from "@/lib/filters";

// A plain GET form: the filters go into the URL and the server does the filtering and paging.
export default function FilterForm({ f, categories }: { f: Filters; categories: { final_id: string; name: string }[] }) {
  const box = "rounded border border-slate-300 bg-white px-2 py-1.5 text-sm";
  return (
    <form method="get" action="/" className="flex flex-wrap items-end gap-3 rounded-lg bg-white p-3 shadow-sm">
      <input type="hidden" name="f" value="1" />
      <label className="text-xs text-slate-500">
        Name
        <input name="q" defaultValue={f.q} placeholder="search name…" className={`${box} mt-1 block w-48`} />
      </label>
      <label className="text-xs text-slate-500">
        State
        <select name="state" defaultValue={f.state} className={`${box} mt-1 block`}>
          <option value="">all</option>
          {STATES.map((s) => <option key={s} value={s}>{s}</option>)}
        </select>
      </label>
      <label className="text-xs text-slate-500">
        Source
        <select name="source" defaultValue={f.source} className={`${box} mt-1 block`}>
          <option value="">all</option>
          {SOURCES.map((s) => <option key={s} value={s}>{s}</option>)}
        </select>
      </label>
      <label className="text-xs text-slate-500">
        Final category
        <input name="cat" list="cat-list" defaultValue={f.cat} placeholder="type a name or ID…"
               className={`${box} mt-1 block w-56`} />
        <datalist id="cat-list">
          {categories.map((c) => <option key={c.final_id} value={c.final_id} label={c.name} />)}
        </datalist>
      </label>
      <div className="flex flex-wrap items-center gap-3 pb-1.5 text-sm">
        <label className="flex items-center gap-1">
          <input type="checkbox" name="bl" value="1" defaultChecked={f.businessLike} /> business-like only
        </label>
        <label className="flex items-center gap-1">
          <input type="checkbox" name="email" value="1" defaultChecked={f.hasEmail} /> has email
        </label>
        <label className="flex items-center gap-1">
          <input type="checkbox" name="phone" value="1" defaultChecked={f.hasPhone} /> has phone
        </label>
        <label className="flex items-center gap-1">
          <input type="checkbox" name="website" value="1" defaultChecked={f.hasWebsite} /> has website
        </label>
      </div>
      <div className="flex gap-2 pb-0.5">
        <button type="submit" className="rounded bg-slate-900 px-3 py-1.5 text-sm text-white">Apply</button>
        <a href="/" className="rounded border border-slate-300 px-3 py-1.5 text-sm">Reset</a>
      </div>
    </form>
  );
}
