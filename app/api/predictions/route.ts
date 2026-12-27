import { NextResponse } from 'next/server'
import { readPredictionsIndex } from '../../../lib/parquetData'

export const dynamic = 'force-dynamic'

const EMPTY = { updatedAt: null, schedule: [], seasons: {}, rounds: [] }

/** GET /api/predictions: qualifying predictions made before each session, with their scores. */
export async function GET() {
  try {
    const index = await readPredictionsIndex()
    return NextResponse.json(index ? JSON.parse(index) : EMPTY, {
      headers: { 'Cache-Control': 'public, max-age=60' },
    })
  } catch (error) {
    console.error('Error reading predictions:', error)
    return NextResponse.json({ error: 'Failed to read predictions' }, { status: 500 })
  }
}
