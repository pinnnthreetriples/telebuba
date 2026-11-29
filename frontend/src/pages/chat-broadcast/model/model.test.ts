import { expect, test } from 'vitest';
import type { ChatBroadcastBoard } from '@/shared/api';

import { i18n } from '@/shared/i18n';

import {
  allResting,
  applyOrder,
  chatLabel,
  historyLine,
  inGroup,
  orderOf,
  priority,
  rowView,
} from './board';
import {
  bodyOf,
  DEFAULT_SETTINGS,
  draftOf,
  emptyMessage,
  isFilled,
  sameDraft,
  splitTargets,
} from './draft';
import { conflictCode } from './errors';
import { board, CAMPAIGN, row, SETTINGS_READ } from './fixtures.test-helpers';
import { pipelineView } from './pipeline';
import {
  buildBlocks,
  clock,
  resolveText,
  roundSteps,
  roundsOf,
  upToOf,
  warningsOf,
} from './preview';

const t = i18n.t.bind(i18n);
const time = (iso: string) => iso.slice(11, 16);
const ctx = { board: board(), now: Date.parse('2026-10-06T12:00:00Z'), time, approvalHours: 24 };

test('a draft round-trips the server shape and keeps defaults', () => {
  const draft = draftOf(SETTINGS_READ);

  expect(draft.settings.join_delay_minutes).toBe(DEFAULT_SETTINGS.join_delay_minutes);
  expect(draft.messages.map((m) => m.id)).toEqual([1, 2]);
  const body = bodyOf(draft, 'stamp');
  expect(body.expected_updated_at).toBe('stamp');
  expect(body.settings.messages?.[1]).toEqual({
    kind: 'post',
    text: '',
    photo: null,
    post: 't.me/mychannel/42',
    repeat: 1,
  });
  expect(sameDraft(draft, draftOf(SETTINGS_READ))).toBe(true);
  expect(emptyMessage(draft.messages).id).toBe(3);
  expect(splitTargets('@a, @b\n t.me/c;')).toEqual(['@a', '@b', 't.me/c']);
});

test('a repeated message is copies in a row, and they count toward the ceiling', () => {
  const base = draftOf(SETTINGS_READ);
  const [first, second] = base.messages;
  const draft = {
    ...base,
    settings: { ...base.settings, stop_mode: 'time' as const, loop: false },
    messages: [{ ...first!, repeat: 3 }, second!],
  };

  expect(roundSteps(draft).map((step) => [step.number, step.copy])).toEqual([
    [1, 0],
    [1, 1],
    [1, 2],
    [2, 0],
  ]);
  expect(upToOf(draft)).toBe(draft.settings.targets.length * 4);
  expect(bodyOf(draft, '').settings.messages?.map((message) => message.repeat)).toEqual([3, 1]);
  expect(sameDraft(draft, base)).toBe(false);
  const labels = buildBlocks(t, draft, [])
    .flatMap((block) => (block.kind === 'chat' ? block.steps : []))
    .map((step) => step.label);
  expect(labels).toContain('Сообщение 1 · 3-й раз');
});

test('which messages are filled', () => {
  const draft = draftOf(SETTINGS_READ);
  const empty = { id: 9, kind: 'text' as const, text: ' ', photo: null, post: '', repeat: 1 };
  const badPost = { ...empty, kind: 'post' as const, post: 't.me/channel' };

  expect(isFilled(draft.messages[0]!, draft, 0)).toBe(true);
  expect(isFilled(draft.messages[1]!, draft, 1)).toBe(true);
  expect(isFilled(empty, draft, 1)).toBe(false);
  expect(isFilled(badPost, draft, 1)).toBe(false);
  const ai = {
    ...draft,
    settings: { ...draft.settings, first_message: 'ai' as const, ai_brief: 'x' },
  };
  expect(isFilled(empty, ai, 0)).toBe(true);
});

