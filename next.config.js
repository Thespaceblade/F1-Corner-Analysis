/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  // Stops `next dev` from writing an AGENTS.md into the repo.
  agentRules: false,
  // Self-contained server bundle for the Azure Container Apps image (see Dockerfile).
  output: 'standalone',
  // DuckDB is a native addon: load it from node_modules at runtime instead
  // of bundling it, and copy its shared library into the standalone output
  // (output tracing follows require() but not the .so that duckdb.node links).
  serverExternalPackages: ['@duckdb/node-api', '@duckdb/node-bindings'],
  outputFileTracingIncludes: {
    '/api/sessions/[year]/[round]/[session]': ['./node_modules/@duckdb/node-bindings-linux-*/**'],
    '/api/chat': ['./node_modules/@duckdb/node-bindings-linux-*/**'],
    '/api/seasons/[year]/summary': ['./node_modules/@duckdb/node-bindings-linux-*/**'],
  },
  turbopack: {
    rules: {
      // `import('x.svg?raw')` gives the SVG markup as a string (lib/trackSvgLoader.ts).
      '*.svg': { condition: { query: '?raw' }, type: 'text' },
    },
  },
}

module.exports = nextConfig
