// Admin > Email check > Find email: from a company's website and a person's first / last name, make the usual
// address patterns. They are checked as an ordinary verify list (email_verify_emails): the email checker asks the
// domain's mail server about each one (no email is sent) and tests a made-up address to spot accept-all servers.
// The guesses live only in that list; nothing is written to the companies.
//
// The ORDER of the patterns is the answer when the server says yes to every address (accept-all), so it is learned:
//   1. the domain's own pattern   addresses already known at that domain: our database, earlier finds (verified),
//                                 your feedback (worked / bounced) and the company's own contact / about / team pages
//   2. our data                   how often each pattern is used across all the business emails we hold
//   3. a fixed order              first.last, first, flast … when nothing else is known
// engine/sql/email_check_11.sql stores each search (email_finder_searches) and the feedback (email_finder_feedback).

/** the label of a find job; FindTab lists the jobs whose label starts with it */
export const FIND_PREFIX = "Find: ";

/** free / big mail providers: a person's address there cannot be guessed from the company, and asking Gmail about
 *  a dozen made-up names is pointless */
const FREE = new Set([
  "gmail.com", "googlemail.com", "yahoo.com", "yahoo.com.au", "ymail.com", "hotmail.com", "hotmail.co.uk", "outlook.com",
  "outlook.com.au", "live.com", "live.com.au", "msn.com", "icloud.com", "me.com", "aol.com", "proton.me", "protonmail.com",
  "bigpond.com", "bigpond.net.au", "optusnet.com.au", "gmx.com", "zoho.com", "yandex.com", "mail.com", "xtra.co.nz",
]);

