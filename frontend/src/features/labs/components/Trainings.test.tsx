import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { allowConsole } from '@/test/console'
import { makeTraining, problem, validationProblem } from '@/test/factories'
import { mockApi, mockApiError } from '@/test/mockApi'
import { renderWithProviders } from '@/test/render'
import { Trainings, trainingFailure } from './Trainings'
import { ApiError } from '@/lib/api'

// The trainings of the lab's people (#330, act 281/2002 Sb., § 14a(6)), for managers on the lab page.

const LAB_ID = '00000000-0000-4000-8000-00000000000a'
const LIST = '/api/v1/labs/{lab_public_id}/trainings/'
const WITHDRAW = '/api/v1/labs/{lab_public_id}/trainings/{public_id}/withdraw/'
const CONFIRM = '/api/v1/labs/{lab_public_id}/trainings/{public_id}/confirm/'

const eve = makeTraining({
  username: 'eve',
  person_name: 'Eve Example',
  trained_on: '2026-12-07',
  valid_until: '2027-12-07',
  topic: 'Security drill',
  trainer: 'Jana',
})
const old = makeTraining({ username: 'bob', kind: 'gmo', withdrawn_at: '2026-12-02T10:00:00Z', withdraw_reason: 'wrong person' })

async function render() {
  const view = await renderWithProviders(<Trainings labId={LAB_ID} />)
  return { ...view, user: userEvent.setup() }
}

const rows = () =>
  within(screen.getByRole('table', { name: "Trainings of the lab's people" }))
    .getAllByRole('row')
    .slice(1)
    .map((row) =>
      within(row)
        .getAllByRole('cell')
        .map((cell) => cell.textContent),
    )

describe('the trainings on the lab page', () => {
  it('lists each training with the last day it counts, and a withdrawn one with its reason', async () => {
    mockApi('get', LIST, [eve, old])
    await render()
    await screen.findByRole('table', { name: "Trainings of the lab's people" })
    expect(rows()).toEqual([
      ['Eve Example', 'Security of highly risky agents (VRAT)', '2026-12-07', '2027-12-07', 'Security drill, Jana', 'Withdraw'],
      [old.person_name, 'Contained use of GMOs', old.trained_on, 'withdrawn: wrong person', `${old.topic}, ${old.trainer}`, ''],
    ])
  })

  it('says so when no training is recorded', async () => {
    mockApi('get', LIST, [])
    await render()
    expect(await screen.findByText('No training is recorded.')).toBeInTheDocument()
  })

  it('records a training, every field asked for before any request', async () => {
    mockApi('get', LIST, [])
    const calls = mockApi('post', LIST, makeTraining({ username: 'eve' }))
    const { user } = await render()
    const form = await screen.findByRole('form', { name: 'Record a training' })
    const topic = within(form).getByRole('textbox', { name: 'Topic' })
    await user.clear(within(form).getByLabelText('Trained on'))
    await user.click(within(form).getByRole('button', { name: 'Record the training' }))
    expect(calls).toHaveLength(0)
    expect(within(form).getByRole('textbox', { name: 'Username' })).toHaveAccessibleDescription('An active member of this lab Enter a username')
    expect(topic).toHaveAccessibleDescription('Say what the training covered')
    await user.type(within(form).getByRole('textbox', { name: 'Username' }), 'eve')
    await user.type(within(form).getByLabelText('Trained on'), '2026-12-07')
    await user.type(topic, ' Security drill ')
    await user.type(within(form).getByRole('textbox', { name: 'Trainer' }), 'Jana')
    await user.click(within(form).getByRole('button', { name: 'Record the training' }))
    expect(await within(form).findByText('Recorded a training of eve.')).toBeInTheDocument()
    expect(calls[0]?.body).toEqual({ username: 'eve', kind: 'vrat_security', trained_on: '2026-12-07', topic: 'Security drill', trainer: 'Jana' })
  })

  it('puts the error of a member without a name on the username, focused', async () => {
    allowConsole(/API error 422/)
    mockApi('get', LIST, [])
    mockApiError('post', LIST, 422, problem(422, { code: 'name_missing' }))
    const { user } = await render()
    const form = await screen.findByRole('form', { name: 'Record a training' })
    const username = within(form).getByRole('textbox', { name: 'Username' })
    await user.type(username, 'nameless')
    await user.type(within(form).getByRole('textbox', { name: 'Topic' }), 't')
    await user.type(within(form).getByRole('textbox', { name: 'Trainer' }), 't')
    await user.click(within(form).getByRole('button', { name: 'Record the training' }))
    await waitFor(() =>
      expect(username).toHaveAccessibleDescription(
        'An active member of this lab This member has no first and last name recorded: an administrator records them first',
      ),
    )
    expect(username).toHaveFocus()
  })

  it('withdraws a training with a reason', async () => {
    mockApi('get', LIST, [eve])
    const calls = mockApi('post', WITHDRAW, undefined)
    const { user } = await render()
    await user.click(await screen.findByRole('button', { name: 'Withdraw the training of eve on 2026-12-07' }))
    const dialog = await screen.findByRole('dialog', { name: 'Withdraw the training of eve' })
    await user.type(within(dialog).getByRole('textbox', { name: 'Reason' }), ' recorded for the wrong person ')
    mockApi('get', LIST, [{ ...eve, withdrawn_at: '2026-12-07T10:00:00Z', withdraw_reason: 'recorded for the wrong person' }])
    await user.click(within(dialog).getByRole('button', { name: 'Withdraw' }))
    await waitFor(() => expect(calls).toHaveLength(1))
    expect(calls[0]?.body).toEqual({ reason: 'recorded for the wrong person' })
    expect(await screen.findByText('withdrawn: recorded for the wrong person')).toBeInTheDocument()
  })
})

