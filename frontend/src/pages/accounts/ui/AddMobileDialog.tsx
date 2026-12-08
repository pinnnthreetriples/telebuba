import { useMutation } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';

import { accountDisplayName, addAccountDeviceMutation } from '@/entities/account';
import type { AccountRead } from '@/shared/api';
import { errorMessage, mutationErrorText } from '@/shared/lib';
import { Button, Modal } from '@/shared/ui';

// The server's refusal of a device the account already has.
const ALREADY_THERE = 'device_already_present';

// The question the phone button asks on an account that has no mobile device yet.
// Adding one is a new Telegram sign-in on a live account, so it never happens on a
// bare click: the operator confirms it here, watches it (it waits for the code in the
// existing session, up to a minute) and reads a refusal in place. Once the device is
// recorded the page opens the phone as for any mobile account.
export function AddMobileDialog({
  account,
  onClose,
  onSettled,
  onAdded,
}: {
  account: AccountRead;
  onClose: () => void;
  // The sign-in ended either way: the account list is read again.
  onSettled: () => void;
  onAdded: () => void;
}) {
  const { t } = useTranslation();
  const add = useMutation({ ...addAccountDeviceMutation(), meta: { inlineError: true } });
  const title = t('accounts.addMobile.title', { name: accountDisplayName(account) });

  const confirm = () => {
    void add
      .mutateAsync({ path: { account_id: account.account_id }, body: { device_type: 'mobile' } })
      .then(onAdded, (error: unknown) => {
        // The row was stale: the phone is there already (another tab added it), so
        // there is nothing to refuse — it is opened like any other.
        if (errorMessage(error) === ALREADY_THERE) onAdded();
      })
      .finally(onSettled);
  };
  // A sign-in under way is not abandoned by a stray Escape: it would end unseen.
  const close = () => {
    if (!add.isPending) onClose();
  };

  return (
    <Modal onClose={close} size="confirm" label={title}>
      <div className="p-6">
        <div className="mb-2 type-h2">{title}</div>
        <div className="mb-2 type-body text-content-muted">{t('accounts.addMobile.body')}</div>
        <div className="mb-6 type-body text-content-muted">{t('accounts.addMobile.next')}</div>
        {add.isPending ? (
          <div role="status" className="mb-4 type-small text-content-subtle">
            {t('accounts.devices.adding')}
          </div>
        ) : add.isError ? (
          <div role="alert" className="mb-4 type-small text-danger">
            {mutationErrorText(add.error)}
          </div>
        ) : null}
        <div className="flex justify-end gap-2">
          <Button onClick={close} disabled={add.isPending}>
            {t('accounts.addMobile.cancel')}
          </Button>
          <Button variant="primary" onClick={confirm} loading={add.isPending}>
            {t('accounts.addMobile.confirm')}
          </Button>
        </div>
      </div>
    </Modal>
  );
}
