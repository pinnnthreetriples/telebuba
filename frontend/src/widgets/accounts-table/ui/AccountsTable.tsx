import { type CellContext, type ColumnDef } from '@tanstack/react-table';
import { createContext, type ReactNode, useContext } from 'react';
import { useTranslation } from 'react-i18next';

import {
  AccountAvatar,
  accountAvatarTint,
  accountDisplayName,
  ProtectionBadge,
  StatusBadge,
} from '@/entities/account';
import { proxyTypeLabel } from '@/entities/proxy';
import type { AccountRead } from '@/shared/api';
import { verdictFill } from '@/shared/design-system';
import { cn, type FeedbackResult } from '@/shared/lib';
import {
  Badge,
  Card,
  DataTable,
  Icon,
  IconButton,
  ProgressBar,
  Spinner,
  StatusIcon,
  type DataTableColumnMeta,
} from '@/shared/ui';

interface AccountsTableProps {
  data: AccountRead[];
  onCheck: (accountId: string) => void;
  onDelete: (accountId: string) => void;
  onOpen?: (account: AccountRead) => void;
  onProfile?: (account: AccountRead) => void;
  onOpenWeb?: (accountId: string) => void;
  // The mobile account's Android container. Without it the phone button is not drawn;
  // with the feature switched off it is drawn disabled, its tooltip saying why.
  onOpenMobile?: (accountId: string) => void;
  // An account with no mobile device yet: with this the phone button asks to add one
  // (the page confirms it first); without it the button stays disabled, saying why.
  onAddMobile?: (account: AccountRead) => void;
  emulatorEnabled?: boolean;
  openMobileBusyIds?: ReadonlySet<string>;
  // A set, not one id: two rows can have a check or a delete in flight at once.
  busyIds: ReadonlySet<string>;
  // Its own set, kept apart from busyIds: opening web must not disable the row's
  // check/delete, and the globe's spinner must not light up during a check.
  openWebBusyIds?: ReadonlySet<string>;
  // Verdict of the row's last check, while it is being flashed. Absent = the
  // button shows its ordinary refresh glyph.
  checkResults: Readonly<Record<string, FeedbackResult>>;
  // Rows the page has selected: tinted, so the selection reads at a glance.
  selectedIds?: ReadonlySet<string>;
  // Slots the page fills from the folder widget: the checkbox + drag grip before the
  // avatar, and the folder tag under the @username.
  renderPick?: (account: AccountRead) => ReactNode;
  renderTags?: (account: AccountRead) => ReactNode;
  // The card is the bottom of a panel whose top edge (the folder tabs) sits on it.
  joined?: boolean;
}

// Row avatar: the shared account avatar (cached Telegram photo, else initials),
// with the status-tinted fallback the design specifies for this table.
function RowAvatar({ account }: { account: AccountRead }) {
  return (
    <AccountAvatar
      account={account}
      className="size-tile shrink-0 rounded-full"
      fallbackClassName={`text-body font-medium ${accountAvatarTint(account.status)}`}
    />
  );
}

// Trust Score is real (computed by the backend from session/spam/age signals).
// The 3-tier band mirrors the design's thresholds, as text tokens: the bar takes
// `bg-current` off the same class, so bar and number cannot disagree.
function trustTone(score: number): string {
  return score >= 70 ? 'text-success-deep' : score >= 45 ? 'text-warning-deep' : 'text-danger';
}

// Real device fingerprint — immutable, set at registration.
function deviceLabel(account: AccountRead): string {
  return [account.device_model, account.device_system_version].filter(Boolean).join(' · ') || '—';
}

// Real proxy column, sourced from the account's assigned pool proxy. Dot tone is
// the token the connectivity state means, not a hex of its own.
function proxyDotTone(status: string | null | undefined): string {
  if (status === 'tcp_working') return 'bg-success';
  if (status === 'failed') return 'bg-danger';
  return 'bg-line-strong';
}
// The flag already says the country, so the text is the proxy type alone.
function proxyMeta(account: AccountRead): string {
  return account.proxy_type ? proxyTypeLabel(account.proxy_type) : '';
}

interface RowSlots {
  renderPick?: (account: AccountRead) => ReactNode;
  renderTags?: (account: AccountRead) => ReactNode;
}
const RowSlotsContext = createContext<RowSlots>({});

