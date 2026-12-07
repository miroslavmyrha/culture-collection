import { screen } from '@testing-library/react'
import type { ReactElement } from 'react'
import { describe, expect, it } from 'vitest'
import { LeaveDialog } from '@/components/UnsavedGuard'
import { RejectDialog } from '@/features/deposits/components/DepositDialogs'
import { CloseDiaryDialog } from '@/features/gmo-diary/components/DiaryDialogs'
import { CloseBookDialog } from '@/features/register/components/BookDialogs'
import { CancelDialog, ConfirmShipmentDialog, DepositorAnswerDialog, WithdrawShipmentDialog } from '@/features/distribution/components/RequestDialogs'
import { EndPermitDialog } from '@/features/distribution/components/RequesterDialogs'
import { RetireMediumDialog } from '@/features/growth/components/MediumDialogs'
import { RemoveMemberDialog } from '@/features/labs/components/RemoveMemberDialog'
import { UnitStatusDialog } from '@/features/storage/components/UnitDialogs'
import { ConfirmDeaccessionDialog, ConfirmEndDialog, DeaccessionDialog } from '@/features/strains/components/StrainDialogs'
import { CheckErrorDialog } from '@/features/vials/components/CheckDialogs'
import { ConfirmDestructionDialog, DestructionErrorDialog } from '@/features/vials/components/DestructionDialogs'
import { ReviveDialog } from '@/features/vials/components/VialDialogs'
import {
  makeCheck,
  makeDeposit,
  makeDestruction,
  makeGmoDiary,
  makeRegisterBook,
  makeMedium,
  makeMember,
  makePermit,
  makePreparation,
  makeRequest,
  makeRequestLine,
  makeStrain,
  makeUnit,
  makeVial,
  noGrowth,
  page,
} from '@/test/factories'
import { mockApi } from '@/test/mockApi'
import { renderWithProviders } from '@/test/render'

/**
 * Invariant: every destructive confirmation says what it will cost, as the accessible
 * description of its alertdialog (WAI-ARIA alertdialog, WCAG 1.3.1), so a screen reader reads
 * the consequence with the question. A new `destructive` ConfirmDialog fails here until it is
 * listed with the consequence its description must carry. A file with several lists each.
 */
