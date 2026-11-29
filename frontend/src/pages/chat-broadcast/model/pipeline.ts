// The pipeline card, read off the board and the saved settings: the badge, the one main
// button, the five nodes, the notice and the counters. Pure — the page passes `t`, the
// clock and an account-name lookup.
import type { TFunction } from 'i18next';

import type { ChatBroadcastBoard, ChatBroadcastBoardAccount } from '@/shared/api';
import type { BadgeTone, StepState } from '@/shared/ui';

import type { Settings } from './draft';

type NoticeTone = 'info' | 'success' | 'warning' | 'danger';
type ChatBroadcastPhase = ChatBroadcastBoard['phase'];

export type PipelineAction = 'start' | 'stop' | 'resume' | 'restart';

export type PipelineView = {
  badge: { label: string; tone: BadgeTone };
  action: { kind: PipelineAction; label: string; disabled: boolean };
  nodes: { id: string; label: string; sub: string; state: StepState }[];
  notice: { tone: NoticeTone; text: string };
  extras: { tone: NoticeTone; text: string }[];
  stats: { id: string; label: string; value: number }[];
  progress: { sent: number; total: number | null } | null;
  chips: { label: string; tone: BadgeTone }[];
};

// A live run is green, as on the neighbours' pipelines. It used to be info, and an info
// badge is the pipeline card's own tint: on the card it lost its pill and read as loose text.
const BADGE_TONE: Record<ChatBroadcastPhase, BadgeTone> = {
  draft: 'neutral',
  joining: 'success',
  running: 'success',
  resting: 'neutral',
  stopping: 'neutral',
  stopped: 'neutral',
  done: 'success',
  failed: 'danger',
  stalled: 'danger',
};

const LIVE: ChatBroadcastPhase[] = ['joining', 'running', 'resting', 'stopping'];

export function delayLabel(t: TFunction, minutes: number): string {
  return t(`chatBroadcast.settings.pace.delay${String(minutes)}`);
}

type Inputs = {
  board: ChatBroadcastBoard;
  settings: Settings;
  // What the settings dialog would refuse to launch; empty when ready.
  missing: string[];
  time: (iso: string) => string;
  nameOf: (id: string) => string;
};

function actionOf(t: TFunction, phase: ChatBroadcastPhase, inputs: Inputs): PipelineView['action'] {
  if (LIVE.includes(phase)) {
    return {
      kind: 'stop',
      label: t('chatBroadcast.pipeline.stop'),
      disabled: phase === 'stopping',
    };
  }
  if (phase === 'done') {
    return {
      kind: 'restart',
      label: t('chatBroadcast.pipeline.restart'),
      disabled: inputs.missing.length > 0,
    };
  }
  if (phase === 'draft') {
    return {
      kind: 'start',
      label: t('chatBroadcast.pipeline.start'),
      disabled: inputs.missing.length > 0,
    };
  }
  const anyFree = inputs.board.accounts.some((account) => account.state === 'active');
  return {
    kind: 'resume',
    label: t('chatBroadcast.pipeline.resume'),
    disabled: !anyFree || inputs.missing.length > 0,
  };
}

// Accounts, chats and the chain are conditions: met or not. Joining and the rounds are
// where a run actually is, so while it is there that node is current — otherwise the
// stepper's rail showed the step being worked on as not reached, between two done ones.
function roundsState(phase: ChatBroadcastPhase): StepState {
  if (phase === 'done') return 'done';
  return phase === 'running' || phase === 'resting' ? 'current' : 'upcoming';
}