test('row views name the state, the time and the tone', () => {
  const views = ctx.board.rows.map((item) => rowView(t, item, ctx));

  expect(views[0]).toEqual({ label: 'Пишет', tone: 'success', when: 'отправлено 10:05' });
  expect(views[1]).toMatchObject({
    label: 'Ждёт до 15:40',
    tone: 'warning',
    when: 'пишет в 15:40',
  });
  expect(views[2]).toMatchObject({
    label: 'Пропущен: только админы',
    tone: 'danger',
    when: 'пропущен 10:03',
  });
  const stopped = {
    ...ctx,
    board: board({ campaign: { ...ctx.board.campaign, status: 'stopped' } }),
  };
  expect(rowView(t, row({ state: 'waiting' }), stopped).label).toBe('Пауза');
  // The run's stop fired before the chat played its rounds: over, not paused.
  const finished = {
    ...ctx,
    board: board({ campaign: { ...ctx.board.campaign, status: 'done' } }),
  };
  const cut = row({ state: 'writing', sent_total: 1, last_sent_at: '2026-10-06T04:11:00Z' });
  expect(rowView(t, cut, finished)).toEqual({
    label: 'Не дописан: стоп рассылки',
    tone: 'warning',
    when: 'отправлено 04:11',
  });
  expect(rowView(t, row({ state: 'round_done', sent_total: 2 }), finished).label).toBe(
    'Не дописан: стоп рассылки',
  );
  expect(rowView(t, row({ state: 'round_done', sent_total: 6 }), finished).label).toBe('Готово');
  expect(inGroup(cut, 'cut', 'done')).toBe(true);
  expect(inGroup(cut, 'ok', 'done')).toBe(false);
  // Endless rounds have no plan to fall short of: the stop is how they end.
  expect(rowView(t, row({ state: 'writing', planned_total: null }), finished).label).not.toBe(
    'Не дописан: стоп рассылки',
  );
  const kept = row({
    state: 'skipped',
    skip_reason: 'deleted',
    ignore_deleted: true,
    active: true,
  });
  expect(rowView(t, kept, ctx)).toEqual({
    label: 'Вернётся в следующем круге',
    tone: 'info',
    when: '—',
  });
  // In a finished campaign it is skipped for this run, as before.
  expect(rowView(t, { ...kept, active: false }, ctx).tone).toBe('danger');
  // Every chat rests on its own clock: the row shows its own end, not the campaign's.
  expect(
    rowView(t, row({ state: 'round_done', next_action_at: '2026-10-06T16:30:00Z' }), ctx),
  ).toMatchObject({ label: 'Отдых до 16:30', when: 'круг 2 в 16:30' });
  const other = rowView(
    t,
    row({ state: 'round_done', round: 4, next_action_at: '2026-10-06T13:05:00Z' }),
    {
      ...ctx,
      board: board({ campaign: { ...ctx.board.campaign, rest_until: '2026-10-06T12:30:00Z' } }),
    },
  );
  expect(other).toMatchObject({ label: 'Отдых до 13:05', when: 'круг 5 в 13:05' });
  // Older data with no time yet: nobody is waited for, it is just queued for the next round.
  const queued = rowView(t, row({ state: 'round_done', round: 8 }), ctx);
  expect(queued).toMatchObject({ label: 'Круг пройден', when: 'в очереди на следующий круг' });
  expect(queued.when).not.toContain('ждёт');
  for (const state of [
    'pending_approval',
    'joining',
    'captcha',
    'reconnecting',
    'waiting_account',
    'queued',
  ] as const) {
    expect(rowView(t, row({ state, requested_at: '2026-10-06T10:00:00Z' }), ctx).label).not.toBe(
      '',
    );
  }
  expect(rowView(t, row({ state: 'done', last_sent_at: null }), ctx).when).toBe('готово');
  expect(rowView(t, row({ state: 'skipped', skip_reason: 'not_approved' }), ctx).label).toBe(
    'Пропущен: не приняли за 24 ч',
  );
});

