/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  ...(process.env.RETAILX_STANDALONE === "true" ? { output: "standalone" } : {}),
  poweredByHeader: false,
  async redirects() {
    return [{ source: '/login', destination: '/', permanent: false }];
  },
  ...(process.env.RETAILX_GATEWAY_URL ? { experimental: { proxyTimeout: 300_000 } } : {}),
  async headers() {
    return [{
      source: '/:path*',
      headers: [
        { key: 'X-Content-Type-Options', value: 'nosniff' },
        { key: 'Referrer-Policy', value: 'strict-origin-when-cross-origin' },
        { key: 'Content-Security-Policy', value: "frame-ancestors 'none'" },
      ],
    }];
  },
  async rewrites() {
    const gateway = process.env.RETAILX_GATEWAY_URL;
    return gateway ? [{ source: '/api/:path*', destination: `${gateway}/:path*` }] : [];
  },
};
export default nextConfig;