function nodesOf(t: TFunction, inputs: Inputs): PipelineView['nodes'] {
  const { board, settings } = inputs;
  const counters = board.counters;
  const own = settings.target_mode === 'own';
  const chain =
    board.chain_length === 0
      ? t('chatBroadcast.pipeline.sub.noChain')
      : t('chatBroadcast.pipeline.sub.chain', { count: board.chain_length });
  const ai = settings.first_message === 'ai' || settings.randomize;
  const started = board.phase !== 'draft';
  const rounds = counters.rounds ?? null;
  const round = Math.max(1, board.campaign.round);
  let roundSub: string;
  if (!started) {
    roundSub =
      rounds === null
        ? t('chatBroadcast.pipeline.sub.endless')
        : t('chatBroadcast.pipeline.sub.roundsPlanned', { count: rounds });
  } else if (board.phase === 'done' && rounds !== null) {
    roundSub = t('chatBroadcast.pipeline.sub.roundsDone', { rounds });
  } else {
    roundSub =
      rounds === null
        ? t('chatBroadcast.pipeline.sub.roundEndless', { round })
        : t('chatBroadcast.pipeline.sub.round', { round, rounds });
  }
  let joinSub =
    settings.join_delay_minutes === 0
      ? t('chatBroadcast.pipeline.sub.joinNow')
      : t('chatBroadcast.pipeline.sub.joinAfter', {
          delay: delayLabel(t, settings.join_delay_minutes).toLowerCase(),
        });
  if (board.phase === 'joining') {
    joinSub = t('chatBroadcast.pipeline.sub.joined', {
      joined: counters.joined,
      chats: counters.chats,
    });
  } else if (started && counters.chats > 0 && counters.joined >= counters.chats) {
    joinSub = t('chatBroadcast.pipeline.sub.allJoined');
  }
  let chatsSub: string;
  if (counters.chats > 0) {
    chatsSub = t('chatBroadcast.pipeline.sub.chats', { count: counters.chats });
  } else if (own) {
    chatsSub = t('chatBroadcast.pipeline.sub.ownChats');
  } else {
    chatsSub =
      settings.targets.length > 0
        ? t('chatBroadcast.pipeline.sub.chats', { count: settings.targets.length })
        : t('chatBroadcast.pipeline.sub.noChats');
  }
  return [
    {
      id: 'accounts',
      label: t('chatBroadcast.pipeline.nodes.accounts'),
      sub:
        counters.accounts === 0
          ? t('chatBroadcast.pipeline.sub.noAccounts')
          : t('chatBroadcast.pipeline.sub.accounts', {
              working: counters.accounts_working,
              total: counters.accounts,
            }),
      state: counters.accounts_working > 0 ? 'done' : 'upcoming',
    },
    {
      id: 'chats',
      label: t('chatBroadcast.pipeline.nodes.chats'),
      sub: chatsSub,
      state: counters.chats > 0 || own || settings.targets.length > 0 ? 'done' : 'upcoming',
    },
    {
      id: 'join',
      label: t('chatBroadcast.pipeline.nodes.join'),
      sub: joinSub,
      state: board.phase === 'joining' ? 'current' : started ? 'done' : 'upcoming',
    },
    {
      id: 'chain',
      label: t('chatBroadcast.pipeline.nodes.chain'),
      sub: ai && board.chain_length > 0 ? t('chatBroadcast.pipeline.sub.ai', { chain }) : chain,
      state: board.chain_length > 0 ? 'done' : 'upcoming',
    },
    {
      id: 'rounds',
      label: t('chatBroadcast.pipeline.nodes.rounds'),
      sub: roundSub,
      state: roundsState(board.phase),
    },
  ];
}

// The run names why it stalled in `last_error`; an older or unknown value keeps the
// general text.
function stalledText(t: TFunction, code: string | null): string {
  switch (code) {
    case 'accounts_spam':
      return t('chatBroadcast.pipeline.notice.stalledSpam');
    case 'accounts_errors':
      return t('chatBroadcast.pipeline.notice.stalledErrors');
    case 'accounts_dead':
      return t('chatBroadcast.pipeline.notice.stalledDead');
    case 'accounts_busy':
      return t('chatBroadcast.pipeline.notice.stalledBusy');
    default:
      return t('chatBroadcast.pipeline.notice.stalled');
  }
}

function noticeOf(t: TFunction, inputs: Inputs): PipelineView['notice'] {
  const { board, settings } = inputs;
  const counters = board.counters;
  const campaign = board.campaign;
  switch (board.phase) {
    case 'draft':
      return inputs.missing.length > 0
        ? {
            tone: 'info',
            text: t('chatBroadcast.pipeline.notice.draft', { missing: inputs.missing.join(', ') }),
          }
        : { tone: 'info', text: t('chatBroadcast.pipeline.notice.draftReady') };
    case 'joining':
      return {
        tone: 'info',
        text: t('chatBroadcast.pipeline.notice.joining', {
          joined: counters.joined,
          pending: counters.pending_approval,
          delay: delayLabel(t, settings.join_delay_minutes).toLowerCase(),
        }),
      };
    case 'running':
      // Nobody is writing right now (busy, resting or halted): the run is not stuck, it
      // waits for an account to come back.
      return counters.accounts_working === 0
        ? { tone: 'info', text: t('chatBroadcast.pipeline.notice.runningIdle') }
        : {
            tone: 'success',
            text: t('chatBroadcast.pipeline.notice.running', { waiting: counters.waiting }),
          };
    case 'resting':
      return {
        tone: 'info',
        text: t('chatBroadcast.pipeline.notice.resting', {
          time: campaign.rest_until ? inputs.time(campaign.rest_until) : '—',
        }),
      };
    case 'stopped':
      return {
        tone: 'info',
        text: t('chatBroadcast.pipeline.notice.stopped', {
          time: board.finished_at ? inputs.time(board.finished_at) : '—',
        }),
      };
    case 'done':
      return {
        tone: 'success',
        text: t('chatBroadcast.pipeline.notice.done', {
          sent: counters.sent,
          chats: counters.chats,
          skipped: counters.skipped,
        }),
      };
    case 'failed':
      return {
        tone: 'danger',
        text: t('chatBroadcast.pipeline.notice.failed', { error: campaign.last_error ?? '—' }),
      };
    case 'stalled':
      return { tone: 'danger', text: stalledText(t, campaign.last_error ?? null) };
    default:
      return { tone: 'info', text: t('chatBroadcast.pipeline.notice.stopping') };
  }
}

