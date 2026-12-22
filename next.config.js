/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  // Self-contained server bundle for the Azure Container Apps image (see Dockerfile).
  output: 'standalone',
  experimental: {
    // DuckDB is a native addon: load it from node_modules at runtime instead
    // of bundling it, and copy its shared library into the standalone output
    // (output tracing follows require() but not the .so that duckdb.node links).
    serverComponentsExternalPackages: ['@duckdb/node-api', '@duckdb/node-bindings'],
    outputFileTracingIncludes: {
      '/api/sessions/[year]/[round]/[session]': ['./node_modules/@duckdb/node-bindings-linux-*/**'],
      '/api/chat': ['./node_modules/@duckdb/node-bindings-linux-*/**'],
      '/api/seasons/[year]/summary': ['./node_modules/@duckdb/node-bindings-linux-*/**'],
    },
  },
  webpack(config) {
    config.module.rules.push({
      test: /\.svg$/i,
      resourceQuery: /raw/,
      type: 'asset/source'
    })

    return config
  }
}

module.exports = nextConfig
