import { ErrorToast } from '../components/Toaster';
import { errorText } from '../lib/errors';
import { useState, type FormEvent } from 'react';
import { api } from '../services/api';
import { useResource } from '../hooks/useResource';
import type { SettingsData } from '../services/types';
import { DataState } from '../components/DataState';
import { Button } from '../components/ui/button';
import { PageHeader } from '../components/PageHeader';
import { UpdatesPanel } from '../components/UpdateNotice';
import { MemoryReset } from '../components/MemoryReset';
import { AssistantSettings } from '../components/assistant/AssistantSettings';
import { BackgroundSettings } from '../components/BackgroundSettings';
import type { useUpdater } from '../hooks/useUpdater';

type Updater = ReturnType<typeof useUpdater> & { version?: string };

const showSearchAndOutreachSettings = false;

const weightNames: Record<string, string> = {
  artist: 'Вероятный артист',
  music_bio: 'Музыкальная биография',
  music_link: 'Музыкальная ссылка',
  recent_activity: 'Недавняя музыка',
  followers: 'Диапазон аудитории',
  genre: 'Целевой жанр',
  strong_activity: 'Высокая активность',
};
export function Settings({ updater }: { updater: Updater }) {
  const resource = useResource<SettingsData>('settings.get');
  if (!resource.data)
    return (
      <>
        <PageHeader page="settings" />
        <UpdatesPanel {...updater} />
        <BackgroundSettings />
        <DataState {...resource} retry={resource.refresh} />
      </>
    );
  return <SettingsForm updater={updater} initial={resource.data} refresh={resource.refresh} />;
}
function SettingsForm({
  updater,
  initial,
  refresh,
}: {
  updater: Updater;
  initial: SettingsData;
  refresh: () => void;
}) {
  const [settings, setSettings] = useState(initial);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');
  const total = Object.values(settings.weights).reduce((sum, weight) => sum + weight, 0);
  const update = <K extends keyof SettingsData>(key: K, value: SettingsData[K]) =>
    setSettings(current => ({ ...current, [key]: value }));
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setMessage('');
    setError('');
    try {
      await api.request('settings.save', settings);
      setMessage('Настройки сохранены. Применяются к новым поискам.');
      refresh();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="settings-page">
      <PageHeader page="settings" />
      <UpdatesPanel {...updater} />
      <BackgroundSettings />
      <AssistantSettings />
      <form onSubmit={event => void submit(event)} className="settings-layout">
        {showSearchAndOutreachSettings && (
          <>
            <section className="panel">
              <h2>Поиск по умолчанию</h2>
              <fieldset disabled={busy}>
                <label>
                  Подписчики от
                  <input
                    required
                    type="number"
                    min={0}
                    value={settings.min_followers}
                    onChange={event => update('min_followers', Number(event.target.value))}
                  />
                </label>
                <label>
                  Подписчики до
                  <input
                    required
                    type="number"
                    min={settings.min_followers}
                    value={settings.max_followers}
                    onChange={event => update('max_followers', Number(event.target.value))}
                  />
                </label>
                <label>
                  Активность за
                  <select
                    value={settings.activity_days}
                    onChange={event => update('activity_days', Number(event.target.value))}
                  >
                    {[7, 14, 30, 60, 90].map(days => (
                      <option value={days} key={days}>
                        {days} дней
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  Оценка от
                  <input
                    required
                    type="number"
                    min={0}
                    max={100}
                    value={settings.minimum_score}
                    onChange={event => update('minimum_score', Number(event.target.value))}
                  />
                </label>
                <label>
                  Цель поиска
                  <input
                    required
                    type="number"
                    min={1}
                    max={100000}
                    value={settings.target_leads}
                    onChange={event => update('target_leads', Number(event.target.value))}
                  />
                </label>
              </fieldset>
            </section>
            <section className="panel">
              <h2>Веса оценки</h2>
              <fieldset disabled={busy}>
                {Object.entries(weightNames).map(([key, label]) => (
                  <label key={key}>
                    {label}
                    <input
                      type="number"
                      required
                      min={0}
                      max={100}
                      value={settings.weights[key]}
                      onChange={event =>
                        update('weights', { ...settings.weights, [key]: Number(event.target.value) })
                      }
                    />
                  </label>
                ))}
              </fieldset>
              <p className={total === 100 ? 'helper' : 'error-text'}>Сумма весов: {total} / 100</p>
            </section>
            <section className="panel">
              <h2>Темп сбора Instagram</h2>
              <fieldset disabled={busy}>
                {(
                  [
                    ['page_delay_min', 'Пауза между страницами от, с', 3, 300],
                    ['page_delay_max', 'Пауза между страницами до, с', settings.page_delay_min, 600],
                    ['profiles_per_hour', 'Профилей в час (0 — без лимита)', 0, 1000],
                    ['profiles_per_run', 'Профилей за запуск (0 — без лимита)', 0, 100000],
                    ['rate_limit_pause_minutes', 'Перерыв после ограничения, мин', 5, 1440],
                  ] as const
                ).map(([key, label, min, max]) => (
                  <label key={key}>
                    {label}
                    <input
                      required
                      type="number"
                      min={min}
                      max={max}
                      value={settings[key]}
                      onChange={event => update(key, Number(event.target.value))}
                    />
                  </label>
                ))}
              </fieldset>
              <p className="helper">
                Пауза выбирается случайно в заданном диапазоне. При лимите в час очередь ждёт и продолжает
                сама. Если Instagram ограничил запросы, очередь встаёт на паузу и после продолжения
                выдерживает перерыв. Счётчики сбрасываются при перезапуске приложения.
              </p>
            </section>
            <section className="panel">
              <h2>Первичная рассылка</h2>
              <fieldset disabled={busy}>
                {(
                  [
                    [
                      'outreach_send_interval_seconds',
                      'Пауза между сообщениями одного аккаунта, с',
                      30,
                      3600,
                    ],
                    ['outreach_daily_limit_per_sender', 'Сообщений с аккаунта за 24 часа', 1, 200],
                    ['outreach_max_attempts', 'Попыток при сетевой ошибке', 1, 5],
                    [
                      'outreach_rate_limit_pause_minutes',
                      'Перерыв после ограничения Instagram, мин',
                      60,
                      10080,
                    ],
                  ] as const
                ).map(([key, label, min, max]) => (
                  <label key={key}>
                    {label}
                    <input
                      required
                      type="number"
                      min={min}
                      max={max}
                      value={settings[key]}
                      onChange={event => update(key, Number(event.target.value))}
                    />
                  </label>
                ))}
                <label className="inline-check">
                  <input
                    type="checkbox"
                    checked={settings.outreach_skip_previously_contacted}
                    onChange={event => update('outreach_skip_previously_contacted', event.target.checked)}
                  />
                  Пропускать лидов, которым уже писали
                </label>
              </fieldset>
              <p className="helper">
                Очередь отправляет по одному сообщению и соблюдает эти лимиты. Повторяются только сетевые
                ошибки до отправки. Вход, checkpoint и ограничения Instagram останавливают аккаунт — они не
                обходятся и не переносятся на другие аккаунты.
              </p>
            </section>
            <section className="panel">
              <h2>AI-классификация</h2>
              <p className="helper">
                Используются объяснимые правила. Приложение работает без API-ключа. Облачные и локальные
                AI-адаптеры пока не подключены.
              </p>
              <label className="inline-check">
                <input type="checkbox" disabled />
                Включить AI <span className="helper">Планируется</span>
              </label>
              <p className="helper">
                При добавлении интеграции секреты будут храниться в Windows Credential Manager.
              </p>
            </section>
          </>
        )}
        <div className="full actions">
          {showSearchAndOutreachSettings && (
            <Button type="submit" disabled={busy || total !== 100}>
              Сохранить настройки
            </Button>
          )}
          <Button
            type="button"
            variant="outline"
            onClick={() => void api.openLogs().catch(err => setError(errorText(err)))}
          >
            Открыть папку журналов
          </Button>
        </div>
      </form>
      {message && (
        <p role="status" className="notice">
          {message}
        </p>
      )}
      <ErrorToast message={error} />
      <MemoryReset />
    </div>
  );
}