test('a writing chat counts down to its next message', () => {
  const soon = '2026-10-06T12:00:45Z';
  const writing = row({
    state: 'writing',
    last_sent_at: '2026-10-06T11:59:00Z',
    next_action_at: soon,
  });

  expect(rowView(t, writing, ctx).countdownTo).toBe(Date.parse(soon));
  expect(rowView(t, { ...writing, next_action_at: '2026-10-06T11:59:50Z' }, ctx)).toMatchObject({
    when: 'отправлено 11:59',
    countdownTo: undefined,
  });
  expect(rowView(t, { ...writing, next_action_at: null }, ctx).countdownTo).toBeUndefined();
});

test('rows are ordered by importance once, and groups split them', () => {
  const rows = [
    row({ chat_key: 'q' }),
    row({ chat_key: 'w', state: 'writing' }),
    row({ chat_key: 'c', state: 'captcha' }),
  ];
  const order = orderOf(rows);

  expect(order).toEqual(['c', 'w', 'q']);
  const later = [...rows, row({ chat_key: 'new', state: 'reconnecting' })];
  expect(applyOrder(later, order).map((item) => item.chat_key)).toEqual(['c', 'w', 'q', 'new']);
  expect(priority(row({ state: 'pending_approval' }))).toBe(3);
  expect(inGroup(row({ state: 'captcha' }), 'attention')).toBe(true);
  expect(inGroup(row({ state: 'skipped' }), 'skipped')).toBe(true);
  expect(inGroup(row({ state: 'done' }), 'ok')).toBe(true);
  expect(allResting([row({ state: 'round_done' })])).toBe(true);
  expect(chatLabel(row({ raw: 'https://t.me/SpaceTeamVeriff' }))).toBe('SpaceTeamVeriff');
  expect(chatLabel(row({ raw: 't.me/+AbC' }))).toBe('+AbC');
  expect(chatLabel(row({ raw: '@alpha', title: 'Alpha' }))).toBe('Alpha');
  expect(allResting([])).toBe(false);
});

test('history lines read every kind', () => {
  const at = '2026-10-06T10:00:00Z';
  const line = (kind: string, extra: Record<string, unknown> = {}) =>
    historyLine(t, { at, round: 1, kind, ...extra } as never, {
      time,
      nameOf: (id) => `name-${id}`,
      approvalHours: 6,
    });

  expect(line('sent', { text: 'hi' })).toEqual({ text: 'hi', tone: 'sent' });
  expect(line('deleted', { text: 'hi' }).tone).toBe('deleted');
  expect(line('deleted').tone).toBe('skipped');
  expect(line('unconfirmed', { text: 'hi' }).text).toContain('hi');
  expect(line('failed', { detail: 'RPCError' }).text).toContain('RPCError');
  expect(line('joined', { detail: String(Date.parse(at) / 1000 + 3600) }).text).toContain('11:00');
  expect(line('joined', { detail: String(Date.parse(at) / 1000) }).text).toContain('сразу');
  expect(line('requested').text).toContain('6 ч');
  expect(line('handed', { detail: 'a1' }).text).toContain('name-a1');
  expect(line('handed').text).toBe('Чат передан вручную');
  expect(line('skipped', { detail: 'manual' }).text).toContain('вручную');
  expect(line('approved').text).toBe('Заявку приняли');
});

