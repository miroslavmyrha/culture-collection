import { createRoute, lazyRouteComponent } from '@tanstack/react-router'
import { labDetailOptions } from '@/features/labs/api/queries'
import { registerBookOptions, registerBooksOptions, registerLinesOptions, registerSheetsOptions } from '@/features/register/api/queries'
import { authenticatedRoute } from './authenticated'
import { prefetch } from '@/lib/prefetch'

// The lab's VRAT and RAT register (#171) and one of its sheets. The loaders prefetch with the
// components' own options and never throw: a lab the caller is not in (404) and a reader the
// server shows no sheet are states of the page.
export const registerRoute = createRoute({
  getParentRoute: () => authenticatedRoute,
  path: 'labs/$labId/register',
  loader: ({ context, params }) =>
    Promise.all([
      prefetch(context.queryClient, labDetailOptions(params.labId)),
      prefetch(context.queryClient, registerBooksOptions(params.labId)),
      prefetch(context.queryClient, registerSheetsOptions(params.labId)),
    ]),
  component: lazyRouteComponent(() => import('@/pages/RegisterPage'), 'RegisterPage'),
})

export const registerSheetRoute = createRoute({
  getParentRoute: () => authenticatedRoute,
  path: 'labs/$labId/register/$sheetId',
  loader: ({ context, params }) =>
    Promise.all([
      prefetch(context.queryClient, labDetailOptions(params.labId)),
      prefetch(context.queryClient, registerSheetsOptions(params.labId)),
      prefetch(context.queryClient, registerLinesOptions(params.labId, params.sheetId)),
    ]),
  component: lazyRouteComponent(() => import('@/pages/RegisterSheetPage'), 'RegisterSheetPage'),
})

// One register book (#355): its opening page, agents, close and handover.
export const registerBookRoute = createRoute({
  getParentRoute: () => authenticatedRoute,
  path: 'labs/$labId/register/books/$bookId',
  loader: ({ context, params }) =>
    Promise.all([
      prefetch(context.queryClient, labDetailOptions(params.labId)),
      prefetch(context.queryClient, registerBookOptions(params.labId, params.bookId)),
    ]),
  component: lazyRouteComponent(() => import('@/pages/RegisterBookPage'), 'RegisterBookPage'),
})
