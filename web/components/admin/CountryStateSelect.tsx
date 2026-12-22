"use client";

import { useState } from "react";

type Group = { country: string; state: string; locations: number };

// Country + State dropdowns: the state list follows the chosen country at once (no need to press Apply first).
export default function CountryStateSelect({ groups, country, state, box }: {
  groups: Group[]; country: string; state: string; box: string;
}) {
  const [c, setC] = useState(country);
  const [s, setS] = useState(state);
  const countries = [...new Set(groups.map((g) => g.country))];
  const states = groups.filter((g) => g.country === c);
  const count = (cc: string) => groups.filter((g) => g.country === cc).reduce((a, g) => a + g.locations, 0);
  return (
    <>
      <label className="text-xs text-slate-500">Country
        <select name="country" value={c} onChange={(e) => { setC(e.target.value); setS(""); }} className={`${box} mt-1 block`}>
          <option value="">all</option>
          {countries.map((x) => <option key={x} value={x}>{x} ({count(x).toLocaleString()})</option>)}
        </select>
      </label>
      <label className="text-xs text-slate-500">State / region {c ? "" : "(choose a country)"}
        <select name="state" value={s} onChange={(e) => setS(e.target.value)} disabled={!c} className={`${box} mt-1 block min-w-44`}>
          <option value="">all</option>
          {states.map((g) => <option key={g.state} value={g.state}>{g.state} ({g.locations.toLocaleString()})</option>)}
        </select>
      </label>
    </>
  );
}