test('the pipeline view for a draft, a run and a stall', () => {
  const settings = draftOf(SETTINGS_READ).settings;
  const draftBoard = board({ phase: 'draft', rows: [] });
  const draft = pipelineView(t, {
    board: draftBoard,
    settings,
    missing: ['выбрать аккаунты'],
    time,
    nameOf: (id) => id,
  });
  expect(draft.action).toMatchObject({ kind: 'start', disabled: true });
  expect(draft.notice.text).toContain('выбрать аккаунты');
  expect(draft.progress).toBeNull();

  const running = pipelineView(t, {
    board: board({ resumed_at: '2026-10-06T10:02:00Z' }),
    settings,
    missing: [],
    time,
    nameOf: (id) => id,
  });
  expect(running.action).toMatchObject({ kind: 'stop', disabled: false });
  expect(running.badge.label).toBe('Идёт');
  expect(running.nodes.map((node) => node.id)).toEqual([
    'accounts',
    'chats',
    'join',
    'chain',
    'rounds',
  ]);
  expect(running.progress).toEqual({ sent: 4, total: 18 });
  expect(running.chips.map((chip) => chip.label)).toEqual(['Продолжено после перезапуска · 10:02']);

  const stalled = pipelineView(t, {
    board: board({
      phase: 'stalled',
      accounts: [
        { account_id: 'a1', state: 'halted', halted_reason: 'peer_flood', busy_owner: null },
        { account_id: 'a2', state: 'busy', halted_reason: null, busy_owner: 'warming' },
      ],
      counters: { ...board().counters, handed: 2 },
    }),
    settings,
    missing: [],
    time,
    nameOf: (id) => `n-${id}`,
  });
  expect(stalled.action).toMatchObject({ kind: 'resume', disabled: true });
  expect(stalled.extras.map((extra) => extra.tone)).toEqual(['warning', 'info']);
  // peer_flood has no halt wording: the name stands alone, no raw code.
  expect(stalled.extras[0]!.text).toBe('Выбыли: n-a1 — их чаты переданы другим аккаунтам.');
  expect(stalled.extras[1]!.text).toContain('n-a2 (прогрев)');
  for (const phase of ['joining', 'resting', 'stopped', 'done', 'failed', 'stopping'] as const) {
    const view = pipelineView(t, {
      board: board({ phase }),
      settings,
      missing: [],
      time,
      nameOf: (id) => id,
    });
    expect(view.notice.text).not.toBe('');
  }
});

test('the node a run is on is current, and a live run is green', () => {
  const settings = draftOf(SETTINGS_READ).settings;
  const at = (phase: ChatBroadcastBoard['phase']) =>
    pipelineView(t, { board: board({ phase }), settings, missing: [], time, nameOf: (id) => id });
  const states = (phase: ChatBroadcastBoard['phase']) =>
    Object.fromEntries(at(phase).nodes.map((node) => [node.id, node.state]));

  // Joining is where the run is, not a step it skipped on the way to the chain.
  expect(states('joining')).toMatchObject({ join: 'current', chain: 'done', rounds: 'upcoming' });
  expect(states('running')).toMatchObject({ join: 'done', rounds: 'current' });
  expect(states('resting')).toMatchObject({ rounds: 'current' });
  expect(states('done')).toMatchObject({ join: 'done', rounds: 'done' });
  expect(states('stopped')).toMatchObject({ join: 'done', rounds: 'upcoming' });
  expect(states('draft')).toMatchObject({ join: 'upcoming', rounds: 'upcoming' });
  // An info badge would be the card's own tint and lose its pill.
  expect(at('joining').badge.tone).toBe('success');
  expect(at('running').badge.tone).toBe('success');
});

test('the preview plays the draft with its own numbers', () => {
  const draft = draftOf(SETTINGS_READ);
  const blocks = buildBlocks(t, draft, []);

  const chats = blocks.filter((block) => block.kind === 'chat');
  expect(chats.map((block) => block.title)).toEqual(['@alpha', 't.me/+AbCdEfGh123', 'Круг 2 из 3']);
  expect(blocks.at(-1)).toMatchObject({ kind: 'divider', strong: true });
  expect(clock(90)).toBe('15:30');
  expect(resolveText('{a|b} {group_title}', 1, '@x')).toBe('b @x');
  expect(roundsOf(draft)).toBe(3);
  expect(upToOf(draft)).toBe(12);
  expect(warningsOf(t, draft)).toEqual({ blocking: [], soft: [] });

  const own = {
    ...draft,
    settings: { ...draft.settings, target_mode: 'own' as const, loop: false },
  };
  expect(buildBlocks(t, own, ['Группа']).filter((block) => block.kind === 'chat')).toHaveLength(1);
  expect(upToOf(own)).toBeNull();
  const timeStop = {
    ...draft,
    settings: { ...draft.settings, stop_mode: 'time' as const, rounds: 0 },
  };
  expect(buildBlocks(t, timeStop, []).at(-1)).toMatchObject({ label: 'Стоп: через 6 ч' });
  expect(roundsOf(timeStop)).toBeNull();
});

