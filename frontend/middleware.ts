// Password gate for the whole site, so course content isn't public.
// Set SITE_PASSWORD in Vercel (any username works in the browser's sign-in box).
// In production the site refuses to serve anything until SITE_PASSWORD is set.
import { NextRequest, NextResponse } from "next/server";

export const config = {
  // Everything except Next.js build assets and the favicon.
  matcher: ["/((?!_next/static|_next/image|favicon.ico).*)"],
};

function safeEqual(a: string, b: string): boolean {
  if (a.length !== b.length) return false;
  let diff = 0;
  for (let i = 0; i < a.length; i++) diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return diff === 0;
}

export function middleware(req: NextRequest) {
  const password = process.env.SITE_PASSWORD ?? "";
  if (!password) {
    if (process.env.NODE_ENV !== "production") return NextResponse.next(); // npm run dev
    return new NextResponse("SITE_PASSWORD is not set, so the site is locked.", { status: 503 });
  }

  const header = req.headers.get("authorization") ?? "";
  if (header.startsWith("Basic ")) {
    try {
      const decoded = atob(header.slice(6));
      const given = decoded.slice(decoded.indexOf(":") + 1);
      if (safeEqual(given, password)) return NextResponse.next();
    } catch {
      // malformed header: fall through to the challenge
    }
  }
  return new NextResponse("Password required.", {
    status: 401,
    headers: { "WWW-Authenticate": 'Basic realm="Syllabot", charset="UTF-8"' },
  });
}
