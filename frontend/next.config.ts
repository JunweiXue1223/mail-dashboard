import type { NextConfig } from "next";

// The browser only ever talks to this origin, so there is no CORS setup and the backend URL
// never reaches client code. /api/v1/* goes through an authenticated Route Handler
// (src/app/api/v1/[...path]/route.ts); only the unauthenticated /health is a plain rewrite.
// Rewrites are resolved at build time, so BACKEND_URL must be set when building.
const BACKEND_URL = process.env.BACKEND_URL ?? "http://localhost:8000";

const nextConfig: NextConfig = {
  poweredByHeader: false,
  cacheComponents: true,
  partialPrefetching: true,
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
  async rewrites() {
    return [{ source: "/health", destination: `${BACKEND_URL}/health` }];
  },
};

export default nextConfig;
