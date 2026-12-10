/** @type {import('next').NextConfig} */
let backend = process.env.BACKEND_URL || "http://localhost:8000";
if (!/^https?:\/\//.test(backend)) backend = `http://${backend}`;  // hosts may provide host:port only
module.exports = {
  reactStrictMode: true,
  output: "standalone",
  poweredByHeader: false,
  // Same-origin API: the httpOnly refresh cookie works with SameSite=Strict and no CORS is needed.
  async headers() {
    const dev = process.env.NODE_ENV !== "production";
    const csp = ["default-src 'self'", `script-src 'self' 'unsafe-inline'${dev ? " 'unsafe-eval'" : ""}`, "style-src 'self' 'unsafe-inline'",
      "img-src 'self' data:", "font-src 'self'", "connect-src 'self'", "frame-ancestors 'none'", "base-uri 'self'", "form-action 'self'"].join("; ");
    return [{ source: "/:path*", headers: [
      { key: "Content-Security-Policy", value: csp }, { key: "X-Frame-Options", value: "DENY" },
      { key: "X-Content-Type-Options", value: "nosniff" }, { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
      { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=()" }] }];
  },
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${backend}/api/:path*` }];
  },
};
