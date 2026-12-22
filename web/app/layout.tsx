import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "BusinessEnrich: local business data",
  robots: { index: false, follow: false },
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      {/* suppressHydrationWarning: browser extensions (e.g. ColorZilla adds cz-shortcut-listen) change <body>
          attributes before React loads; this ignores only body's own attributes, not the page content. */}
      <body className="bg-slate-50 text-slate-900 antialiased" suppressHydrationWarning>
        {children}
      </body>
    </html>
  );
}