// Avatar, name, @username and the page's slots around them. A module-level component
// rather than an inline arrow like the other cells: flexRender mounts a cell function as
// a component, so a fresh arrow per render remounted the cell on every parent render —
// which would drop a row checkbox's focus on each toggle and fold an unfolded folder tag.
// The slots arrive through context so this identity stays stable.
function IdentityCell({ row }: CellContext<AccountRead, unknown>) {
  const { renderPick, renderTags } = useContext(RowSlotsContext);
  const account = row.original;
  return (
    <div className="flex items-center gap-3">
      {renderPick?.(account)}
      <RowAvatar account={account} />
      <div>
        <div className="type-h3">{accountDisplayName(account)}</div>
        <div className="type-small">{account.username ? `@${account.username}` : '—'}</div>
        {renderTags?.(account)}
      </div>
    </div>
  );
}

const RIGHT_META: DataTableColumnMeta = { className: 'text-right', cellClassName: 'text-right' };
const LEFT_META: DataTableColumnMeta = { className: 'text-left' };

// The design's accounts table: white card, uppercase header on #FAF9F7, rows
// with a status-tinted mono avatar, status pill, proxy flag + connectivity dot,
// device, trust bar, and round actions (check / edit-profile / delete). Built on
// @tanstack/react-table via the shared DataTable so later clusters share one shell.
export function AccountsTable({
  data,
  onCheck,
  onDelete,
  onOpen,
  onProfile,
  onOpenWeb,
  onOpenMobile,
  onAddMobile,
  emulatorEnabled = false,
  openMobileBusyIds,
  busyIds,
  openWebBusyIds,
  checkResults,
  selectedIds,
  renderPick,
  renderTags,
  joined = false,
}: AccountsTableProps) {
  const { t } = useTranslation();

  // Not memoized: the page passes two of the four callbacks as inline arrows, so
  // those alone are a fresh identity on every parent render and a useMemo here
  // could never hit — it would only claim otherwise. (`busyIds` is useState, so
  // its identity IS stable between the renders that do not touch the set; the
  // inline arrows are what settles this.)
  const columns: ColumnDef<AccountRead>[] = [
    {
      id: 'phone',
      header: () => t('accounts.table.phone'),
      // Spread rather than editing LEFT_META itself — five columns share it.
      meta: { ...LEFT_META, cardSlot: 'title' } satisfies DataTableColumnMeta,
      cell: IdentityCell,
    },
    {
      id: 'status',
      header: () => t('accounts.table.status'),
      meta: LEFT_META,
      cell: ({ row }) => {
        const foreign = row.original.foreign_sessions ?? 0;
        return (
          <div className="flex flex-col items-start gap-1">
            <StatusBadge status={row.original.status} />
            {/* The last check could not reach Telegram: the key state above is unchanged. */}
            {row.original.link_status ? (
              <Badge
                tone="warning"
                size="sm"
                data-testid="account-link-status"
                data-link={row.original.link_status}
              >
                {t(`accounts.link.${row.original.link_status}`)}
              </Badge>
            ) : null}
            {/* Somebody else holds a session of this account (the last session audit). */}
            {foreign > 0 ? (
              <Badge tone="warning" size="sm">
                {t('accounts.table.foreignSessions', { count: foreign })}
              </Badge>
            ) : null}
            {/* How many protections the account has; the tooltip names the missing ones. */}
            {row.original.protection ? (
              <ProtectionBadge protection={row.original.protection} />
            ) : null}
            {/* No passkey: a dead key could then only come back with an SMS or a code. */}
            {row.original.has_passkey === false ? (
              <Badge tone="neutral" size="sm">
                {t('accounts.table.noPasskey')}
              </Badge>
            ) : null}
          </div>
        );
      },
    },
    {
      id: 'proxy',
      header: () => t('accounts.table.proxy'),
      meta: LEFT_META,
      cell: ({ row }) => {
        const account = row.original;
        return account.proxy_id ? (
          <div className="flex items-center gap-2">
            <span
              className={`size-dot shrink-0 rounded-full ${proxyDotTone(account.proxy_status)}`}
            />
            {account.proxy_country_code ? (
              <span
                className={`fi fi-${account.proxy_country_code.toLowerCase()} h-flag w-flag rounded-[2px] shadow-ring`}
              />
            ) : null}
            <span className="type-body">{proxyMeta(account)}</span>
          </div>
        ) : (
          <span className="type-body text-content-subtle">—</span>
        );
      },
    },
    {
      id: 'device',
      header: () => t('accounts.table.device'),
      meta: LEFT_META,
      cell: ({ row }) => (
        <div>
          <div className="type-body text-content-subtle">{deviceLabel(row.original)}</div>
          {/* Which sign-ins the account has: a desktop, a phone, or both. */}
          <div className="type-small">
            {(row.original.devices ?? ['desktop'])
              .map((device) => t(`accounts.devices.${device}`))
              .join(' · ')}
          </div>
        </div>
      ),
    },
    {
      id: 'trust',
      header: () => t('accounts.table.trust'),
      meta: LEFT_META,
      cell: ({ row }) => {
        const trust = row.original.trust_score;
        return trust == null ? (
          <span className="type-body text-content-subtle">—</span>
        ) : (
          <div className="flex items-center gap-2">
            {/* The header row is screen-reader only, so the cell names itself. A card
                (narrow layout, role=listitem) already labels the row, so it hides there. */}
            <span aria-hidden className="type-small in-[[role=listitem]]:hidden">
              {t('accounts.table.trust')}
            </span>
            <ProgressBar
              tone="current"
              value={trust}
              // eslint-disable-next-line design-tokens/no-raw-values -- see the note in the rule: the trust bar's own length inside one cell
              className={`w-[46px] ${trustTone(trust)}`}
            />
            <span className={`min-w-badge text-body font-medium ${trustTone(trust)}`}>{trust}</span>
          </div>
        );
      },
    },
    {
      id: 'actions',
      header: () => t('accounts.table.actions'),
      meta: { ...RIGHT_META, cardSlot: 'actions' } satisfies DataTableColumnMeta,
      cell: ({ row }) => {
        const account = row.original;
        const busy = busyIds.has(account.account_id);
        // The check button wears its own verdict (repo rule: every mutation ends in a
        // green check or a red cross), so the ✓/✗ lands where the click did. A busy row
        // drops the verdict — fill, glyph AND name: the button re-enables the moment its
        // spinner clears, so a second click inside the flash window would otherwise spin
        // on the previous verdict's fill, the old answer asserted over an unresolved
        // check. One expression, because three of them drifted apart once already.
        const verdict = busy ? undefined : checkResults[account.account_id];
        const openingWeb = openWebBusyIds?.has(account.account_id) ?? false;
        const openingMobile = openMobileBusyIds?.has(account.account_id) ?? false;
        const hasMobile = (account.devices ?? []).includes('mobile');
        // A phone that is not there yet can be added from here, but only where it could
        // then start: its pod runs through a SOCKS5 proxy and nothing else, and a
        // sign-in spent on a phone that cannot open is a sign-in for nothing.
        const canAddMobile =
          emulatorEnabled &&
          !hasMobile &&
          onAddMobile !== undefined &&
          account.proxy_type === 'socks5';
        // Why the phone action is off, if it is; the action's own name otherwise.
        const mobileReason = !emulatorEnabled
          ? t('accounts.actions.mobileDisabled')
          : hasMobile || canAddMobile
            ? undefined
            : onAddMobile
              ? t('accounts.actions.mobileNeedsProxy')
              : t('accounts.actions.mobileMissing');
        const mobileHint = canAddMobile
          ? t('accounts.actions.mobileAdd')
          : t('accounts.actions.mobile');
        const mobileReasonId = `mobile-reason-${account.account_id}`;
        return (
          <div className="flex items-center justify-end gap-2">
            {onOpenMobile ? (
              // A disabled button takes no pointer events, so the hover reason hangs on
              // this wrapper; assistive technology gets it as the button's description.
              <span title={mobileReason ?? mobileHint} className="inline-flex">
                <IconButton
                  size="touch"
                  shape="circle"
                  tone="primary"
                  aria-label={mobileHint}
                  aria-describedby={mobileReason ? mobileReasonId : undefined}
                  className="md:size-icon"
                  disabled={!emulatorEnabled || !(hasMobile || canAddMobile) || openingMobile}
                  onClick={(event) => {
                    event.stopPropagation();
                    if (hasMobile) onOpenMobile(account.account_id);
                    else onAddMobile?.(account);
                  }}
                >
                  {openingMobile ? <Spinner /> : <Icon name="smartphone" size={14} />}
                </IconButton>
                {mobileReason ? (
                  <span id={mobileReasonId} className="sr-only">
                    {mobileReason}
                  </span>
                ) : null}
              </span>
            ) : null}
            <IconButton
              size="touch"
              shape="circle"
              tone="primary"
              title={t('accounts.actions.web')}
              aria-label={t('accounts.actions.web')}
              className="md:size-icon"
              // No proxy means the backend can't reach Telegram signed-in as this
              // account, so the globe is dead until one is assigned.
              disabled={!account.proxy_id || openingWeb}
              onClick={(event) => {
                event.stopPropagation();
                onOpenWeb?.(account.account_id);
              }}
            >
              {openingWeb ? <Spinner /> : <Icon name="globe" size={14} />}
            </IconButton>
            <IconButton
              size="touch"
              shape="circle"
              tone="primary"
              title={t('accounts.actions.check')}
              // Named, not colour-only: the fill and the glyph say nothing to a screen
              // reader. The name sits on the BUTTON now: `IconButton` requires
              // `aria-label`, and that label wins over the content, so the nested
              // `role="img"` this used to carry would have stopped being announced.
              // `title` stays the constant action label — it is the tooltip.
              aria-label={
                verdict === undefined
                  ? t('accounts.actions.check')
                  : t(verdict === 'ok' ? 'accounts.edit.aliveOk' : 'accounts.edit.aliveErr')
              }
              disabled={busy}
              onClick={(event) => {
                event.stopPropagation();
                onCheck(account.account_id);
              }}
              // The fill arrives as an override, and `IconButton` MERGES it through `cn`
              // rather than appending: `bg-surface-card` and a verdict's fill are one
              // utility group at one specificity, so with both on the element the winner
              // is the order Tailwind emits, not the order written. `.bg-surface-card`
              // lands after `.bg-success-deep` alphabetically, and both verdicts used to
              // lose their fill while keeping their white glyph — a white check on a white
              // circle, for every check this table ever ran.
              className={cn(
                'duration-enter disabled:hover:border-line disabled:hover:bg-surface-card disabled:hover:text-content-subtle md:size-icon',
                verdictFill(verdict),
              )}
            >
              {busy ? (
                <Spinner />
              ) : verdict ? (
                <span className="tb-pop inline-flex">
                  <StatusIcon kind={verdict} />
                </span>
              ) : (
                <Icon name="refresh" size={14} />
              )}
            </IconButton>
            <IconButton
              size="touch"
              shape="circle"
              tone="primary"
              title={t('accounts.actions.profile')}
              aria-label={t('accounts.actions.profile')}
              className="md:size-icon"
              onClick={(event) => {
                event.stopPropagation();
                (onProfile ?? onOpen)?.(account);
              }}
            >
              <Icon name="pencil" size={14} />
            </IconButton>
            <IconButton
              size="touch"
              shape="circle"
              tone="danger"
              title={t('accounts.actions.delete')}
              aria-label={t('accounts.actions.delete')}
              className="md:size-icon"
              disabled={busy}
              onClick={(event) => {
                event.stopPropagation();
                onDelete(account.account_id);
              }}
            >
              <Icon name="trash" size={14} />
            </IconButton>
          </div>
        );
      },
    },
  ];

  return (
    <RowSlotsContext.Provider value={{ renderPick, renderTags }}>
      <Frame joined={joined}>
        <div className="tb-scroll overflow-x-auto">
          <DataTable
            data={data}
            columns={columns}
            hideHeader
            // The row IS the only way into the account-edit view (the pencil opens
            // the profile modal instead), so it has to be focusable and operable
            // from the keyboard — otherwise session, proxy, device, signals and the
            // actions card are unreachable without a mouse. Kept here rather than in
            // DataTable so the shared table stays generic; no role="button", which
            // would strip the row's table semantics.
            getRowProps={(row) => ({
              onClick: () => onOpen?.(row.original),
              onKeyDown: (event) => {
                // Only the row itself: Enter on an action button inside it must not
                // also open the row.
                if (event.target !== event.currentTarget) return;
                if (event.key !== 'Enter' && event.key !== ' ') return;
                event.preventDefault();
                onOpen?.(row.original);
              },
              tabIndex: 0,
              className: cn(
                'cursor-pointer',
                selectedIds?.has(row.original.account_id) && 'bg-info-tint',
              ),
            })}
          />
        </div>
      </Frame>
    </RowSlotsContext.Provider>
  );
}

// The table's card. Joined, it is the bottom of a panel: square on top, where the
// folder tabs sit on it, and rounded below.
function Frame({ joined, children }: { joined: boolean; children: ReactNode }) {
  return joined ? (
    <div className="overflow-hidden rounded-b-lg border border-line bg-surface-card">
      {children}
    </div>
  ) : (
    <Card className="overflow-hidden">{children}</Card>
  );
}
