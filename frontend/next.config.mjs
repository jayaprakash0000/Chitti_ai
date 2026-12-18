const backend = process.env.BACKEND_URL || "http://127.0.0.1:8000";
export default {
  compress: false, // compression would buffer the token stream
  output: "standalone",
  experimental: { proxyTimeout: 300_000, proxyClientMaxBodySize: "30mb" },
  async rewrites() { return [{ source: "/api/:path*", destination: `${backend}/api/:path*` }]; },
  async headers() {
    return [{ source: "/(.*)", headers: [
      { key: "X-Frame-Options", value: "DENY" },
      { key: "X-Content-Type-Options", value: "nosniff" },
      { key: "Referrer-Policy", value: "no-referrer" },
      { key: "Permissions-Policy", value: "microphone=(self), camera=(), geolocation=()" },
    ] }];
  },
};
