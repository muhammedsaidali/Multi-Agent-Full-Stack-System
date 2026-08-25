import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  poweredByHeader: false,
  reactStrictMode: true,
  rewrites: () =>
    Promise.resolve([
      {
        destination: `${process.env.API_ORIGIN ?? "http://127.0.0.1:8000"}/v1/:path*`,
        source: "/api/v1/:path*",
      },
    ]),
};

export default nextConfig;
