import type { NextConfig } from "next";

// While you develop, the API comes from `docker compose up` in the backend folder.
const LOCAL = "http://localhost:3000";

function onVercel(): NextConfig {
  const backend = process.env.BACKEND_URL;
  if (!backend) throw new Error("Set BACKEND_URL to the address of the backend, such as https://api.example.com");
  const policy = [
    "default-src 'self'",
    "script-src 'self' 'unsafe-inline' 'wasm-unsafe-eval'",
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' blob: data:",
    "font-src 'self' data:",
    "worker-src 'self' blob:",
    // Files go from the browser straight to the storage on the server.
    `connect-src 'self' ${new URL(backend).origin}`,
    "object-src 'none'",
    "base-uri 'none'",
    "form-action 'self'",
    "frame-ancestors 'none'",
  ];
  return {
    headers: async () => [
      {
        source: "/:path*",
        headers: [
          { key: "Content-Security-Policy", value: policy.join("; ") },
          { key: "Referrer-Policy", value: "same-origin" },
          { key: "X-Content-Type-Options", value: "nosniff" },
        ],
      },
    ],
  };
}

const config: NextConfig =
  process.env.NODE_ENV === "development"
    ? { rewrites: async () => [{ source: "/v1/:path*", destination: `${LOCAL}/v1/:path*` }] }
    : process.env.VERCEL
      ? // src/proxy.vercel.ts sends the API requests on to the server.
        { ...onVercel(), pageExtensions: ["vercel.ts", "tsx", "ts"] }
      : // Plain files. The web server (Caddy) serves them next to the API, on one address.
        { output: "export" };

export default config;