/** "https://www.Shop.com.au/contact" | "shop.com.au" | "jane@shop.com.au" -> "shop.com.au" ('' = not a domain) */
export function domainOf(input: string): string {
  let s = input.trim().toLowerCase();
  if (s.includes("@") && !s.includes("/")) s = s.split("@").pop() ?? "";
  s = s.replace(/^[a-z][a-z0-9+.-]*:\/\//, "").split(/[/?#:]/)[0].replace(/^www\d?\./, "").replace(/\.$/, "");
  return /^(?=.{4,253}$)([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$/.test(s) ? s : "";
}

export const isFreeDomain = (d: string) => FREE.has(d);

/** "José-Luis" -> ["jose", "luis"]; "van der Berg" -> ["van", "der", "berg"] (letters only, accents removed) */
export function nameParts(name: string): string[] {
  return name.normalize("NFKD").replace(/[\u0300-\u036f]/g, "").toLowerCase().split(/[^a-z]+/).filter(Boolean);
}

/** the patterns in the fixed order (used when nothing better is known). A pattern is written with the parts first,
 *  middle, last (the whole name), f / m / l (its first letter), f3 / l2 (its first 3 / 2 letters, any number), fe /
 *  le3 (its last letter / last 3 letters), f[2-3] (its letters 2 to 3), {yyyy} {yy} {mm} {dd} (the birth date),
 *  {au} (that text) and the separators . _ - : any such combination works ("f.l.last", "last_f", "f2l2", "f2.le4" =
 *  ja.mith, "first.m.last", "firstlast{yy}"), so the admin can add their own (FindCombos, PatternBuilder). */
export const PATTERN_KEYS = [
  "first.last", "first", "flast", "firstlast", "f.last", "first_last", "firstl", "first.l", "last", "last.first", "lastf",
  "first-last", "lastfirst",
];
/** formats seen at companies, to choose from (PatternBuilder > Known rules): the usual ones, then rarer ones */
export const KNOWN_RULES = [
  ...PATTERN_KEYS, "f_last", "f-last", "first_l", "l.first", "lfirst", "last_first", "last.f", "fl", "f.l.last", "f2l2", "f3l3",
  "first.l2", "f2last",
];
/** a format saved for a company (Company email formats), offered under Known rules */
export type SavedFormat = { pattern: string; domain: string; verified: boolean };

/** most parts in one format (names, birth date, text) */
export const MAX_PARTS = 6;
/** most patterns in one search (each one is an address the mail server is asked about) */
export const MAX_PATTERNS = 20;

const PART = /^(first|middle|last|\{[a-z0-9]{1,10}\}|[fml]\[\d{1,2}-\d{1,2}\]|[fml]e?\d{0,2}|[._-])/;
const SEP = new Set([".", "_", "-"]);
/** {yyyy} 1985, {yy} 85, {mm} 07, {dd} 04: the person's birth date; any other {text} is that text */
const BIRTH = new Set(["yyyy", "yy", "mm", "dd"]);
const WORD = { f: "first", m: "middle", l: "last" } as const;
export type NameKey = keyof typeof WORD;

/** one name part of a pattern: which name, letters from the end or the start, how many (0 = the whole name);
 *  from = letters from this one (1 = the first) */
export type Part = { name: NameKey; end: boolean; n: number; from?: number };

/** "le3" -> { name: l, end, n: 3 }; "first" -> n 0; "m[2-3]" -> { m, n: 2, from: 2 }; null = not a name part */
export function partOf(t: string): Part | null {
  if (t === "first" || t === "middle" || t === "last") return { name: t[0] as NameKey, end: false, n: 0 };
  const r = /^([fml])\[(\d+)-(\d+)\]$/.exec(t);
  if (r) {
    const a = Number(r[2]), b = Number(r[3]);
    return a >= 1 && b >= a && b <= 20 ? { name: r[1] as NameKey, end: false, n: b - a + 1, from: a } : null;
  }
  const m = /^([fml])(e?)(\d*)$/.exec(t);
  return m ? { name: m[1] as NameKey, end: m[2] === "e", n: Number(m[3] || 1) } : null;
}

/** the part written the standard way: { f, start, 1 } -> "f", { l, end, 3 } -> "le3", n 0 -> "first" / "last",
 *  { m, n 2, from 2 } -> "m[2-3]" */
export function partKey(p: Part): string {
  if (!p.n) return WORD[p.name];
  if (p.from && p.from > 1) return `${p.name}[${p.from}-${p.from + p.n - 1}]`;
  return p.name + (p.end ? "e" : "") + (p.n === 1 ? "" : String(p.n));
}

/** the letters of a name a part takes ('' = the name is too short for letters from that one on) */
const take = (p: Part, w: string) =>
  (!p.n ? w : p.from && p.from > 1 ? w.slice(p.from - 1, p.from - 1 + p.n) : p.end ? w.slice(-p.n) : w.slice(0, p.n));

/** "f.l.last" -> ["f", ".", "l", ".", "last"]; null = not a pattern (1..6 parts with at least one name, a
 *  separator only between two) */
export function patternParts(key: string): string[] | null {
  let s = key.toLowerCase().replace(/\s+/g, "");
  if (!s || s.length > 40) return null;
  const out: string[] = [];
  while (s) {
    const m = PART.exec(s);
    if (!m) return null;
    s = s.slice(m[1].length);
    if (SEP.has(m[1]) || m[1][0] === "{") { out.push(m[1]); continue; }
    const p = partOf(m[1]);
    if (!p || (p.n !== 0 && (p.n < 1 || p.n > 20)) || (!p.n && !(m[1] in NAME_OF))) return null;
    out.push(partKey(p));                                    // f1 -> f, le1 -> le, f[1-2] -> f2
  }
  const parts = out.filter((t) => !SEP.has(t));
  const sepOk = out.every((t, i) => !SEP.has(t) || (i > 0 && i < out.length - 1 && !SEP.has(out[i + 1])));
  return parts.length >= 1 && parts.length <= MAX_PARTS && parts.some((t) => partOf(t)) && sepOk ? out : null;
}
const NAME_OF: Record<string, NameKey> = { first: "f", middle: "m", last: "l" };

const NAME_WORDS = { f: "first name", m: "middle name", l: "last name" } as const;
const BIRTH_WORDS: Record<string, string> = { yyyy: "birth year", yy: "birth year (2 digits)", mm: "birth month", dd: "birth day" };

/** a format in words: "f2.le4" -> "first name 2 letters · . · last name last 4 letters" */
export function describePattern(key: string): string {
  const parts = patternParts(key);
  if (!parts) return key;
  return parts.map((t) => {
    if (t[0] === "{") return BIRTH_WORDS[t.slice(1, -1)] ?? `"${t.slice(1, -1)}"`;
    const p = partOf(t);
    if (!p) return t;
    const name = NAME_WORDS[p.name];
    if (!p.n) return name;
    if (p.from && p.from > 1) return `${name} letters ${p.from} to ${p.from + p.n - 1}`;
    return `${name} ${p.end ? "last " : ""}${p.n} letter${p.n === 1 ? "" : "s"}`;
  }).join(" · ");
}

/** the pattern written the standard way ('' = not a pattern): " First.Last " -> "first.last" */
export const cleanPattern = (key: string) => patternParts(key)?.join("") ?? "";

/** what a person has besides a first and last name: m = the middle name, birth = 'YYYY-MM-DD' */
export type NameExtra = { m?: string; birth?: string };

/** the local part for first / last (letters only); '' = the pattern needs a name part or birth date the person has
 *  not got (or one too short for the letters asked) */
export function makeLocal(key: string, f: string, l: string, x: NameExtra = {}): string {
  const parts = patternParts(key);
  if (!parts || !f) return "";
  const words: Record<NameKey, string> = { f, m: x.m ?? "", l };
  const b = /^(\d{4})-(\d{2})-(\d{2})/.exec(x.birth ?? "");
  const out: string[] = [];
  for (const t of parts) {
    if (SEP.has(t)) { out.push(t); continue; }
    if (t[0] === "{") {
      const k = t.slice(1, -1);
      if (!BIRTH.has(k)) { out.push(k); continue; }
      if (!b) return "";
      out.push(k === "yyyy" ? b[1] : k === "yy" ? b[1].slice(2) : k === "mm" ? b[2] : b[3]);
      continue;
    }
    const p = partOf(t)!;
    const v = words[p.name] ? take(p, words[p.name]) : "";
    if (!v) return "";
    out.push(v);
  }
  return out.join("").slice(0, 64);
}

/** the middle name of a full name: the first word between the first and the last name ('' = none).
 *  "Sam Jo Lee Porter" -> "jo" */
export function middleOf(full: string, first: string, last: string): string {
  const parts = nameParts(full).filter((w) => !NOT_NAME.has(w));
  const f = nameParts(first).join(""), l = nameParts(last).join("");
  const i = parts.indexOf(f), j = parts.lastIndexOf(l);
  return f && l && i >= 0 && j > i + 1 ? parts[i + 1] : "";
}

/** words in a full name that are no name (titles, degrees, pronouns) */
const NOT_NAME = new Set(["dr", "mr", "mrs", "ms", "miss", "prof", "jr", "sr", "phd", "mba", "md", "cpa", "she", "her", "hers", "he", "him", "his", "they", "them"]);

/** the other first / last name pairs of a full name with middle parts, at most 3: Sam Jo Lee Porter -> [sam lee]
 *  (first + a middle part: in Spanish names the own surname), [jo porter] (the middle name used as the first),
 *  [sam leeporter] (both surnames). [] = no middle part. Asked in the second check (lib/peopleEmail.ts). */
export function otherNames(full: string, first: string, last: string): [string, string][] {
  const parts = nameParts(full).filter((w) => w.length > 1 && !NOT_NAME.has(w));
  const f = nameParts(first).join(""), l = nameParts(last).join("");
  const i = parts.indexOf(f), j = parts.lastIndexOf(l);
  if (!f || !l || i < 0 || j <= i + 1) return [];
  const mid = parts.slice(i + 1, j);
  const pairs: [string, string][] = [[f, mid[mid.length - 1]], [mid[0], l], [f, mid[mid.length - 1] + l]];
  return pairs.filter(([a, b], k) => pairs.findIndex(([c, d]) => c === a && d === b) === k);
}

/** most variants of a short code asked besides the code itself */
export const CODE_VARIANTS = 7;

/**
 * A format made only of short parts (f2l2, f3l1: a code like sapo@) is given to people by the company, and when two
 * people would get the same code one of them gets other letters of the name (saps@ for Sam Porter, not sapo@). These
 * are those other codes, most likely first: each part keeps the name's first letter and takes later letters, the
 * last name's part changed first, then the first name's, then both. [] = not such a format.
 */
export function codeVariants(key: string, first: string, last: string, max = CODE_VARIANTS): string[] {
  const parts = patternParts(key);
  if (!parts || !codeLike(parts)) return [];
  const f = nameParts(first).join(""), l = nameParts(last).join("");
  if (!f || !l) return [];
  // the ways to write one part: the name's first letter + (n - 1) later letters in order, the usual one first
  const ways = (w: string, n: number): string[] => {
    const out = new Set<string>([w.slice(0, n)]);
    const pick = (from: number, got: string) => {
      if (got.length === n) { out.add(got); return; }
      for (let i = from; i < w.length; i++) pick(i + 1, got + w[i]);
    };
    pick(1, w[0]);
    return [...out];
  };
  const opts = parts.map((t) => ways(t[0] === "f" ? f : l, Number(t[1])));
  const usual = opts.map((o) => o[0]).join("");
  const out = new Set<string>();
  const add = (pick: (o: string[], i: number) => string[]) => {
    const lists = opts.map(pick);
    const walk = (i: number, got: string) => {
      if (i === lists.length) { if (got !== usual) out.add(got); return; }
      for (const x of lists[i]) walk(i + 1, got + x);
    };
    walk(0, "");
  };
  add((o, i) => (parts[i][0] === "l" ? o : [o[0]]));           // the last name's letters changed
  add((o, i) => (parts[i][0] === "f" ? o : [o[0]]));           // the first name's letters changed
  add((o) => o);                                               // both
  return [...out].slice(0, max);
}

/** most formats next to a taught one that are asked with it */
export const NEAR_MAX = 4;

/**
 * The formats next to a company's format (not a code: codeVariants), asked with it because a company that writes
 * jane.smith@ often writes some of its people another way (two Jane Smiths, an old address): one name part written as
 * its letter or in full (first.last -> f.last, first.l), or another separator (first_last, firstlast).
 */
export function nearPatterns(key: string, max = NEAR_MAX): string[] {
  const parts = patternParts(key);
  if (!parts || codeLike(parts)) return [];
  const swap: Record<string, string> = { first: "f", last: "l", f: "first", l: "last" };
  const out = new Set<string>();
  parts.forEach((t, i) => {
    if (swap[t]) out.add(cleanPattern([...parts.slice(0, i), swap[t], ...parts.slice(i + 1)].join("")));
  });
  const names = parts.filter((t) => !SEP.has(t));
  if (names.length === 2) for (const sep of ["", ".", "_"]) out.add(cleanPattern(names.join(sep)));
  if (key === "first") for (const p of ["firstl", "first.l", "flast"]) out.add(p);    // jane@ taken: janes@, jane.s@
  out.delete(cleanPattern(key));
  out.delete("");
  return [...out].filter((p) => !/^[fl]+$/.test(p.replace(/[._-]/g, ""))).slice(0, max);   // not just letters (j.s@)
}

/** a format of short parts only (f2l2, f3l1): a code the company gives */
const codeLike = (parts: string[]) => parts.every((t) => /^[fl][2-4]$/.test(t));

/** the example person's middle name and birth date (Jane Ann Smith, 4 July 1985) */
export const EXAMPLE_EXTRA: NameExtra = { m: "ann", birth: "1985-07-04" };

/** pattern -> how the address looks for Jane Smith ("first.last" -> "jane.smith@") */
export const patternExample = (p: string, first = "jane", last = "smith") => (makeLocal(p, first, last, EXAMPLE_EXTRA) || p) + "@";

/** the patterns to use from the form's list ("first.last,flast,f.l.last"): the valid ones, no doubles, at most
 *  MAX_PATTERNS. Nothing sent (an old form) = the 13 usual ones. */
export function patternList(text: string | null | undefined): string[] {
  if (text == null || text === "") return PATTERN_KEYS;
  return [...new Set(text.split(",").map(cleanPattern).filter(Boolean))].slice(0, MAX_PATTERNS);
}

export type Candidate = { email: string; pattern: string };

/** the addresses to check, in the given pattern order (default: the fixed order), no doubles. Without a last name
 *  only the patterns that do not need one (first@). */
export function candidates(first: string, last: string, domain: string, order: string[] = PATTERN_KEYS,
                           x: NameExtra = {}): Candidate[] {
  const f = nameParts(first).join("");
  const l = nameParts(last).join("");
  if (!f || !domain) return [];
  const out = new Map<string, string>();
  for (const pattern of order) {
    const local = makeLocal(pattern, f, l, x);
    if (local && !out.has(local)) out.set(local, pattern);
  }
  return [...out].map(([local, pattern]) => ({ email: `${local}@${domain}`, pattern }));
}

/** any pattern (up to 4 name parts) that makes this local part from f / l, simplest first ('' = none) */
function anyPattern(local: string, f: string, l: string): string {
  // simplest first: whole names and first letters, then the first letters of a name (2, 3 ...), then its last ones
  const vals: [string, string][] = [["first", f], ["last", l], ["f", f[0] ?? ""], ["l", l[0] ?? ""]];
  for (let n = 2; n < 9; n++) for (const [k, w] of [["f", f], ["l", l]] as const) if (w.length > n) vals.push([k + n, w.slice(0, n)]);
  for (let n = 1; n < 9; n++) for (const [k, w] of [["f", f], ["l", l]] as const) if (w.length > n) vals.push([partKey({ name: k, end: true, n }), w.slice(-n)]);
  const walk = (rest: string, names: number, prev: string, most: number): string | null => {
    if (!rest) return names ? "" : null;
    if (names < most) {
      for (const [k, v] of vals) {
        if (v && rest.startsWith(v)) {
          const tail = walk(rest.slice(v.length), names + 1, k, most);
          if (tail !== null) return k + tail;
        }
      }
    }
    if (names && !SEP.has(prev) && SEP.has(rest[0])) {
      const tail = walk(rest.slice(1), names, rest[0], most);
      if (tail !== null && tail !== "") return rest[0] + tail;
    }
    return null;
  };
  // the fewest parts first: "rter" of Porter is le4, not le + le3
  for (let most = 1; most <= 4; most++) {
    const p = walk(local, 0, "", most);
    if (p) return p;
  }
  return "";
}

/** the pattern of an address of THIS person: every split of the name into first / last is tried ("Mary Ann Lee");
 *  the 13 usual patterns first, then any other combination of the parts ("f.l.last"). '' = none. */
export function patternOf(local: string, first: string, last: string): string {
  const words = [...nameParts(first), ...nameParts(last)];
  const lc = local.toLowerCase();
  const splits = Array.from({ length: words.length }, (_, i) => [words.slice(0, i + 1).join(""), words.slice(i + 1).join("")]);
  for (const [f, l] of splits) for (const p of PATTERN_KEYS) if (makeLocal(p, f, l) === lc) return p;
  for (const [f, l] of splits) {
    const p = anyPattern(lc, f, l);
    if (p && makeLocal(p, f, l) === lc) return p;
  }
  return "";
}

// --- the pattern of an address whose owner is not known ------------------------------------------------------------

/** role / business words: such an address says nothing about how people's addresses are written */
const ROLE = new Set(`
info information admin administration administrator office contact contactus enquiries enquiry inquiries inquiry hello
hi hey sales support help helpdesk service services customerservice customercare care accounts account accounting
billing invoices invoice finance payments reception frontdesk bookings booking book reservations reserve appointments
appointment mail email team staff hr jobs careers career recruitment recruiting marketing media press pr news
newsletter events orders order shop store retail wholesale trade manager management general gm studio clinic practice
practicemanager feedback complaints privacy legal compliance it tech webmaster web website online social community
fundraising donations donate volunteer volunteers membership members partners partnerships enrol enrolments
enrollments admissions school library rentals leasing property propertymanagement abuse security operations ops
dispatch warehouse projects quotes quote estimates bookkeeping payroll communications comms noreply customer main
director directors owner accountsreceivable accountspayable workshop parts
`.split(/\s+/).filter(Boolean));

/** common first names (to read jane@ / janes@ / janesmith@ without knowing the person) */
const FIRST_NAMES = new Set(`
aaron abbey abby abdul adam adrian agnes ahmed aidan aiden alan albert alex alexander alexandra alexis ali alice alicia
alison allan amanda amber amelia amir amit amy ana andre andrea andrew andy angela angus anil anita ann anna anne annie
anthony anton april arjun arthur ashley ashok audrey austin ava barbara barry beau belinda ben benjamin bernard beth
bethany betty bill blake bob bonnie brad bradley brandon brendan brenda brett brian bridget brittany brooke bruce bryan
caitlin callum calvin cameron camilla carl carla carlos carmen carol caroline carolyn casey cassandra catherine cathy
chad charles charlie charlotte chelsea cheryl chloe chris christian christina christine christopher claire clara clare
claudia clint cody colin connor craig cristina cynthia dale damian damien dan dana daniel daniela danielle danny darren
dave david dean deb debbie deborah denise dennis derek desmond diana diane dimitri dinesh dominic don donna doug
douglas dylan eddie edward eileen elaine eleanor elena elijah elizabeth ella ellen ellie emily emma eric erica
erin ethan eva evan evelyn fatima felicity felix fiona frank fred freya gabriel gail gary gavin gemma geoff geoffrey
george georgia gerard gina glen glenn gloria grace graeme graham grant greg gregory hamish hannah harry harvey hayden
heather helen henry holly hugh hugo ian imogen isaac isabel isabella isla jack jackie jackson jacob jade jake james
jamie jan jane janet janice jarrod jasmine jason jay jayden jean jeff jeffrey jenna jennifer jenny jeremy jesse jessica
jill jim joan joanne jodie joe joel john johnny jon jonathan jordan jose joseph josh joshua joy joyce judith judy
julia julian julie justin kara karen kate katherine kathleen kathryn kathy katie kay kayla keith kelly ken kendall
kenneth kerry kevin kieran kim kimberley kirsty kris kristen kumar kylie lachlan laura lauren lawrence leah lee leigh
leo leon lewis liam lily linda lindsay lisa liz logan lorraine louis louise lucas lucy luke lydia lynda lynn madeleine
madison maggie malcolm mandy manoj marcus margaret maria marie marilyn mark martin mary mason matt matthew max maya
megan mel melanie melissa mia michael michelle mick mike mitchell mohamed mohammed molly monica morgan muhammad nadia
nancy naomi natalie natasha nathan neil nicholas nick nicola nicole nigel nina noah norman oliver olivia omar oscar
owen paige pam pamela patricia patrick paul paula pauline penny pete peter phil philip phillip phoebe pooja priya
rachael rachel rahul raj rajesh ralph ravi ray raymond rebecca renee rhys richard rick rob robert robin rod rodney
roger ronald rose ross ruby russell ruth ryan sally sam samantha samuel sandra sara sarah scott sean shane shannon
sharon shaun shawn sheila shelley sherry simon sofia sonia sophie stacey stephanie stephen steve steven stuart sue
susan suzanne sylvia tamara tania tanya tara ted terry tess thomas tim timothy tina toby todd tom tony tracey tracy
travis trent trevor troy tyler valerie vanessa veronica vicki victor victoria vijay vincent vivian wayne wendy will
william xavier yvonne zac zach zachary zoe
`.split(/\s+/).filter(Boolean));

/** the first name an address starts with (the longest), '' = none */
function nameAtStart(t: string): string {
  for (let k = Math.min(t.length, 12); k >= 3; k--) if (FIRST_NAMES.has(t.slice(0, k))) return t.slice(0, k);
  return "";
}

/**
 * The pattern an address at a company shows when its owner is not known, with how sure that reading is (w, 0..1).
 * null = it tells nothing (a role address, a word, digits). "jane.smith" -> first.last; "j.smith" -> f.last;
 * "jane" -> first; "janes" -> firstl; "janesmith" -> firstlast (only with a known first name at the start).
 */
export function shapeOf(local: string): { p: string; w: number } | null {
  const t = local.toLowerCase();
  if (ROLE.has(t) || /\d/.test(t)) return null;
  const two = /^([a-z]+)([._-])([a-z]+)$/.exec(t);
  if (two) {
    const [, a, sep, b] = two;
    if (ROLE.has(a) || ROLE.has(b)) return null;
    if (sep === ".") {
      if (a.length === 1 && b.length >= 2) return { p: "f.last", w: 1 };
      if (b.length === 1 && a.length >= 2) return { p: "first.l", w: 1 };
      if (a.length < 2 || b.length < 2) return null;
      return FIRST_NAMES.has(b) && !FIRST_NAMES.has(a) ? { p: "last.first", w: 0.8 } : { p: "first.last", w: 1 };
    }
    if (a.length < 2 || b.length < 2) return null;
    return { p: sep === "_" ? "first_last" : "first-last", w: 1 };
  }
  if (!/^[a-z]{3,20}$/.test(t)) return null;
  const n = nameAtStart(t);
  if (!n) return null;
  const rest = t.slice(n.length);
  if (!rest) return { p: "first", w: 1 };
  if (rest.length === 1) return { p: "firstl", w: 0.7 };
  if (rest.length >= 3 && !ROLE.has(rest)) return { p: "firstlast", w: 0.5 };
  return null;
}

// --- putting it together ----------------------------------------------------------------------------------------------

/** an address known at the domain and its pattern. src: db = our collected emails, find = an earlier find the mail
 *  server confirmed, feedback = marked by hand (bad = bounced), site = found on the company's own pages now,
 *  public = a public profile exists for that exact address (via: gravatar / pgp; no email is sent to find it),
 *  taught = the company's format taught by hand (Find email > Teach the format; e is only a label, no address) */
export type Known = { e: string; src: "db" | "find" | "feedback" | "site" | "public" | "taught"; p: string; bad?: boolean; via?: string };

const SURE = { taught: 5, feedback: 3, find: 2, public: 2, site: 1, db: 1 } as const;

/** the domain's pattern weights; a pattern that bounced here is strongly negative */
export function domainWeights(known: Known[]): Record<string, number> {
  const w: Record<string, number> = {};
  for (const k of known) {
    if (!k.p) continue;
    const sure = k.src === "site" || k.src === "db" ? (shapeOf(k.e.split("@")[0])?.w ?? 0) : 1;
    w[k.p] = (w[k.p] ?? 0) + (k.bad ? -10 : SURE[k.src] * sure);
  }
  return w;
}

/** a base weight per pattern, added to our data: flast@ (jsmith@) cannot be read from an address without knowing
 *  whose it is, so our data alone would rank it far too low */
const BASE: Record<string, number> = {
  "first.last": 6, first: 5, flast: 5, firstlast: 3, "f.last": 2.5, first_last: 1.5, firstl: 1.5, "first.l": 1, last: 1,
};

/** how likely a pattern is from our data alone (square root of its count, so one very common pattern does not take
 *  everything, plus the base weight) */
const share = (global: Record<string, number>, p: string) => Math.sqrt(Math.max(0, global[p] ?? 0)) + (BASE[p] ?? 0.5);

/** the pattern order: the domain's own first (bounced ones last), then our data, then the fixed order */
export function orderPatterns(domain: Record<string, number>, global: Record<string, number>, keys: string[] = PATTERN_KEYS): string[] {
  const score = (p: string, i: number) => (domain[p] ?? 0) * 1000 + share(global, p) - i * 0.001;
  return keys.map((p, i) => [p, score(p, i)] as const).sort((a, b) => b[1] - a[1]).map(([p]) => p);
}

/** the domain's pattern and where it comes from ('' = not known): "2 addresses on its website, 1 that worked" */
export function domainGuess(known: Known[]): { guess: string; why: string } {
  const best = Object.entries(domainWeights(known)).filter(([, v]) => v > 0).sort((a, b) => b[1] - a[1])[0];
  if (!best) return { guess: "", why: "" };
  const of = known.filter((k) => k.p === best[0] && !k.bad);
  const count = (src: Known["src"], one: string, many: string) => {
    const c = of.filter((k) => k.src === src).length;
    return c ? `${c} ${c === 1 ? one : many}` : "";
  };
  const why = [
    of.some((k) => k.src === "taught") ? "taught by hand" : "",
    count("feedback", "address that worked", "addresses that worked"),
    count("public", "address with a public profile", "addresses with a public profile"),
    count("find", "address the mail server confirmed", "addresses the mail server confirmed"),
    count("site", "address on its website", "addresses on its website"),
    count("db", "address in our data", "addresses in our data"),
  ].filter(Boolean).join(", ");
  return { guess: best[0], why };
}

/**
 * The chance (0..100) that each guess is the person's address when the mail server cannot tell (accept-all, no
 * answer). patterns = the patterns of those guesses ('' = not one of ours). The domain's own pattern gets 60..90
 * (more and surer addresses showing it = more); the rest is shared by how often each pattern is used in our data
 * (share: square root plus a base weight). A pattern that bounced on this domain gets 0.
 * At least 10 is always left for "none of these" (another format, or the person is not there).
 */
export function guessScores(patterns: string[], known: Known[], global: Record<string, number>): number[] {
  const dw = domainWeights(known);
  const ok = (p: string) => !!p && (dw[p] ?? 0) >= 0;
  const best = Object.entries(dw).filter(([p, v]) => v > 0 && patterns.includes(p)).sort((a, b) => b[1] - a[1])[0]?.[0] ?? "";
  const top = best ? Math.min(90, 45 + 15 * dw[best]) : 0;
  const rest = best ? Math.max(0, 90 - top) : 85;
  const others = patterns.filter((p) => ok(p) && p !== best);
  const sum = others.reduce((a, p) => a + share(global, p), 0) || 1;
  return patterns.map((p) => (p === best && best ? Math.round(top) : ok(p) ? Math.min(50, Math.round((rest * share(global, p)) / sum)) : 0));
}

/** "Find: Jane Smith @ shop.com.au" */
export function findLabel(first: string, last: string, domain: string) {
  return `${FIND_PREFIX}${[first, last].map((s) => s.replace(/\s+/g, " ").trim()).filter(Boolean).join(" ")} @ ${domain}`.slice(0, 80);
}

// --- the company's own pages -------------------------------------------------------------------------------------------

const UA = "businessenrich-finder/0.1 (reads a company's public contact pages for its email format; obeys robots.txt; max 8 pages)";
const PAGES = ["/", "/contact", "/contact-us", "/about", "/about-us", "/team", "/our-team", "/staff"];

async function getText(url: string, ms: number): Promise<string> {
  try {
    const res = await fetch(url, { headers: { "User-Agent": UA, Accept: "text/html,text/plain" }, redirect: "follow",
                                   signal: AbortSignal.timeout(ms), cache: "no-store" });
    if (!res.ok) return "";
    const type = res.headers.get("content-type") ?? "";
    if (type && !/text\/|html|xml/.test(type)) return "";
    return (await res.text()).slice(0, 1_500_000);
  } catch {
    return "";
  }
}

/** the Disallow rules for every robot ("User-agent: *") */
export function disallowed(robots: string): string[] {
  const out: string[] = [];
  let all = false;
  let inRules = false;
  for (const raw of robots.split(/\r?\n/)) {
    const m = /^([a-z-]+)\s*:\s*(.*)$/i.exec(raw.replace(/#.*/, "").trim());
    if (!m) continue;
    const key = m[1].toLowerCase();
    const value = m[2].trim();
    if (key === "user-agent") {
      if (inRules) { all = false; inRules = false; }      // a new group starts
      if (value === "*") all = true;
    } else {
      inRules = true;
      if (key === "disallow" && all && value) out.push(value);
    }
  }
  return out;
}

/** the addresses at the domain on its home, contact, about and team pages (read now, robots.txt obeyed).
 *  pages = how many pages answered. */
export async function siteEmails(domain: string): Promise<{ emails: string[]; pages: number }> {
  const base = `https://${domain}`;
  const rules = disallowed(await getText(`${base}/robots.txt`, 4000));
  const paths = PAGES.filter((p) => !rules.some((r) => p.startsWith(r)));
  const texts = await Promise.all(paths.map((p) => getText(base + p, 7000)));
  const found = new Set<string>();
  const re = /[a-z0-9._%+-]{1,64}@(?:[a-z0-9-]+\.)+[a-z]{2,63}/gi;
  for (const html of texts) {
    const text = html.replace(/&#0*64;|&#x0*40;|%40|\s*\[at\]\s*|\s*\(at\)\s*/gi, "@");
    for (const m of text.match(re) ?? []) {
      const e = m.toLowerCase().replace(/^[._%+-]+/, "");
      const [local, d] = e.split("@");
      if (local && (d === domain || d.endsWith("." + domain))) found.add(`${local}@${domain}`);
    }
  }
  return { emails: [...found].slice(0, 50), pages: texts.filter(Boolean).length };
}
