import { SOURCE_STYLE, avatarColor, safeUrl } from "@/lib/companies";

// Small shared pieces of the Companies list and the Company profile (server-rendered).

export function Avatar({ name, size = "h-9 w-9 text-sm" }: { name: string; size?: string }) {
  const letter = (name.match(/\p{L}|\p{N}/u)?.[0] ?? "?").toUpperCase();
  return <span className={`flex shrink-0 items-center justify-center rounded-lg font-semibold ${size} ${avatarColor(name)}`}>{letter}</span>;
}

export function SourceBadge({ source, short = false }: { source: string; short?: boolean }) {
  const label = source === "both" ? (short ? "Both" : "Google + Overture") : source === "google" ? "Google" : "Overture";
  return <span title={source === "both" ? "Google + Overture (merged)" : undefined}
               className={`whitespace-nowrap rounded-full px-2 py-0.5 text-[11px] font-semibold ring-1 ${SOURCE_STYLE[source] ?? "bg-slate-50 ring-slate-200"}`}>{label}</span>;
}

const SOCIAL: Record<string, { label: string; cls: string }> = {
  facebook: { label: "f", cls: "bg-[#1877f2] text-white" },
  instagram: { label: "ig", cls: "bg-gradient-to-br from-amber-400 via-pink-500 to-violet-600 text-white" },
  linkedin: { label: "in", cls: "bg-[#0a66c2] text-white" },
  x: { label: "𝕏", cls: "bg-black text-white" },
  youtube: { label: "▶", cls: "bg-[#ff0000] text-white" },
  pinterest: { label: "P", cls: "bg-[#e60023] text-white" },
};

/** One small round icon per platform (first link of each), opens the profile in a new tab. */
export function SocialIcons({ links }: { links: { platform: string; url: string }[] }) {
  const first = new Map<string, string>();
  for (const l of links) if (!first.has(l.platform) && safeUrl(l.url)) first.set(l.platform, l.url);
  if (!first.size) return <span className="text-slate-300">—</span>;
  return (
    <span className="flex gap-1">
      {[...first].map(([p, url]) => {
        const s = SOCIAL[p] ?? { label: p.slice(0, 2), cls: "bg-slate-200 text-slate-700" };
        return (
          <a key={p} href={url} target="_blank" rel="noopener noreferrer" title={`${p}: ${url}`}
             className={`relative z-10 flex h-5 w-5 items-center justify-center rounded-full text-[9px] font-bold ${s.cls}`}>{s.label}</a>
        );
      })}
    </span>
  );
}

export function Stars({ rating, count }: { rating: number | null; count?: number | null }) {
  if (rating == null) return <span className="text-slate-300">—</span>;
  return (
    <span className="whitespace-nowrap">
      <span className="text-amber-500">★</span> <b className="font-medium">{Number(rating).toFixed(1)}</b>
      {count != null && <span className="text-xs text-slate-400"> ({Number(count).toLocaleString()})</span>}
    </span>
  );
}