test('warnings block an empty campaign and warn about risky settings', () => {
  const draft = draftOf({
    ...SETTINGS_READ,
    account_ids: [],
    settings: { targets: [], messages: [{ text: ' ' }] },
  });
  expect(warningsOf(t, draft).blocking).toHaveLength(3);

  const flat = draftOf({
    ...SETTINGS_READ,
    settings: {
      targets: ['@a'],
      randomize: false,
      join_delay_minutes: 0,
      messages: [{ text: 'same text' }, { text: '' }],
    },
  });
  expect(warningsOf(t, flat).soft).toHaveLength(3);
});

test('conflict codes are read off the error envelope', () => {
  expect(conflictCode({ error: { code: 'conflict', message: 'campaign_changed' } })).toBe(
    'campaign_changed',
  );
  expect(conflictCode({ error: { code: 'invalid' } })).toBeNull();
  expect(conflictCode(null)).toBeNull();
});

test('a chat whose account rests says why and when it writes, not a countdown that repeats', () => {
  const resting = board({
    accounts: [
      {
        account_id: 'a1',
        state: 'resting',
        halted_reason: null,
        busy_owner: null,
        resting_until: '2026-10-06T14:32:00Z',
        rest_reason: 'day_limit',
      },
      { account_id: 'a2', state: 'active', halted_reason: null, busy_owner: null },
    ],
  });
  const view = rowView(t, row({ state: 'waiting', next_action_at: '2026-10-06T12:01:00Z' }), {
    ...ctx,
    board: resting,
  });

  expect(view).toEqual({
    label: 'Аккаунт отдыхает: лимит в сутки до 14:32',
    tone: 'warning',
    when: 'пишет в 14:32',
  });
  const other = rowView(t, row({ state: 'waiting', account_id: 'a2' }), { ...ctx, board: resting });
  expect(other.label).not.toContain('отдыхает');

  const pipeline = pipelineView(t, {
    board: resting,
    settings: draftOf(SETTINGS_READ).settings,
    missing: [],
    time,
    nameOf: (id) => `n-${id}`,
  });
  expect(pipeline.extras.map((extra) => extra.text)).toEqual([
    expect.stringContaining('n-a1 (лимит в сутки до 14:32)'),
  ]);
});

test('quarantine reads as a rest reason and a recovering account gets its own note', () => {
  const spam = board({
    accounts: [
      {
        account_id: 'a1',
        state: 'resting',
        halted_reason: null,
        busy_owner: null,
        resting_until: '2026-10-06T14:32:00Z',
        rest_reason: 'spam_quarantine',
        spam_recovery: 'quarantine',
        spam_recovery_until: '2026-10-06T14:32:00Z',
      },
      {
        account_id: 'a2',
        state: 'active',
        halted_reason: null,
        busy_owner: null,
        spam_recovery: 'recovering',
        spam_recovery_until: '2026-10-09T10:00:00Z',
      },
    ],
  });
  const texts = pipelineView(t, {
    board: spam,
    settings: draftOf(SETTINGS_READ).settings,
    missing: [],
    time,
    nameOf: (id) => `n-${id}`,
  }).extras.map((extra) => extra.text);

  expect(texts).toEqual([
    expect.stringContaining('n-a1 (карантин после спам-блока до 14:32)'),
    expect.stringContaining('n-a2 (восстановление ⅓ до 10:00)'),
  ]);
});

test('a draft starts with a 24 h quarantine and 3 recovery days and keeps the saved ones', () => {
  expect(DEFAULT_SETTINGS).toMatchObject({ spam_quarantine_hours: 24, spam_recovery_days: 3 });
  const saved = draftOf({
    ...SETTINGS_READ,
    settings: { ...SETTINGS_READ.settings, spam_quarantine_hours: 0, spam_recovery_days: 7 },
  });

  expect(saved.settings).toMatchObject({ spam_quarantine_hours: 0, spam_recovery_days: 7 });
  expect(bodyOf(saved, 'stamp').settings).toMatchObject({
    spam_quarantine_hours: 0,
    spam_recovery_days: 7,
  });
});