/** The withdraw dialog of eve's training, a reason typed. */
async function openWithdraw() {
  mockApi('get', LIST, [eve])
  const { user } = await render()
  await user.click(await screen.findByRole('button', { name: 'Withdraw the training of eve on 2026-12-07' }))
  const dialog = await screen.findByRole('dialog', { name: 'Withdraw the training of eve' })
  await user.type(within(dialog).getByRole('textbox', { name: 'Reason' }), 'wrong person')
  return { user, dialog }
}

describe('a refused withdrawal', () => {
  it('says when someone withdrew it already', async () => {
    allowConsole(/409/)
    const { user, dialog } = await openWithdraw()
    mockApiError('post', WITHDRAW, 409, problem(409, { code: 'training_withdrawn' }))
    await user.click(within(dialog).getByRole('button', { name: 'Withdraw' }))
    expect(await within(dialog).findByText('This training was withdrawn already. Reload to see it.')).toBeInTheDocument()
  })

  it('puts a refused reason on its field', async () => {
    allowConsole(/400/)
    const { user, dialog } = await openWithdraw()
    mockApiError('post', WITHDRAW, 400, validationProblem([{ attr: 'reason', code: 'blank', detail: 'Say why.' }]))
    await user.click(within(dialog).getByRole('button', { name: 'Withdraw' }))
    await waitFor(() => expect(within(dialog).getByRole('textbox', { name: 'Reason' })).toHaveAccessibleDescription(/Say why\./))
  })

  it('shows any other answer as a message', async () => {
    allowConsole(/500/)
    const { user, dialog } = await openWithdraw()
    mockApiError('post', WITHDRAW, 500, problem(500))
    await user.click(within(dialog).getByRole('button', { name: 'Withdraw' }))
    expect(await within(dialog).findByRole('alert')).toBeInTheDocument()
  })
})

describe('trainingFailure', () => {
  it.each([
    [new ApiError(400, validationProblem([{ attr: 'username', code: 'does_not_exist', detail: 'x' }])), 'No active member of this lab has this username'],
    [new ApiError(400, problem(400, { code: 'invalid_user' })), 'No active member of this lab has this username'],
  ])('names the username for %#', (error, message) => {
    expect(trainingFailure(error)).toEqual({ field: 'username', message })
  })

  it('leaves other answers to the form', () => {
    expect(trainingFailure(new ApiError(400, problem(400, { code: 'invalid' })))).toBeUndefined()
    expect(trainingFailure(new Error('network'))).toBeUndefined()
  })
})

