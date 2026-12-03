import { useState } from 'react';
import { PageHeader } from '../components/PageHeader';
import { DataState } from '../components/DataState';
import { Button } from '../components/ui/button';
import { useResource } from '../hooks/useResource';
import { errorText } from '../lib/errors';
import { api } from '../services/api';

type ScheduledTask = { id: string; instruction: string; starts_at: string };

export function ScheduledTasks() {
  const resource = useResource<{ tasks: ScheduledTask[] }>('assistant.scheduled_tasks', {}, 3000);
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');

  async function cancel(id: string) {
    setBusy(id);
    setError('');
    try {
      await api.request('assistant.cancel_scheduled_task', { id });
      resource.setData(current => current && { tasks: current.tasks.filter(task => task.id !== id) });
    } catch (err) {
      setError(errorText(err));
    } finally {
      resource.refresh();
      setBusy('');
    }
  }

  return (
    <div>
      <PageHeader page="scheduled" />
      {error && <p role="alert" className="error-banner">{error}</p>}
      <DataState loading={!resource.data && resource.loading} error={resource.error} retry={resource.refresh} />
      {resource.data?.tasks.length === 0 && <p className="panel">Запланированных задач пока нет.</p>}
      {resource.data?.tasks.map(task => (
        <article className="panel" key={task.id}>
          <time dateTime={task.starts_at}>{new Date(task.starts_at).toLocaleString('ru-RU')}</time>
          <p style={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}>{task.instruction}</p>
          <Button variant="outline" disabled={Boolean(busy)} onClick={() => void cancel(task.id)}>
            {busy === task.id ? 'Отменяем…' : 'Отменить'}
          </Button>
        </article>
      ))}
    </div>
  );
}
