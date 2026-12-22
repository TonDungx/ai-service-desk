import type { NextConfig } from "next";

const config: NextConfig = {
  output: "standalone",
  poweredByHeader: false,
  devIndicators: false,
  // One origin for the browser, so the cookies need no CORS. Read at build time.
  rewrites: async () => [
    { source: "/api/:path*", destination: `${process.env.API_URL || "http://127.0.0.1:8103"}/api/:path*` },
  ],
};
export default config;