// "daily limit until 14:32" — why the account rests and when it is back.
export function restLabel(
  t: TFunction,
  account: ChatBroadcastBoardAccount,
  time: (iso: string) => string,
): string {
  const reason = t(`chatBroadcast.restReason.${account.rest_reason ?? 'other'}`, {
    defaultValue: t('chatBroadcast.restReason.other'),
  });
  const until = account.resting_until;
  return until ? `${reason} ${t('chatBroadcast.restUntil', { time: time(until) })}` : reason;
}

// Why an account dropped out of the run; empty for a reason the board has no words for.
function haltLabel(t: TFunction, account: ChatBroadcastBoardAccount): string {
  return account.halted_reason
    ? t(`chatBroadcast.haltReason.${account.halted_reason}`, { defaultValue: '' })
    : '';
}

export function pipelineView(t: TFunction, inputs: Inputs): PipelineView {
  const { board } = inputs;
  const counters = board.counters;
  const halted = board.accounts.filter((account) => account.state === 'halted');
  const busy = board.accounts.filter((account) => account.state === 'busy');
  const resting = board.accounts.filter((account) => account.state === 'resting');
  const extras: PipelineView['extras'] = [];
  if (halted.length > 0 && board.phase !== 'draft') {
    extras.push({
      tone: 'warning',
      text: t('chatBroadcast.pipeline.notice.halted', {
        names: halted
          .map((account) => {
            const name = inputs.nameOf(account.account_id);
            const reason = haltLabel(t, account);
            return reason === '' ? name : `${name} (${reason})`;
          })
          .join(', '),
      }),
    });
  }
  if (resting.length > 0) {
    extras.push({
      tone: 'info',
      text: t('chatBroadcast.pipeline.notice.accountsResting', {
        names: resting
          .map(
            (account) =>
              `${inputs.nameOf(account.account_id)} (${restLabel(t, account, inputs.time)})`,
          )
          .join(', '),
      }),
    });
  }
  const recovering = board.accounts.filter((account) => account.spam_recovery === 'recovering');
  if (recovering.length > 0) {
    extras.push({
      tone: 'info',
      text: t('chatBroadcast.pipeline.notice.accountsRecovering', {
        names: recovering
          .map((account) => {
            const name = inputs.nameOf(account.account_id);
            const until = account.spam_recovery_until;
            return until
              ? `${name} (${t('chatBroadcast.recoveringUntil', { time: inputs.time(until) })})`
              : name;
          })
          .join(', '),
      }),
    });
  }
  if (busy.length > 0) {
    extras.push({
      tone: 'info',
      text: t('chatBroadcast.pipeline.notice.busy', {
        names: busy
          .map(
            (account) =>
              `${inputs.nameOf(account.account_id)} (${t(`chatBroadcast.busy.${account.busy_owner ?? 'warming'}`)})`,
          )
          .join(', '),
      }),
    });
  }
  const chips: PipelineView['chips'] = [];
  if (counters.handed > 0) {
    chips.push({
      label: t('chatBroadcast.pipeline.handed', { count: counters.handed }),
      tone: 'neutral',
    });
  }
  if (board.resumed_at) {
    chips.push({
      label: t('chatBroadcast.pipeline.resumed', { time: inputs.time(board.resumed_at) }),
      tone: 'info',
    });
  }
  const pendingLabel =
    board.phase === 'joining'
      ? {
          id: 'pending',
          label: t('chatBroadcast.pipeline.stats.waitingApproval'),
          value: counters.pending_approval,
        }
      : {
          id: 'waiting',
          label: t('chatBroadcast.pipeline.stats.waitingJoin'),
          value: counters.waiting,
        };
  return {
    badge: { label: t(`chatBroadcast.phase.${board.phase}`), tone: BADGE_TONE[board.phase] },
    action: actionOf(t, board.phase, inputs),
    nodes: nodesOf(t, inputs),
    notice: noticeOf(t, inputs),
    extras,
    stats: [
      {
        id: 'accounts',
        label: t('chatBroadcast.pipeline.stats.accounts'),
        value: counters.accounts,
      },
      { id: 'chats', label: t('chatBroadcast.pipeline.stats.chats'), value: counters.chats },
      { id: 'sent', label: t('chatBroadcast.pipeline.stats.sent'), value: counters.sent },
      pendingLabel,
      { id: 'skipped', label: t('chatBroadcast.pipeline.stats.skipped'), value: counters.skipped },
    ],
    progress:
      board.phase === 'draft' ? null : { sent: counters.sent, total: counters.planned ?? null },
    chips,
  };
}