type Entry = { render: () => ReactElement; name: string; consequence: string }
const DESTRUCTIVE: Record<string, Entry | Entry[]> = {
  '/src/features/register/components/BookDialogs.tsx': {
    render: () => <CloseBookDialog labId="00000000-0000-4000-8000-00000000000a" book={makeRegisterBook()} open onClose={() => {}} onExited={() => {}} />,
    name: 'Close the book',
    consequence: 'The book takes no further record; the next movement opens a new book.',
  },
  '/src/features/gmo-diary/components/DiaryDialogs.tsx': {
    render: () => <CloseDiaryDialog labId="00000000-0000-4000-8000-00000000000a" diary={makeGmoDiary()} open onClose={() => {}} onExited={() => {}} />,
    name: 'Close the diary',
    consequence: 'The diary closes with the final report and takes no new entry.',
  },
  '/src/components/UnsavedGuard.tsx': {
    render: () => <LeaveDialog open onStay={() => {}} onLeave={() => {}} />,
    name: 'Leave without saving?',
    consequence: 'What you typed on this page is lost if you leave. This cannot be undone.',
  },
  '/src/features/labs/components/RemoveMemberDialog.tsx': {
    render: () => (
      <RemoveMemberDialog
        labId="00000000-0000-4000-8000-00000000000a"
        labName="Mycology"
        member={makeMember({ username: 'bob' })}
        open
        onClose={() => {}}
        onExited={() => {}}
      />
    ),
    name: 'Remove bob?',
    consequence: 'bob leaves Mycology and loses access to it at once.',
  },
  '/src/features/deposits/components/DepositDialogs.tsx': {
    render: () => (
      <RejectDialog
        labId="00000000-0000-4000-8000-00000000000a"
        deposit={makeDeposit({ name_as_received: 'Testella exempli K3', status: 'checking' })}
        open
        onClose={() => {}}
        onExited={() => {}}
      />
    ),
    name: 'Reject Testella exempli K3?',
    consequence: 'The deposit ends here and becomes no strain. The decision cannot be undone',
  },
  '/src/features/storage/components/UnitDialogs.tsx': {
    render: () => (
      <UnitStatusDialog
        labId="00000000-0000-4000-8000-00000000000a"
        unit={makeUnit({ name: 'Rack 1', kind: 'rack' })}
        to="retired"
        open
        onClose={() => {}}
        onExited={() => {}}
      />
    ),
    name: 'Retire Rack 1?',
    consequence: 'A retired unit stays in the history but changes no more and takes nothing. This cannot be undone.',
  },
  '/src/features/vials/components/VialDialogs.tsx': {
    render: () => (
      <ReviveDialog
        labId="00000000-0000-4000-8000-00000000000a"
        strainId="00000000-0000-4000-8000-0000000000d1"
        vial={makeVial({ label: 'MYC 42 / 1 / 3' })}
        strainGrowth={noGrowth()}
        open
        onClose={() => {}}
        onExited={() => {}}
      />
    ),
    name: 'Revive vial MYC 42 / 1 / 3?',
    consequence: 'The vial is used up and leaves its position, and a new passage starts from it. This cannot be undone.',
  },
  '/src/features/vials/components/CheckDialogs.tsx': {
    render: () => (
      <CheckErrorDialog
        labId="00000000-0000-4000-8000-00000000000a"
        strainId="00000000-0000-4000-8000-0000000000d1"
        check={makeCheck({ kind: 'purity', checked_on: '2026-10-02' })}
        open
        onClose={() => {}}
        onExited={() => {}}
      />
    ),
    name: 'Enter the purity check of 2026-10-02 in error?',
    consequence: 'no longer counts for a release. A released batch that loses a passed check waits for its checks again. This cannot be undone.',
  },
  '/src/features/vials/components/DestructionDialogs.tsx': [
    {
      render: () => (
        <ConfirmDestructionDialog
          labId="00000000-0000-4000-8000-00000000000a"
          strainId="00000000-0000-4000-8000-0000000000d1"
          record={makeDestruction({ number: '2026/3', awaits_confirmation: true, completed_at: null })}
          accession="MYC 42"
          open
          onClose={() => {}}
          onExited={() => {}}
        />
      ),
      name: 'Confirm destruction 2026/3?',
      consequence: 'Confirmed, the vials are destroyed and leave their boxes. This cannot be undone.',
    },
    {
      render: () => (
        <DestructionErrorDialog
          labId="00000000-0000-4000-8000-00000000000a"
          strainId="00000000-0000-4000-8000-0000000000d1"
          record={makeDestruction({ number: '2026/4' })}
          accession="MYC 42"
          open
          onClose={() => {}}
          onExited={() => {}}
        />
      ),
      name: 'Enter destruction 2026/4 in error?',
      consequence: 'Its vials stay destroyed: the material is gone. This cannot be undone.',
    },
  ],
  '/src/features/distribution/components/RequestDialogs.tsx': [
    {
      render: () => (
        <CancelDialog
          labId="00000000-0000-4000-8000-00000000000a"
          request={makeRequest({
            number: '2026/7',
            status: 'approved',
            lines: [
              makeRequestLine({
                reserved: [
                  { public_id: '00000000-0000-4000-8000-0000000000e1', label: 'MYC 1 / 1 / 1' },
                  { public_id: '00000000-0000-4000-8000-0000000000e2', label: 'MYC 1 / 1 / 2' },
                ],
              }),
            ],
          })}
          open
          onClose={() => {}}
          onExited={() => {}}
        />
      ),
      name: 'Cancel request 2026/7?',
      consequence: 'The request is withdrawn and its 2 reserved vials are available again. It cannot be undone.',
    },
    {
      render: () => (
        <ConfirmShipmentDialog
          labId="00000000-0000-4000-8000-00000000000a"
          request={makeRequest({
            number: '2026/7',
            status: 'awaiting_confirmation',
            lines: [makeRequestLine({ reserved: [{ public_id: '00000000-0000-4000-8000-0000000000e1', label: 'MYC 1 / 1 / 1' }] })],
          })}
          preparation={makePreparation({ prepared_by: 'curator' })}
          open
          onClose={() => {}}
          onExited={() => {}}
        >
          {null}
        </ConfirmShipmentDialog>
      ),
      name: 'Confirm the shipment of request 2026/7?',
      consequence:
        'Its reserved vial leaves the collection today, as prepared by curator: recorded as distributed and out of their boxes. A shipment cannot be undone.',
    },
    {
      render: () => (
        <WithdrawShipmentDialog
          labId="00000000-0000-4000-8000-00000000000a"
          request={makeRequest({ number: '2026/7', status: 'awaiting_confirmation' })}
          open
          onClose={() => {}}
          onExited={() => {}}
        />
      ),
      name: 'Withdraw the prepared shipment of request 2026/7?',
      consequence: 'The request is approved again and its vials stay reserved. The prepared shipment is kept with the reason',
    },
    {
      render: () => {
        const request = makeRequest({ number: '2026/7', use: 'research_commercial', lines: [makeRequestLine({ on_request: true })] })
        return (
          <DepositorAnswerDialog
            labId="00000000-0000-4000-8000-00000000000a"
            request={request}
            lines={request.lines}
            agreed={false}
            open
            onClose={() => {}}
            onExited={() => {}}
          />
        )
      },
      name: 'Record the depositor’s no and reject request 2026/7?',
      consequence: 'The depositor declined commercial research: request 2026/7 is rejected with the answer as the reason. It cannot be undone',
    },
  ],
  '/src/features/strains/components/StrainDialogs.tsx': [
    {
      render: () => {
        const proposal = { public_id: '00000000-0000-4000-8000-0000000000e9', reason: 'Delisted.', proposed_at: '2026-10-20T10:00:00Z', confirm_refusal: null }
        const restriction = {
          public_id: '00000000-0000-4000-8000-0000000000e1',
          kind: 'cz_vrat' as const,
          reference: 'Příloha 1, bod 2',
          act: '',
          gmo_category: null,
          created_at: '2026-02-01T10:00:00Z',
          ended_at: null,
          end_reason: '',
          end_proposal: proposal,
        }
        return (
          <ConfirmEndDialog
            labId="00000000-0000-4000-8000-00000000000a"
            strain={makeStrain({ restriction_history: [restriction] })}
            restriction={restriction}
            proposal={proposal}
            open
            onClose={() => {}}
            onExited={() => {}}
          />
        )
      },
      name: 'End the restriction Příloha 1, bod 2?',
      consequence: "the strain leaves the rules of a regulated agent. Its vials' places show again",
    },
    {
      render: () => (
        <DeaccessionDialog
          labId="00000000-0000-4000-8000-00000000000a"
          strain={makeStrain({ accession_number: 'MYC 7' })}
          open
          onClose={() => {}}
          onExited={() => {}}
        />
      ),
      name: 'Deaccession MYC 7?',
      consequence: 'The strain leaves the collection for good. Its open requests are cancelled and its vials still in stock are marked for destruction.',
    },
    {
      render: () => (
        <ConfirmDeaccessionDialog
          labId="00000000-0000-4000-8000-00000000000a"
          strain={makeStrain({ accession_number: 'MYC 8' })}
          proposal={{
            public_id: '00000000-0000-4000-8000-0000000000e8',
            cause: 'lost',
            reason: 'Not in its box.',
            final_use: '',
            proposed_at: '2026-10-20T10:00:00Z',
            confirm_refusal: null,
          }}
          open
          onClose={() => {}}
          onExited={() => {}}
        />
      ),
      name: 'Deaccession MYC 8?',
      consequence: 'The strain leaves the collection for good. Its open requests are cancelled and its vials still in stock are marked for destruction.',
    },
  ],
  '/src/features/growth/components/MediumDialogs.tsx': {
    render: () => (
      <RetireMediumDialog labId="00000000-0000-4000-8000-00000000000a" medium={makeMedium({ name: 'LB' })} open onClose={() => {}} onExited={() => {}} />
    ),
    name: 'Retire LB?',
    consequence: 'It is never deleted.',
  },
  '/src/features/distribution/components/RequesterDialogs.tsx': {
    render: () => (
      <EndPermitDialog labId="00000000-0000-4000-8000-00000000000a" permit={makePermit({ reference: 'DEV/9' })} open onClose={() => {}} onExited={() => {}} />
    ),
    name: 'End DEV/9?',
    consequence: 'From that day the permit no longer counts for a request. It cannot be undone',
  },
}

