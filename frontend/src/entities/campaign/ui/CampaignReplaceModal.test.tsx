import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { expect, test, vi } from 'vitest';

import '@/shared/i18n';

import type { CampaignReplaceRule } from '@/shared/api';

import { CampaignReplaceModal } from './CampaignReplaceModal';

const OFF: CampaignReplaceRule = {
  enabled: false,
  delay_min_minutes: 5,
  delay_max_minutes: 15,
  mode: 'template',
  text: '',
};

function open(rule: CampaignReplaceRule = OFF) {
  const onSave = vi.fn(() => Promise.resolve());
  const onClose = vi.fn();
  render(
    <CampaignReplaceModal
      campaignName="Крипто"
      initialRule={rule}
      onClose={onClose}
      onSave={onSave}
    />,
  );
  return { onSave, onClose };
}

const textField = () => screen.getByRole('textbox', { name: 'Текст замены' });

test('saves the whole rule in one call, then closes', async () => {
  const { onSave, onClose } = open();
  expect(screen.getByRole('dialog', { name: 'Автозамена комментария' })).toBeInTheDocument();

  await userEvent.click(screen.getByRole('switch', { name: 'Заменять комментарии' }));
  fireEvent.change(screen.getByLabelText('Задержка от, минут'), { target: { value: '7' } });
  fireEvent.change(screen.getByLabelText('Задержка до, минут'), { target: { value: '9' } });
  await userEvent.click(screen.getByRole('radio', { name: 'Готовые варианты' }));
  fireEvent.change(textField(), { target: { value: 'первый\nвторой' } });
  expect(screen.getByText(/Вариантов: 2/)).toBeInTheDocument();

  await userEvent.click(screen.getByText('Сохранить'));

  expect(onSave).toHaveBeenCalledWith({
    enabled: true,
    delay_min_minutes: 7,
    delay_max_minutes: 9,
    mode: 'variants',
    text: 'первый\nвторой',
  });
  expect(await screen.findByText('Сохранено')).toBeInTheDocument();
  await waitFor(() => {
    expect(onClose).toHaveBeenCalledTimes(1);
  });
});

test('the preview shows a text the rule could send', () => {
  open();
  expect(screen.getByTestId('replace-preview')).toHaveTextContent(
    'Введите текст, чтобы увидеть пример',
  );

  fireEvent.change(textField(), { target: { value: '{Привет|Здравствуйте}, мир' } });

  expect(screen.getByTestId('replace-preview').textContent).toMatch(/^(Привет|Здравствуйте), мир$/);
});

test('an enabled rule without a text cannot be saved', async () => {
  const { onSave } = open({ ...OFF, enabled: true, text: 'hi' });
  fireEvent.change(textField(), { target: { value: '   ' } });

  expect(screen.getByRole('alert')).toHaveTextContent('Введите текст замены');
  expect(screen.getByText('Сохранить').closest('button')).toBeDisabled();
  await userEvent.click(screen.getByText('Сохранить'));
  expect(onSave).not.toHaveBeenCalled();
});

test('a delay the server would refuse is named before the save', () => {
  open({ ...OFF, enabled: true, text: 'hi' });

  fireEvent.change(screen.getByLabelText('Задержка от, минут'), { target: { value: '20' } });
  expect(screen.getByRole('alert')).toHaveTextContent('«От» не может быть больше «до»');

  fireEvent.change(screen.getByLabelText('Задержка от, минут'), { target: { value: '' } });
  expect(screen.getByRole('alert')).toHaveTextContent('целое число от 1 до 2820');
});

test('a refused save keeps the form up and says so', async () => {
  const { onSave, onClose } = open({ ...OFF, enabled: true, text: 'hi' });
  onSave.mockRejectedValueOnce(new Error('422'));

  await userEvent.click(screen.getByText('Сохранить'));

  expect(await screen.findByRole('alert')).toHaveTextContent('Не удалось сохранить');
  expect(screen.queryByText('Сохранено')).not.toBeInTheDocument();
  expect(onClose).not.toHaveBeenCalled();
  expect(screen.getByText('Сохранить').closest('button')).toBeEnabled();
});
