import { useQuery } from '@tanstack/react-query'
import { useAutoUpdateCheck } from '@/hooks/use-auto-update-check'
import { LATEST_RELEASE_URL, RELEASE_REPOSITORY } from '@/fork/release/release-source'
import { useFeatureFlags } from '@/hooks/use-feature-flags'

const SIX_HOURS = 1000 * 60 * 60 * 6

export type LatestRelease = {
  tagName: string
  htmlUrl: string
}

async function fetchLatestRelease(): Promise<LatestRelease | null> {
  const response = await fetch(LATEST_RELEASE_URL, {
    headers: { Accept: 'application/vnd.github+json' },
  })
  if (!response.ok) return null
  const payload = (await response.json()) as {
    tag_name?: string
    html_url?: string
  }
  if (!payload.tag_name || !payload.html_url) return null
  return { tagName: payload.tag_name, htmlUrl: payload.html_url }
}

export function useLatestRelease() {
  const { enabled } = useAutoUpdateCheck()
  // A hosted instance is updated by its operator: its customers never ask
  // GitHub for releases. Wait for the flags so the first render can't.
  const { isKnown, isError, managedInstance } = useFeatureFlags()
  return useQuery<LatestRelease | null>({
    queryKey: ['latest-release', RELEASE_REPOSITORY],
    queryFn: fetchLatestRelease,
    enabled: enabled && (isKnown || isError) && !managedInstance,
    staleTime: SIX_HOURS,
    gcTime: SIX_HOURS,
    retry: 1,
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
  })
}