const settingsOf = () => draftOf(SETTINGS_READ).settings;
const noticeOf = (over: Partial<ChatBroadcastBoard>, nameOf = (id: string) => id) =>
  pipelineView(t, { board: board(over), settings: settingsOf(), missing: [], time, nameOf }).notice;

test('a stalled run says why by the code the run left, and any other value keeps the general text', () => {
  const stalled = (last_error: string | null) =>
    noticeOf({ phase: 'stalled', campaign: { ...CAMPAIGN, status: 'stalled', last_error } });

  expect(stalled('accounts_spam')).toMatchObject({
    tone: 'danger',
    text: expect.stringContaining('спам-блок Telegram'),
  });
  expect(stalled('accounts_errors').text).toContain('повторяющихся ошибок');
  expect(stalled('accounts_dead').text).toContain('сессии аккаунтов недействительны');
  expect(stalled('accounts_busy').text).toContain('заняты другой рассылкой');
  const general = stalled(null).text;
  expect(general).toContain('у всех аккаунтов спам-блок, ограничение или они заняты');
  // The code the old engine left, and one nobody knows, read as before.
  expect(stalled('AccountBusy').text).toBe(general);
  expect(stalled('something_else').text).toBe(general);
  expect(
    new Set(
      ['accounts_spam', 'accounts_errors', 'accounts_dead', 'accounts_busy'].map(
        (c) => stalled(c).text,
      ),
    ).size,
  ).toBe(4);
});

test('a running run with nobody writing says it waits for accounts to come back', () => {
  const idleCounters = { ...board().counters, accounts_working: 0 };

  expect(noticeOf({ counters: idleCounters })).toMatchObject({
    tone: 'info',
    text: expect.stringContaining('Ждём освободившиеся аккаунты'),
  });
  expect(noticeOf({}).text).toContain('Рассылка идёт · чатов ждут паузы');
  // Only a run that is going: a stopped one is not "waiting for accounts".
  expect(noticeOf({ phase: 'stopped', counters: idleCounters }).text).not.toContain('Ждём');
});

test('while every chat rests the notice names the first one back, not a round', () => {
  const view = noticeOf({
    phase: 'resting',
    campaign: { ...CAMPAIGN, round: 3, rest_until: '2026-10-06T16:30:00Z' },
  });

  expect(view.text).toContain('ближайший вернётся в 16:30');
  expect(view.text).not.toContain('Круг 3');
  expect(noticeOf({ phase: 'resting' }).text).toContain('в —');
});

test('the rounds node shows the campaign round, the laggard, and each row its own', () => {
  const laggard = board({
    campaign: { ...CAMPAIGN, round: 2 },
    rows: [row({ chat_key: 'a', round: 2 }), row({ chat_key: 'b', round: 5 })],
  });
  const view = pipelineView(t, {
    board: laggard,
    settings: settingsOf(),
    missing: [],
    time,
    nameOf: (id) => id,
  });

  expect(view.nodes.find((node) => node.id === 'rounds')!.sub).toBe('круг 2 из 3');
  expect(laggard.rows.map((r) => r.round)).toEqual([2, 5]);
});

test('an account halted by a worker crash or repeated errors is named with its reason', () => {
  const extra = (reason: string | null) =>
    pipelineView(t, {
      board: board({
        accounts: [{ account_id: 'a1', state: 'halted', halted_reason: reason, busy_owner: null }],
      }),
      settings: settingsOf(),
      missing: [],
      time,
      nameOf: (id) => `n-${id}`,
    }).extras[0]!.text;

  expect(extra('worker_crash')).toContain('n-a1 (сбой в работе аккаунта)');
  expect(extra('errors_in_a_row')).toContain('n-a1 (слишком много ошибок подряд)');
  expect(extra('spam_block')).toContain('n-a1 (спам-блок)');
  expect(extra(null)).toContain('Выбыли: n-a1 —');
});
