import { NextRequest, NextResponse } from "next/server";
import { timingSafeEqual } from "node:crypto";

function equal(a: string, b: string) {
  const x = Buffer.from(a), y = Buffer.from(b);
  return x.length === y.length && timingSafeEqual(x, y);
}

export function proxy(request: NextRequest) {
  const password = process.env.DASHBOARD_PASSWORD;
  const auth = request.headers.get("authorization") || "";
  let supplied = "";
  if (auth.startsWith("Basic ")) {
    try { supplied = Buffer.from(auth.slice(6), "base64").toString("utf8"); } catch {}
  }
  if (!password || password.length < 16 || !equal(supplied, `admin:${password}`)) {
    return new NextResponse("Dashboard authentication required", {
      status: 401, headers: { "WWW-Authenticate": 'Basic realm="ResQNet dashboard", charset="UTF-8"', "Cache-Control": "no-store" },
    });
  }
  return NextResponse.next();
}

export const config = { matcher: ["/", "/api/:path*"] };
