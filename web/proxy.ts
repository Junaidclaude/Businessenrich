import { createServerClient } from "@supabase/ssr";
import { NextResponse, type NextRequest } from "next/server";
import { readPublicEnv } from "@/lib/env";

// Runs before every page: refreshes the login session cookie. Logged-out visitors may only see the public pages
// (landing, log in, sign up); everything else sends them to /login. Logged-in visitors skip the public pages.
// (Next.js 16 name for what used to be middleware.ts.)
export async function proxy(request: NextRequest) {
  const { env } = readPublicEnv();
  if (!env) return NextResponse.next({ request }); // the page shows the setup message

  let response = NextResponse.next({ request });
  const supabase = createServerClient(env.url, env.key, {
    cookies: {
      getAll() {
        return request.cookies.getAll();
      },
      setAll(cookiesToSet, headers) {
        cookiesToSet.forEach(({ name, value }) => request.cookies.set(name, value));
        response = NextResponse.next({ request });
        cookiesToSet.forEach(({ name, value, options }) => response.cookies.set(name, value, options));
        Object.entries(headers ?? {}).forEach(([k, v]) => response.headers.set(k, v));
      },
    },
  });

  const { data } = await supabase.auth.getClaims();
  const loggedIn = Boolean(data?.claims);
  const path = request.nextUrl.pathname;

  // public pages: the landing page, log in, sign up and the e-mail confirmation callback
  const isPublic = path === "/" || path === "/login" || path === "/signup" || path === "/auth/callback";
  if (!loggedIn && !isPublic) {
    const url = request.nextUrl.clone();
    url.pathname = "/login";
    url.search = "";
    return NextResponse.redirect(url);
  }
  if (loggedIn && (path === "/" || path === "/login" || path === "/signup") && !request.nextUrl.searchParams.has("id")) {
    const url = request.nextUrl.clone();
    url.pathname = "/home";
    url.search = "";
    return NextResponse.redirect(url);
  }
  return response;
}

export const config = {
  // not for static files and images
  matcher: ["/((?!_next/static|_next/image|favicon.ico|.*\\.(?:svg|png|jpg|jpeg|gif|webp|ico)$).*)"],
};
