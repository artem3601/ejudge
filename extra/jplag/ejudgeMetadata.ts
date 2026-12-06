/* Copyright (C) 2026 Ejudge fork contributors. */
/* Modified by Artem Mirijanyan. */
/* Distributed under the GNU GPL, version 2 or any later version. */

import { computed, ref } from 'vue'

export interface EjudgeSubmission {
  submission_id: string
  run_id: number
  user_id: number
  login: string
  user_name: string
  language: string
  status: string
  score: number
  source_url: string
}

interface EjudgeMetadata {
  contest_id: number
  locale_id: number
  problem: string
  runs: EjudgeSubmission[]
}

export const ejudgeMetadata = ref<EjudgeMetadata | null>(null)
const submissions = computed(() => new Map(ejudgeMetadata.value?.runs.map((run) => [run.submission_id, run])))

export async function loadEjudgeMetadata(reportUrl: URL) {
  ejudgeMetadata.value = null
  const url = new URL(reportUrl)
  url.searchParams.set('metadata', '1')
  const response = await fetch(url, {
    credentials: 'same-origin', cache: 'no-store', redirect: 'error'
  })
  if (!response.ok) throw new Error('Ejudge submission details are unavailable.')
  const metadata: EjudgeMetadata = await response.json()
  if (!Array.isArray(metadata.runs)) throw new Error('Invalid Ejudge submission details.')
  const ids = new Set<string>()
  for (const run of metadata.runs) {
    if (!Number.isSafeInteger(run.run_id) || run.run_id < 0 ||
        !Number.isSafeInteger(run.user_id) || run.user_id <= 0 ||
        run.submission_id !== `run_${String(run.run_id).padStart(6, '0')}` ||
        ids.has(run.submission_id)) throw new Error('Invalid Ejudge submission identity.')
    ids.add(run.submission_id)
    const sourceUrl = new URL(run.source_url, window.location.href)
    if (sourceUrl.origin !== window.location.origin) throw new Error('Invalid Ejudge source URL.')
    run.source_url = sourceUrl.href
  }
  ejudgeMetadata.value = metadata
}

export function getEjudgeSubmission(id: string) {
  return submissions.value.get(id)
}

export function sameEjudgeAuthor(first: string, second: string) {
  if (!ejudgeMetadata.value) return false
  const left = getEjudgeSubmission(first)
  const right = getEjudgeSubmission(second)
  if (!left || !right) throw new Error('Submission is missing from Ejudge report details.')
  return left.user_id === right.user_id
}

export function ejudgeDisplayName(id: string) {
  const run = getEjudgeSubmission(id)
  return run ? `#${run.run_id} · ${run.login || run.user_name || `UID ${run.user_id}`}` : id
}

export function ejudgeDistribution(original: string, comparisonsFile: string) {
  if (!ejudgeMetadata.value) return original
  const distribution = { AVG: Array<number>(100).fill(0), MAX: Array<number>(100).fill(0) }
  const comparisons: { firstSubmission: string; secondSubmission: string; similarities: Record<string, number> }[] = JSON.parse(comparisonsFile)
  for (const pair of comparisons) {
    if (sameEjudgeAuthor(pair.firstSubmission, pair.secondSubmission)) continue
    for (const metric of ['AVG', 'MAX'] as const) {
      const value = pair.similarities[metric]
      if (value !== undefined) distribution[metric][Math.max(0, Math.min(99, Math.floor(value * 100)))]!++
    }
  }
  return JSON.stringify(distribution)
}
