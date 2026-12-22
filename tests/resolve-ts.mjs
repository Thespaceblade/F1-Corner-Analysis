// Lets `node --experimental-strip-types` run app code as written: imports
// without a file extension, and JSON imports without an import attribute.
import { registerHooks } from 'node:module'
import { existsSync } from 'node:fs'
import { fileURLToPath } from 'node:url'

registerHooks({
  resolve(specifier, context, nextResolve) {
    if (specifier.startsWith('.') && context.parentURL) {
      const target = new URL(specifier, context.parentURL)
      if (target.pathname.endsWith('.json')) {
        return { url: target.href, format: 'json', importAttributes: { type: 'json' }, shortCircuit: true }
      }
      for (const suffix of ['.ts', '/index.ts']) {
        const candidate = new URL(target.href + suffix)
        if (existsSync(fileURLToPath(candidate))) return nextResolve(candidate.href, context)
      }
    }
    return nextResolve(specifier, context)
  },
})
