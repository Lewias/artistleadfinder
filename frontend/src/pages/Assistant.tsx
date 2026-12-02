import { useEffect, useRef, useState } from 'react';
import { ChevronRight, FolderOpen, ImagePlus, MessageSquarePlus, Play, Send, Square, Wrench, X } from 'lucide-react';
import { open } from '@tauri-apps/plugin-dialog';
import { api } from '../services/api';
import { useResource } from '../hooks/useResource';
import ReactMarkdown from 'react-markdown';
import type { AssistantAction, AssistantChatSend, AssistantCommandResult, AssistantItem, AssistantSend, AssistantState } from '../services/types';
import { PageHeader } from '../components/PageHeader';
import { SEND_STATES, awaitingMessages } from '../components/assistant/macSend';
import { chatBlocks } from '../components/assistant/chat';
import { attachImages, IMAGE_ACCEPT, type ChatImage } from '../components/assistant/images';
import { Button } from '../components/ui/button';
import { ErrorToast } from '../components/Toaster';
import { errorText } from '../lib/errors';
import { toast } from '../lib/toast';

const SUGGESTIONS = [
  'Покажи новых артистов из базы',
  'Кто ждёт ответа в iMessage?',
  'Какие кампании сейчас активны?',
  'Что происходит с парсером?',
];

function folderName(path: string) {
  return path.split(/[\\/]/).filter(Boolean).at(-1) ?? path;
}

/** The answer as Markdown; links stay text (the app window must not navigate away). */
function Markdown({ text }: { text: string }) {
  return (
    <ReactMarkdown
      components={{
        a: ({ href, children }) => (
          <span className="assistant-link" title={href}>
            {children}
          </span>
        ),
      }}
    >
      {text}
    </ReactMarkdown>
  );
}

/** What the assistant did for this answer, folded into one line. */
function Steps({ steps }: { steps: AssistantItem[] }) {
  if (!steps.length) return null;
  return (
    <details className="assistant-steps">
      <summary>
        <ChevronRight size={13} className="chevron" />
        <span>Шаги · {[...new Set(steps.map(step => step.text))].join(' · ')}</span>
      </summary>
      <ul>
        {steps.map((step, index) => (
          <li key={index}>
            <Wrench size={11} /> {step.text}
          </li>
        ))}
      </ul>
    </details>
  );
}

function CommandResult({ result }: { result: AssistantCommandResult }) {
  const reason = {
    cancelled: 'Остановлена', timeout: 'Таймаут', output_limit: 'Лимит вывода',
  };
  return (
    <details className="assistant-command-result">
      <summary>
        <span>Вывод команды</span> · код {result.exit_code}
        {result.stopped && ` · ${reason[result.stopped]}`}
      </summary>
      <small title={result.directory}>{result.directory}</small>
      <pre dir="ltr">{result.command}</pre>
      <pre dir="ltr">{result.output || 'Нет вывода'}</pre>
      {result.truncated && <small>Показана последняя часть вывода.</small>}
    </details>
  );
}

function WarmupReview({ review }: { review: NonNullable<AssistantAction['warmup_review']> }) {
  return (
    <div className="assistant-thread-review">
      <small className="helper">Профиль: {review.account}</small>
      <small className="helper">
        Лимиты: сообщения — {review.messages}, лайки — {review.likes}, подписки — {review.follows}
      </small>
      <small className="helper">Поиск: {review.queries.join(', ')}</small>
      <small className="helper">Пауза: {review.delay_seconds} с</small>
      {review.messages > 0 && <p className="assistant-send-text">{review.message}</p>}
    </div>
  );
}

