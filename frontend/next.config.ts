import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  reactStrictMode: true,
  experimental: {
    // Windows dev-mode prerender workers can crash on dynamic routes; limit to 1
    cpus: 1,
  },
};

export default nextConfig;
