import type { MetadataRoute } from 'next'
import { SITE_URL } from '../lib/sitePages'

export default function robots(): MetadataRoute.Robots {
  return {
    // The other API routes stay open: pages load their data from them, and
    // search engines need it to see the finished page.
    rules: { userAgent: '*', allow: '/', disallow: '/api/chat' },
    sitemap: `${SITE_URL}/sitemap.xml`,
  }
}
