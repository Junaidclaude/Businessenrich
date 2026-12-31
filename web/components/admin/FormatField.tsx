"use client";

import { useState } from "react";
import PatternBuilder from "./PatternBuilder";

// Company email formats > the format: an address you know there (with its owner's name), a format written by hand,
// or one made by choosing its parts (PatternBuilder), which writes it into the box.

export default function FormatField({ className }: { className: string }) {
  const [value, setValue] = useState("");
  const [build, setBuild] = useState(false);
  return (
    <div className="space-y-1">
      <div className="flex gap-1">
        <input name="example" required value={value} onChange={(e) => setValue(e.target.value)} className={className}
               placeholder="jane.smith@shop.com.au or first.last" autoComplete="off" />
        <button type="button" onClick={() => setBuild(!build)}
                className="shrink-0 rounded-lg border border-slate-200 px-2 text-xs font-medium text-slate-600 hover:bg-slate-50">
          {build ? "Close" : "Choose parts"}
        </button>
      </div>
      {build && (
        <div className="rounded-md border border-slate-200 bg-slate-50 p-2 normal-case tracking-normal">
          <PatternBuilder action="Use" modes={["parts", "known"]} onPick={(k) => { setValue(k); setBuild(false); }} />
        </div>
      )}
    </div>
  );
}
