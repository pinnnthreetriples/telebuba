import { useState } from 'react';
import { useTranslation } from 'react-i18next';

import type { CampaignReplaceRule } from '@/shared/api';
import { Button, CloseButton, Icon, Modal, SegmentedControl, Switch, Textarea } from '@/shared/ui';

import {
  REPLACE_DELAY_MAX,
  REPLACE_DELAY_MIN,
  renderReplaceText,
  replaceOptions,
  replaceRuleProblem,
  type ReplaceMode,
} from '../lib/replaceText';

const MODES = ['template', 'variants'] as const satisfies readonly ReplaceMode[];

const NUMBER_FIELD =
  'tb-time w-number rounded-sm border border-line bg-surface-card px-3 py-1 text-body font-medium text-content-primary';

// Per-campaign comment auto-replace: some minutes after a comment lands, the same
// account edits it into the operator's own text. Controlled draft, one PUT on save —
// "Отмена" has to be able to throw the whole rule away.
export function CampaignReplaceModal({
  campaignName,
  initialRule,
  onClose,
  onSave,
}: {
  campaignName: string;
  initialRule: CampaignReplaceRule;
  onClose: () => void;
  // Resolves once the server has the rule; a rejection keeps the form up with its alert.
  onSave: (rule: CampaignReplaceRule) => Promise<unknown>;
}) {
  const { t } = useTranslation();
  const [enabled, setEnabled] = useState(initialRule.enabled);
  // Strings while typed: a field driven off a number would fight "1" back before "15".
  const [delayMin, setDelayMin] = useState(String(initialRule.delay_min_minutes));
  const [delayMax, setDelayMax] = useState(String(initialRule.delay_max_minutes));
  const [mode, setMode] = useState<ReplaceMode>(initialRule.mode);
  const [text, setText] = useState(initialRule.text);
  const [sample, setSample] = useState(() => renderReplaceText(initialRule.mode, initialRule.text));
  const [saved, setSaved] = useState(false);
  const [saving, setSaving] = useState(false);
  const [failed, setFailed] = useState(false);

  const rule: CampaignReplaceRule = {
    enabled,
    delay_min_minutes: Number(delayMin),
    delay_max_minutes: Number(delayMax),
    mode,
    text,
  };
  const problem = replaceRuleProblem({
    enabled,
    delayMin: delayMin.trim() === '' ? Number.NaN : rule.delay_min_minutes,
    delayMax: delayMax.trim() === '' ? Number.NaN : rule.delay_max_minutes,
    mode,
    text,
  });
  const dirty =
    !saved &&
    (enabled !== initialRule.enabled ||
      rule.delay_min_minutes !== initialRule.delay_min_minutes ||
      rule.delay_max_minutes !== initialRule.delay_max_minutes ||
      mode !== initialRule.mode ||
      text !== initialRule.text);
  const title = t('neurocomment.modal.campaignReplace.title');
  const variantCount = replaceOptions('variants', text).length;

  const save = () => {
    setSaving(true);
    setFailed(false);
    onSave(rule).then(
      () => {
        setSaved(true);
        setTimeout(onClose, 650);
      },
      () => {
        setSaving(false);
        setFailed(true);
      },
    );
  };

  return (
    <Modal onClose={onClose} dirty={dirty} size="form" label={title}>
      {(close) => (
        <div className="p-6">
          <div className="mb-2 flex items-center justify-between">
            <span className="type-h2">{title}</span>
            <CloseButton aria-label={t('neurocomment.modal.close')} onClick={close} />
          </div>
          <div className="mb-4 type-body text-content-subtle">
            {t('neurocomment.modal.campaignReplace.sub', { name: campaignName })}
          </div>

          <div className="flex items-center justify-between gap-3">
            <span className="type-body-medium text-content-secondary">
              {t('neurocomment.modal.campaignReplace.enable')}
            </span>
            <Switch
              checked={enabled}
              onChange={setEnabled}
              label={t('neurocomment.modal.campaignReplace.enable')}
            />
          </div>

          <div className="mt-6 mb-2 type-body-medium text-content-secondary">
            {t('neurocomment.modal.campaignReplace.delay')}
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <span className="type-small">{t('neurocomment.modal.campaignReplace.from')}</span>
            <input
              type="number"
              min={REPLACE_DELAY_MIN}
              max={REPLACE_DELAY_MAX}
              step={1}
              inputMode="numeric"
              value={delayMin}
              onChange={(event) => {
                setDelayMin(event.target.value);
              }}
              aria-label={t('neurocomment.modal.campaignReplace.delayMin')}
              className={NUMBER_FIELD}
            />
            <span className="type-small">{t('neurocomment.modal.campaignReplace.to')}</span>
            <input
              type="number"
              min={REPLACE_DELAY_MIN}
              max={REPLACE_DELAY_MAX}
              step={1}
              inputMode="numeric"
              value={delayMax}
              onChange={(event) => {
                setDelayMax(event.target.value);
              }}
              aria-label={t('neurocomment.modal.campaignReplace.delayMax')}
              className={NUMBER_FIELD}
            />
            <span className="type-small">{t('neurocomment.modal.campaignReplace.minutes')}</span>
          </div>
          <div className="mt-2 type-small text-content-subtle">
            {t('neurocomment.modal.campaignReplace.delayHint')}
          </div>

          <div className="mt-6 mb-2 type-body-medium text-content-secondary">
            {t('neurocomment.modal.campaignReplace.mode')}
          </div>
          <SegmentedControl
            variant="outline"
            value={mode}
            ariaLabel={t('neurocomment.modal.campaignReplace.mode')}
            options={MODES.map((option) => ({
              value: option,
              label: t(`neurocomment.modal.campaignReplace.modes.${option}`),
            }))}
            onChange={(option) => {
              setMode(option);
              setSample(renderReplaceText(option, text));
            }}
          />
          <div className="mt-2 mb-3 type-small text-content-subtle">
            {mode === 'template'
              ? t('neurocomment.modal.campaignReplace.templateHint')
              : t('neurocomment.modal.campaignReplace.variantsHint', { count: variantCount })}
          </div>
          <Textarea
            value={text}
            onChange={(event) => {
              setText(event.target.value);
              setSample(renderReplaceText(mode, event.target.value));
            }}
            placeholder={t(`neurocomment.modal.campaignReplace.placeholder.${mode}`)}
            aria-label={t('neurocomment.modal.campaignReplace.textLabel')}
            className="px-4 py-3 font-[inherit]"
          />

          <div className="mt-4 rounded-md border border-canvas bg-surface p-3">
            <div className="mb-1 flex items-center justify-between gap-2">
              <span className="type-small-medium text-content-secondary">
                {t('neurocomment.modal.campaignReplace.preview')}
              </span>
              <Button
                size="sm"
                disabled={sample === null}
                onClick={() => {
                  setSample(renderReplaceText(mode, text));
                }}
              >
                {t('neurocomment.modal.campaignReplace.another')}
              </Button>
            </div>
            <p
              data-testid="replace-preview"
              className={`break-words type-body ${sample === null ? 'text-content-subtle' : 'text-content-primary'}`}
            >
              {sample ?? t('neurocomment.modal.campaignReplace.previewEmpty')}
            </p>
          </div>

          {failed ? (
            <p role="alert" className="mt-3 type-small text-danger-deep">
              {t('neurocomment.modal.campaignReplace.saveFailed')}
            </p>
          ) : null}
          {problem ? (
            <p role="alert" className="mt-3 type-small text-danger-deep">
              {t(`neurocomment.modal.campaignReplace.problem.${problem}`, {
                min: REPLACE_DELAY_MIN,
                max: REPLACE_DELAY_MAX,
              })}
            </p>
          ) : null}

          <div className="mt-6 flex justify-end gap-2">
            <Button
              variant="primary"
              disabled={problem !== null || (saving && !saved)}
              onClick={save}
              className={saved ? 'border-success-deep bg-success-deep hover:bg-success-deep' : ''}
            >
              {saved ? (
                <span className="inline-flex items-center gap-2">
                  <span className="inline-flex tb-swapin">
                    <Icon name="check" size={16} />
                  </span>
                  <span className="inline-block tb-swapin-late">
                    {t('neurocomment.modal.saved')}
                  </span>
                </span>
              ) : (
                t('neurocomment.modal.save')
              )}
            </Button>
            <Button onClick={close}>{t('neurocomment.modal.cancel')}</Button>
          </div>
        </div>
      )}
    </Modal>
  );
}
