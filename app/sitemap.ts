import type { MetadataRoute } from 'next'
import { getAllPages, SITE_URL } from '../lib/sitePages'

export default function sitemap(): MetadataRoute.Sitemap {
  return [{ url: SITE_URL }, ...getAllPages().map(({ path }) => ({ url: `${SITE_URL}${path}` }))]
}
