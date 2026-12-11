import { NextRequest, NextResponse } from "next/server";

const SERVICE_TARGETS: Record<string, string> = {
  kb: process.env.KB_INTERNAL_URL ?? process.env.KNOWLEDGE_BRAIN_URL ?? "http://127.0.0.1:8001",
  inbox: process.env.INBOX_INTERNAL_URL ?? process.env.INBOX_AGENT_URL ?? "http://127.0.0.1:8002",
  scope: process.env.SCOPE_INTERNAL_URL ?? process.env.MEETING_SCOPE_URL ?? "http://127.0.0.1:8003",
};

async function proxyRequest(
  req: NextRequest,
  context: { params: Promise<{ service: string; path: string[] }> },
) {
  const { service, path } = await context.params;
  const base = SERVICE_TARGETS[service];
  if (!base) {
    return NextResponse.json({ error: `Unknown service '${service}'` }, { status: 404 });
  }

  const targetPath = path.join("/");
  const search = req.nextUrl.search;
  const targetUrl = `${base.replace(/\/+$/, "")}/${targetPath}${search}`;

  try {
    const body =
      req.method === "GET" || req.method === "HEAD" ? undefined : await req.text();

    const upstream = await fetch(targetUrl, {
      method: req.method,
      headers: {
        "content-type": req.headers.get("content-type") ?? "application/json",
      },
      body,
    });

    const respText = await upstream.text();
    return new NextResponse(respText, {
      status: upstream.status,
      headers: {
        "content-type": upstream.headers.get("content-type") ?? "application/json",
      },
    });
  } catch (err) {
    const msg = err instanceof Error ? err.message : String(err);
    return NextResponse.json(
      { error: `Backend service '${service}' unreachable (${msg})` },
      { status: 502 },
    );
  }
}

export const GET = proxyRequest;
export const POST = proxyRequest;
export const PUT = proxyRequest;
export const PATCH = proxyRequest;
export const DELETE = proxyRequest;
