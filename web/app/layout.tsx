import type { Metadata } from "next";
import { Inter } from "next/font/google";
import "./globals.css";

// the site's font (served from this site; globals.css uses it as font-sans)
const inter = Inter({ subsets: ["latin"], variable: "--font-inter", display: "swap" });

export const metadata: Metadata = {
  title: "BusinessEnrich: local business data",
  robots: { index: false, follow: false },
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className={inter.variable}>
      {/* suppressHydrationWarning: browser extensions (e.g. ColorZilla adds cz-shortcut-listen) change <body>
          attributes before React loads; this ignores only body's own attributes, not the page content. */}
      <body className="bg-slate-50 text-slate-900 antialiased" suppressHydrationWarning>
        {children}
      </body>
    </html>
  );
}
