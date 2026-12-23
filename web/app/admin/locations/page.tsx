import { redirect } from "next/navigation";

// The old Coverage page was replaced by Collect (/admin/collect). Old links and bookmarks land there.
export default function OldCoverage() {
  redirect("/admin/collect");
}
