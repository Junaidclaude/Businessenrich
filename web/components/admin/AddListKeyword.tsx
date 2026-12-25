"use client";

// Keywords page: add a keyword UNDER your category list.
// Business Category (existing or "+ new") › Subcategory (existing or "+ new") › Keyword.
import { useState, useTransition } from "react";
import { addListKeyword, listItems } from "@/app/admin/keywords/actions";

type Opt = { id: string; name: string };
const NEW = "__new__";
const box = "rounded border border-slate-300 bg-white px-2 py-1.5 text-sm";

export default function AddListKeyword({ groups }: { groups: Opt[] }) {
  const [open, setOpen] = useState(false);
  const [group, setGroup] = useState("");
  const [newGroup, setNewGroup] = useState("");
  const [items, setItems] = useState<Opt[]>([]);
  const [item, setItem] = useState("");
  const [newItem, setNewItem] = useState("");
  const [keyword, setKeyword] = useState("");
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [loading, startLoad] = useTransition();
  const [saving, startSave] = useTransition();

  function pickGroup(g: string) {
    setGroup(g); setItem(""); setNewItem(""); setItems([]); setMsg(null);
    if (!g || g === NEW) { if (g === NEW) setItem(NEW); return; }
    startLoad(async () => {
      const r = await listItems(g);
      if (r.error) setMsg({ ok: false, text: r.error });
      else setItems(r.items ?? []);
    });
  }

  function save() {
    setMsg(null);
    const isNewGroup = group === NEW, isNewItem = item === NEW;
    startSave(async () => {
      const r = await addListKeyword({
        keyword,
        group: isNewGroup ? undefined : group,
        newGroup: isNewGroup ? newGroup : undefined,
        item: isNewItem ? undefined : item,
        newItem: isNewItem ? newItem : undefined,
      });
      if (r.error) { setMsg({ ok: false, text: r.error }); return; }
      const x = r.result!;
      setMsg({
        ok: true,
        text: x.existed
          ? `"${keyword}" was already under ${x.item} (${x.group}).`
          : `Added "${keyword}" under ${x.item} (${x.group}).`,
      });
      setKeyword("");
      if (isNewGroup || isNewItem) {
        // the new Business Category / Subcategory now exists: select it, so the next keyword goes to the same place
        if (isNewGroup) { setGroup(x.group); setNewGroup(""); }
        const again = await listItems(x.group);
        setItems(again.items ?? []);
        setItem(x.item); setNewItem("");
      }
    });
  }

  const ready = keyword.trim() && (group === NEW ? newGroup.trim() : group) && (item === NEW ? newItem.trim() : item);

  if (!open) {
    return (
      <button onClick={() => setOpen(true)} className="rounded bg-indigo-600 px-3 py-1.5 text-sm text-white hover:bg-indigo-700">
        + Add keyword
      </button>
    );
  }

  return (
    <div className="w-full space-y-2 rounded-lg border border-indigo-200 bg-indigo-50/40 p-3">
      <div className="flex items-center justify-between">
        <div className="text-sm font-medium text-slate-800">Add a keyword to your category list</div>
        <button onClick={() => setOpen(false)} className="text-xs text-slate-500 hover:underline">Close</button>
      </div>
      <div className="flex flex-wrap items-end gap-2">
        <label className="text-xs text-slate-500">1. Business Category
          <select value={group} onChange={(e) => pickGroup(e.target.value)} className={`${box} mt-1 block w-64`}>
            <option value="">Pick…</option>
            <option value={NEW}>+ New Business Category</option>
            {groups.map((g) => <option key={g.id} value={g.id}>{g.name}</option>)}
          </select>
        </label>
        {group === NEW && (
          <label className="text-xs text-slate-500">New Business Category name
            <input value={newGroup} onChange={(e) => setNewGroup(e.target.value)} maxLength={80}
              placeholder="e.g. Aged Care" className={`${box} mt-1 block w-56`} />
          </label>
        )}

        <span className="pb-2 text-slate-400" aria-hidden="true">›</span>
        <label className="text-xs text-slate-500">2. Subcategory
          <select value={item} onChange={(e) => { setItem(e.target.value); setMsg(null); }} disabled={!group || group === NEW || loading}
            className={`${box} mt-1 block w-64 disabled:bg-slate-100`}>
            <option value="">{loading ? "Loading…" : "Pick…"}</option>
            <option value={NEW}>+ New Subcategory</option>
            {items.map((i) => <option key={i.id} value={i.id}>{i.name}</option>)}
          </select>
        </label>
        {item === NEW && (
          <label className="text-xs text-slate-500">New Subcategory name
            <input value={newItem} onChange={(e) => setNewItem(e.target.value)} maxLength={80}
              placeholder="e.g. Mental Health Clinic" className={`${box} mt-1 block w-56`} />
          </label>
        )}

        <span className="pb-2 text-slate-400" aria-hidden="true">›</span>
        <label className="text-xs text-slate-500">3. Keyword
          <input value={keyword} onChange={(e) => setKeyword(e.target.value)} maxLength={80}
            onKeyDown={(e) => { if (e.key === "Enter" && ready && !saving) save(); }}
            placeholder="e.g. mental health" className={`${box} mt-1 block w-56`} />
        </label>
        <button onClick={save} disabled={!ready || saving}
          className="rounded bg-slate-900 px-3 py-1.5 text-sm text-white disabled:opacity-40">
          {saving ? "Adding…" : "Add"}
        </button>
      </div>
      <p className="text-[11px] text-slate-500">
        The keyword is what the Collect page searches Google for. A business found by it gets this Subcategory
        (only if the business is new; Google&apos;s own category is kept as the Google business tag).
      </p>
      {msg && <div className={`rounded p-2 text-sm ${msg.ok ? "bg-emerald-50 text-emerald-800" : "bg-red-50 text-red-700"}`}>{msg.text}</div>}
    </div>
  );
}
