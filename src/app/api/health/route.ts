export const dynamic = "force-dynamic";

export async function GET() {
  try {
    const base = (process.env.RESQMESH_API_URL || "http://127.0.0.1:8000").replace(/\/$/, "");
    const response = await fetch(`${base}/health`, { cache: "no-store" });
    if (!response.ok) throw new Error("Backend unavailable");
    return Response.json({ ok: true });
  } catch {
    return Response.json({ ok: false }, { status: 500 });
  }
}