// #518: a manager's own training counts once another manager of the lab confirms it.
describe("a manager's own training", () => {
  const own = makeTraining({
    username: 'carol',
    person_name: 'Carol Example',
    trained_on: '2026-12-07',
    valid_until: '2027-12-07',
    recorded_by: 'carol',
    awaits_confirmation: true,
    may_confirm: true,
  })

  it('shows it waiting, and a second manager confirms it with a reason', async () => {
    mockApi('get', LIST, [own])
    const calls = mockApi('post', CONFIRM, { ...own, awaits_confirmation: false, may_confirm: false, confirmed_by: 'dave' })
    const { user } = await render()
    await screen.findByRole('table', { name: "Trainings of the lab's people" })
    expect(rows()[0]?.[3]).toBe('2027-12-07, once a second manager confirms it')
    expect(rows()[0]?.[5]).toBe('ConfirmWithdraw')
    await user.click(screen.getByRole('button', { name: 'Confirm the training of carol on 2026-12-07' }))
    const dialog = await screen.findByRole('dialog', { name: 'Confirm the training of carol' })
    await user.type(within(dialog).getByRole('textbox', { name: 'Reason' }), ' saw the certificate ')
    mockApi('get', LIST, [{ ...own, awaits_confirmation: false, may_confirm: false, confirmed_by: 'dave' }])
    await user.click(within(dialog).getByRole('button', { name: 'Confirm' }))
    await waitFor(() => expect(dialog).not.toBeInTheDocument())
    expect(calls[0]?.body).toEqual({ reason: 'saw the certificate' })
    expect(calls[0]?.url.pathname).toBe(`/api/v1/labs/${LAB_ID}/trainings/${own.public_id}/confirm/`)
    await waitFor(() => expect(rows()[0]?.[3]).toBe('2027-12-07'))
  })

  it('offers no confirmation to the manager whose training it is', async () => {
    mockApi('get', LIST, [{ ...own, may_confirm: false }])
    await render()
    await screen.findByRole('table', { name: "Trainings of the lab's people" })
    expect(rows()[0]?.[3]).toBe('2027-12-07, once a second manager confirms it')
    expect(screen.queryByRole('button', { name: 'Confirm the training of carol on 2026-12-07' })).not.toBeInTheDocument()
  })

  it.each([
    [422, problem(422, { code: 'confirm_own_training', detail: 'Another manager of the lab confirms your own training.' })],
    [400, problem(400, { code: 'invalid_user', detail: 'The person is no active member of this lab any more.' })],
  ])('shows the words of the server when it refuses (%s)', async (status, body) => {
    allowConsole(/API error/)
    mockApi('get', LIST, [own])
    mockApiError('post', CONFIRM, status, body)
    const { user } = await render()
    await user.click(await screen.findByRole('button', { name: 'Confirm the training of carol on 2026-12-07' }))
    const dialog = await screen.findByRole('dialog', { name: 'Confirm the training of carol' })
    await user.type(within(dialog).getByRole('textbox', { name: 'Reason' }), 'r')
    await user.click(within(dialog).getByRole('button', { name: 'Confirm' }))
    expect(await within(dialog).findByText(String(body.detail))).toBeInTheDocument()
  })

  it('says after recording one of oneself that another manager confirms it', async () => {
    mockApi('get', LIST, [])
    mockApi('post', LIST, { ...own, may_confirm: false })
    const { user } = await render()
    const form = await screen.findByRole('form', { name: 'Record a training' })
    await user.type(within(form).getByRole('textbox', { name: 'Username' }), 'carol')
    await user.type(within(form).getByRole('textbox', { name: 'Topic' }), 'Security drill')
    await user.type(within(form).getByRole('textbox', { name: 'Trainer' }), 'Jana')
    await user.click(within(form).getByRole('button', { name: 'Record the training' }))
    expect(await within(form).findByText('Recorded a training of carol. It counts once another manager of the lab confirms it.')).toBeInTheDocument()
  })
})
