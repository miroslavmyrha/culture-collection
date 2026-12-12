import { createRoute, lazyRouteComponent } from '@tanstack/react-router'
import { diariesOptions, entriesOptions } from '@/features/gmo-diary/api/queries'
import { labDetailOptions } from '@/features/labs/api/queries'
import { authenticatedRoute } from './authenticated'
import { prefetch } from '@/lib/prefetch'

// The lab's GMO operating diaries (#183) and one of them. The loaders prefetch with the
// components' own options and never throw: a lab the caller is not in (404) and a reader the
// server shows no diary are states of the page.
export const gmoDiariesRoute = createRoute({
  getParentRoute: () => authenticatedRoute,
  path: 'labs/$labId/gmo-diaries',
  loader: ({ context, params }) =>
    Promise.all([prefetch(context.queryClient, labDetailOptions(params.labId)), prefetch(context.queryClient, diariesOptions(params.labId))]),
  component: lazyRouteComponent(() => import('@/pages/GmoDiariesPage'), 'GmoDiariesPage'),
})

export const gmoDiaryRoute = createRoute({
  getParentRoute: () => authenticatedRoute,
  path: 'labs/$labId/gmo-diaries/$diaryId',
  loader: ({ context, params }) =>
    Promise.all([
      prefetch(context.queryClient, labDetailOptions(params.labId)),
      prefetch(context.queryClient, diariesOptions(params.labId)),
      prefetch(context.queryClient, entriesOptions(params.labId, params.diaryId)),
    ]),
  component: lazyRouteComponent(() => import('@/pages/GmoDiaryPage'), 'GmoDiaryPage'),
})
