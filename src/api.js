export async function api(path, { method = 'GET', body, signal } = {}) {
  const response = await fetch(`/api${path}`, {
    method, signal, credentials: 'same-origin',
    headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  })
  const data = await response.json().catch(() => null)
  if (!response.ok || data === null) {
    throw new Error(data?.error?.message || 'The TalentMetric server is unavailable. Check the connection and try again.')
  }
  return data
}

export const countryNames = {
  au: 'Australia', ca: 'Canada', de: 'Germany', fr: 'France', gb: 'United Kingdom', in: 'India',
  nl: 'Netherlands', nz: 'New Zealand', sg: 'Singapore', us: 'United States', za: 'South Africa',
}

export const runStages = {
  queued: 'Queued', assess: 'Understanding request', clarification: 'Clarification needed', draft_plan: 'Drafting search scope',
  plan: 'Plan review', search: 'Searching job postings', analyse_batch: 'Assessing posting batches', assess_coverage: 'Checking coverage', broaden: 'Broadening search scope',
  brief: 'Writing market brief', resuming: 'Resuming research', completed: 'Complete', partial: 'Partial results', failed: 'Research stopped',
}

export function when(value, timeStyle = 'short') {
  return new Date(value).toLocaleString(undefined, { dateStyle: 'medium', timeStyle })
}