const sources = import.meta.glob<string>('/src/**/*.tsx', { query: '?raw', import: 'default', eager: true })

describe('destructive confirmations (invariant)', () => {
  it('has the source files to check', () => {
    expect(Object.keys(sources).length).toBeGreaterThan(10)
  })

  it('lists every file that opens a destructive ConfirmDialog', () => {
    const found = Object.entries(sources)
      .filter(([path, text]) => !path.endsWith('.test.tsx') && !path.startsWith('/src/components/ui/') && /<ConfirmDialog\b[^>]*\bdestructive\b/s.test(text))
      .map(([path]) => path)
      .toSorted()
    expect(found).toEqual(Object.keys(DESTRUCTIVE).toSorted())
  })

  const entries = Object.entries(DESTRUCTIVE).flatMap(([file, entry]) =>
    (Array.isArray(entry) ? entry : [entry]).map((e) => [`${file}: ${e.name}`, e] as const),
  )
  it.each(entries)('%s describes its alertdialog by the consequence', async (_, { render, name, consequence }) => {
    // The revival dialog offers the lab's media.
    mockApi('get', '/api/v1/labs/{lab_public_id}/media/', page([]))
    await renderWithProviders(render())
    const dialog = await screen.findByRole('alertdialog', { name })
    expect(dialog).toHaveAccessibleDescription(expect.stringContaining(consequence))
  })
})