/** Shows an iMessage already submitted, without controls that could send it again. */
function ChatSendCard({ message, send }: { message: AssistantChatSend; send?: AssistantSend }) {
  const state = send
    ? SEND_STATES[send.state]
    : { label: message.campaign_id ? 'Передано в очередь iPhone' : 'Передано в Сообщения', tone: 'wait' };
  return (
    <article className="assistant-card">
      <header>
        <span>
          <b>{message.contact_name || message.handle}</b> <small className="helper">{message.handle}</small>
        </span>
        <span className={`send-state ${state.tone}`}>{state.label}</span>
      </header>
      <div className="assistant-send-text">{message.text}</div>
      {message.attachments?.map((name, index) => (
        <div key={index} className="helper assistant-send-text">{name}</div>
      ))}
      {send?.note && send.state !== 'sent' && send.state !== 'delivered' && (
        <small className={send.state === 'failed' ? 'board-warning' : 'helper'}>{send.note}</small>
      )}
    </article>
  );
}

/** Chat with the model and the status of its actions. */
export function Assistant({ visible }: { visible: boolean }) {
  const [poll, setPoll] = useState(10000);
  const state = useResource<AssistantState>('assistant.state', {}, poll);
  const data = state.data;
  const [question, setQuestion] = useState('');
  const [error, setError] = useState('');
  const [folderBusy, setFolderBusy] = useState(false);
  const [images, setImages] = useState<ChatImage[]>([]);
  const [pending, setPending] = useState(false);
  const [decidingAction, setDecidingAction] = useState(false);
  const imageInput = useRef<HTMLInputElement>(null);
  const composer = useRef<HTMLTextAreaElement>(null);
  const composerBusy = useRef(false);
  const actionBusy = useRef(false);
  const bottom = useRef<HTMLDivElement>(null);
  const waiting = awaitingMessages(data?.sends ?? []);
  const pendingActions = (data?.actions ?? []).filter(action => action.status === 'pending');
  const task = data?.agent?.task;
  const command = task?.command;
  const approval = task?.approval;
  const taskActive = task?.status === 'running' || task?.status === 'waiting' || task?.status === 'paused';
  const workspace = data?.agent?.workspace;

  // Often while it works or Messages is sending, rarely otherwise.
  useEffect(
    () => setPoll(data?.running ? 1500 : waiting || taskActive ? 3000 : 10000),
    [data?.running, waiting, taskActive],
  );
  // The braces matter: newer WebViews return a Promise from scrollIntoView, and React
  // would call a returned value as the effect's cleanup, which blanks the whole window.
  useEffect(() => {
    if (visible) bottom.current?.scrollIntoView({ block: 'end' });
  }, [visible, data?.items.length, data?.running, pendingActions.length, approval?.id]);
  const call = async (method: string, params: object = {}) => {
    setError('');
    try {
      const result = await api.request<AssistantState>(method, params);
      state.refresh();
      return result;
    } catch (err) {
      setError(errorText(err));
      return undefined;
    }
  };
  const ask = async (text: string) => {
    if ((!text.trim() && !images.length) || taskActive || data?.running || folderBusy || composerBusy.current) return;
    composerBusy.current = true;
    setPending(true);
    try {
      const result = await call('assistant.ask', {
        text,
        ...(data?.agent ? { workspace: data.agent.workspace } : {}),
        ...(images.length ? { images: images.map(image => ({ name: image.name, data: image.url.split(',', 2)[1] })) } : {}),
      });
      if (result) {
        state.setData(result);
        setQuestion('');
        setImages([]);
        setPoll(1500);
      }
    } finally {
      composerBusy.current = false;
      setPending(false);
    }
  };
  const addImages = async (files: File[]) => {
    if (!files.length || taskActive || data?.running || composerBusy.current) return;
    composerBusy.current = true;
    setPending(true);
    setError('');
    try {
      setImages(await attachImages(images, files));
    } catch (err) {
      setError(errorText(err));
    } finally {
      composerBusy.current = false;
      setPending(false);
    }
  };
  const chooseFolder = async (clear = false) => {
    setFolderBusy(true);
    try {
      const path = clear
        ? null
        : await open({ directory: true, multiple: false, title: 'Рабочая папка ассистента' });
      if (clear || typeof path === 'string') {
        const result = await call('assistant.task_workspace', { path });
        if (result) state.setData(result);
      }
    } catch (err) {
      setError(errorText(err));
    } finally {
      setFolderBusy(false);
    }
  };
  const decideTask = async (approved: boolean) => {
    if (!task || (!command && !approval) || composerBusy.current || data?.running) return;
    composerBusy.current = true;
    setPending(true);
    try {
      const result = await call(approval ? 'assistant.task_approval' : 'assistant.task_command', {
        id: task.id, ...(approval ? { approval_id: approval.id } : { command_id: command?.id }), approved,
      });
      if (result) state.setData(result);
    } finally {
      composerBusy.current = false;
      setPending(false);
    }
  };
  const decideAction = async (id: number, approved: boolean) => {
    if (actionBusy.current) return;
    actionBusy.current = true;
    setDecidingAction(true);
    try {
      const stateAfter = await call(approved ? 'assistant.action_run' : 'assistant.action_reject', { id });
      if (!stateAfter) return;
      state.setData(stateAfter);
      const result = stateAfter.actions.find(action => action.id === id);
      if (!approved) toast.info('Запрос отклонён');
      else if (result?.status === 'failed') toast.error(result.result || 'Запрос не выполнен');
      else if (result?.status === 'done') toast.success(result.result || 'Запрос выполнен');
      else toast.info('Статус выполнения не подтверждён');
    } finally {
      actionBusy.current = false;
      setDecidingAction(false);
    }
  };
  if (!data) return <div className="screen">{state.error || 'Загрузка…'}</div>;
  const blocks = chatBlocks(data.items);
  const live = data.running;
  const linkedSendIds = new Set(data.items.flatMap(item => item.kind === 'send' && item.message_id ? [item.message_id] : []));
  const otherMacSends = data.sends.filter(send => !linkedSendIds.has(send.draft_id));
  if (!data.configured)
    return (
      <div className="screen work-flow">
        <PageHeader page="assistant" />
        <section className="panel board">
          <div className="board-heading">
            <h2>Ассистент временно недоступен</h2>
          </div>
          <p className="helper">Перезапустите приложение или обновите его до последней версии.</p>
          <Button variant="outline" onClick={state.refresh}>
            Повторить
          </Button>
        </section>
      </div>
    );

  return (
    <div className="screen work-flow assistant-screen">
      <PageHeader
        page="assistant"
        actions={
          <Button variant="outline" disabled={data.running || taskActive} onClick={() => void call('assistant.new_chat')}>
            <MessageSquarePlus size={14} /> Новый чат
          </Button>
        }
      />
      <div className="assistant-layout">
        <section className="assistant-chat">
          <div className="assistant-feed">
            {!data.items.length && !data.running && !pendingActions.length && (
              <div className="assistant-empty">
                <h2 className="assistant-empty-title">Что делаем сегодня?</h2>
                <p>Спросите про артистов, переписки или состояние кампаний.</p>
                <div className="assistant-suggestions">
                  {SUGGESTIONS.map(item => (
                    <button key={item} type="button" onClick={() => {
                      setQuestion(item);
                      composer.current?.focus();
                    }}>
                      {item}
                    </button>
                  ))}
                </div>
              </div>
            )}
            {blocks.map((block, index) =>
              block.kind === 'user' ? (
                <div key={index} className="assistant-msg user">
                  <div className="assistant-msg-bubble">
                    {block.text}
                    {block.images?.map((name, imageIndex) => (
                      <span key={imageIndex} className="assistant-message-folder helper">
                        <ImagePlus size={13} aria-hidden="true" /> {name}
                      </span>
                    ))}
                    {block.workspace && (
                      <span className="assistant-message-folder helper" title={block.workspace}>
                        <FolderOpen size={13} aria-hidden="true" /> Папка {folderName(block.workspace)}
                      </span>
                    )}
                  </div>
                </div>
              ) : (
                <div key={index} className="assistant-msg">
                  {block.texts.map((value, line) => (
                    <div key={line} className="assistant-md">
                      <Markdown text={value} />
                    </div>
                  ))}
                  {block.sends.map(id => {
                    const message = data.chat_sends.find(item => item.id === id);
                    return (
                      message && (
                        <ChatSendCard
                          key={id}
                          message={message}
                          send={data.sends.find(item => item.draft_id === id)}
                        />
                      )
                    );
                  })}
                  {block.steps.map((step, stepIndex) => step.command_result && (
                    <CommandResult key={stepIndex} result={step.command_result} />
                  ))}
                  {!(live && index === blocks.length - 1) && <Steps steps={block.steps} />}
                  {live && index === blocks.length - 1 && (
                    <div className="assistant-working">
                      <span className="assistant-dot" /> {data.step || 'Думаю'}…
                    </div>
                  )}
                </div>
              ),
            )}
            {data.running && data.items[data.items.length - 1]?.kind === 'user' && (
              <div className="assistant-msg">
                <div className="assistant-working">
                  <span className="assistant-dot" /> {data.step || 'Думаю'}…
                </div>
              </div>
            )}
            {data.error && <p className="board-warning">{data.error}</p>}
            {otherMacSends.length > 0 && (
              <details className="assistant-steps assistant-mac-history">
                <summary>
                  <ChevronRight size={13} className="chevron" aria-hidden="true" />
                  <span>Статусы других сообщений с Mac</span>
                </summary>
                <div className="assistant-mac-history-list">
                  {otherMacSends.map(send => (
                    <article key={send.id} className="assistant-send">
                      <header>
                        <b>{send.contact_name || send.handle}</b>
                        <span className={`send-state ${SEND_STATES[send.state].tone}`}>
                          {SEND_STATES[send.state].label}
                        </span>
                      </header>
                      <small className="helper">{send.text}</small>
                      {send.note && (
                        <small className={send.state === 'failed' ? 'board-warning' : 'helper'}>{send.note}</small>
                      )}
                    </article>
                  ))}
                </div>
              </details>
            )}
            {pendingActions.map(action => (
              <article key={action.id} className="assistant-action">
                <small className="helper">Нужно подтверждение</small>
                <b>{action.summary}</b>
                {action.threads_review && (
                  <div className="assistant-thread-review">
                    <small className="helper">Аккаунт: {action.threads_review.account}</small>
                    {action.threads_review.when && <small className="helper">Когда: {action.threads_review.when}</small>}
                    <p className="assistant-send-text">{action.threads_review.text}</p>
                  </div>
                )}
                {action.warmup_review && <WarmupReview review={action.warmup_review} />}
                <div className="assistant-draft-actions">
                  <Button type="button" variant="outline" disabled={decidingAction}
                    onClick={() => void decideAction(action.id, false)}>
                    Отклонить
                  </Button>
                  <Button type="button" disabled={decidingAction} onClick={() => void decideAction(action.id, true)}>
                    <Play size={14} /> {action.warmup_review ? 'Запустить прогрев' : 'Выполнить'}
                  </Button>
                </div>
              </article>
            ))}
            {approval && (
              <section className="assistant-action assistant-approval" aria-label="Подтверждение действия">
                <small className="helper">Нужно подтверждение</small>
                <b>{approval.title}</b>
                <pre>{JSON.stringify(approval.params, null, 2)}</pre>
                <div className="assistant-draft-actions">
                  <Button type="button" variant="outline" disabled={pending || data.running}
                    onClick={() => void decideTask(false)}>
                    Отклонить
                  </Button>
                  <Button type="button" disabled={pending || data.running} onClick={() => void decideTask(true)}>
                    Подтвердить
                  </Button>
                </div>
              </section>
            )}
            <div ref={bottom} />
          </div>
          {(workspace || task?.status === 'paused' || task?.status === 'waiting') && (
            <div className="assistant-composer-info">
              {workspace && (
                <span className="helper" title={workspace}>
                  Папка {folderName(workspace)}
                </span>
              )}
              {workspace && !taskActive && (
                <Button
                  icon type="button" variant="outline" aria-label="Убрать доступ к папке"
                  disabled={data.running || folderBusy} onClick={() => void chooseFolder(true)}
                >
                  <X size={14} />
                </Button>
              )}
              {task?.status === 'waiting' && task.waiting_kind && (
                <span className="helper" role="status">
                  Жду завершения {task.waiting_kind === 'outreach' ? 'рассылки' : 'поиска'} №{task.waiting_for}
                </span>
              )}
              {task?.status === 'paused' && !command && !approval && (
                <Button type="button" variant="outline" onClick={() => void call('assistant.task_resume', { id: task.id })}>
                  <Play size={14} /> Продолжить
                </Button>
              )}
              {!data.running && (task?.status === 'paused' || task?.status === 'waiting') && (
                <Button type="button" variant="outline" onClick={() => void call('assistant.task_cancel', { id: task.id })}>
                  Отменить
                </Button>
              )}
            </div>
          )}
          {task?.error && <p className="board-warning assistant-composer-error" role="status">{task.error}</p>}
          {command && (
            <section className="assistant-composer-info assistant-command" aria-label="Подтверждение команды">
              <b>Команда в рабочей папке</b>
              <small className="helper">{command.cwd}</small>
              <pre dir="ltr">{command.command}</pre>
              <div className="assistant-draft-actions">
                <Button type="button" variant="outline" disabled={pending} onClick={() => void decideTask(false)}>
                  Отклонить
                </Button>
                <Button type="button" disabled={pending} onClick={() => void decideTask(true)}>
                  <Play size={14} /> Выполнить
                </Button>
              </div>
            </section>
          )}
          {images.length > 0 && (
            <div className="assistant-composer-info">
              {images.map((image, index) => (
                <div key={index} className="assistant-attachment">
                  <img src={image.url} alt="" />
                  <span title={image.name}>{image.name}</span>
                  <Button
                    icon type="button" variant="outline" disabled={pending}
                    aria-label={`Убрать ${image.name}`}
                    onClick={() => setImages(current => current.filter((_, i) => i !== index))}
                  ><X size={14} /></Button>
                </div>
              ))}
            </div>
          )}
          <form
            className="assistant-ask"
            onSubmit={event => {
              event.preventDefault();
              void ask(question);
            }}
          >
            <Button
              icon type="button" variant="outline" aria-label="Выбрать папку" title="Выбрать папку"
              disabled={data.running || taskActive || folderBusy || pending} onClick={() => void chooseFolder()}
            >
              <FolderOpen size={14} />
            </Button>
            <input
              type="file" ref={imageInput} accept={IMAGE_ACCEPT} multiple hidden
              onChange={event => {
                void addImages(Array.from(event.target.files ?? []));
                event.target.value = '';
              }}
            />
            <Button
              icon type="button" variant="outline" aria-label="Прикрепить изображение" title="Прикрепить изображение"
              disabled={data.running || taskActive || pending}
              onClick={() => imageInput.current?.click()}
            >
              <ImagePlus size={14} />
            </Button>
            <textarea
              ref={composer}
              rows={1}
              aria-label="Сообщение для ассистента"
              placeholder="Напишите, что нужно сделать…"
              value={question}
              disabled={taskActive && !data.running}
              onChange={event => setQuestion(event.target.value)}
              onPaste={event => {
                const files = Array.from(event.clipboardData.files).filter(file => file.type.startsWith('image/'));
                if (files.length) {
                  if (!event.clipboardData.getData('text/plain')) event.preventDefault();
                  void addImages(files);
                }
              }}
              onKeyDown={event => {
                if (event.key === 'Enter' && !event.shiftKey) {
                  event.preventDefault();
                  void ask(question);
                }
              }}
            />
            {data.running || (task?.status === 'waiting' && !command && !approval) ? (
              <Button type="button" variant="outline" onClick={() => void call('assistant.stop')}>
                <Square size={14} /> {taskActive ? 'Пауза' : 'Остановить'}
              </Button>
            ) : (
              <Button type="submit" disabled={(!question.trim() && !images.length) || taskActive || folderBusy || pending}>
                <Send size={14} /> Отправить
              </Button>
            )}
          </form>
          <ErrorToast message={error || state.error} />
        </section>
      </div>
    </div>
  );
}
