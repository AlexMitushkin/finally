import type { NextConfig } from "next";

/**
 * Static export: `next build` emits a fully static site to `frontend/out`,
 * which FastAPI serves and the Dockerfile copies. No rewrites/proxies are
 * possible under `output: 'export'` — the API base is resolved at runtime from
 * NEXT_PUBLIC_API_URL (empty string => same origin in production).
 */
const nextConfig: NextConfig = {
  output: "export",
  images: { unoptimized: true },
  trailingSlash: false,
  reactStrictMode: true,
};

export default nextConfig;
