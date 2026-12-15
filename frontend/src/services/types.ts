export interface LeadSource {
  id: number;
  source_provider: string;
  source_type: string;
  source_value: string;
  search_job_id: number;
}
export interface Lead {
  unknown_fields?: string[];
  id: number;
  do_not_contact?: boolean;
  last_contacted_at?: string | null;
  username: string;
  platform: string;
  display_name: string;
  bio: string;
  profile_url: string;
  avatar_url: string;
  external_url: string;
  followers: number;
  following: number;
  is_private: boolean;
  is_verified: boolean;
  artist_probability: number;
  primary_genre: string | null;
  genres: string[];
  lead_score: number;
  status: string;
  last_activity_at: string | null;
  created_at: string;
  sources: LeadSource[];
  /** Lead Scout columns; null for leads from other sources. */
  scout_profile?: LeadScoutSummary | null;
}
export type ProfileCategory = 'artist' | 'producer' | 'media' | 'other';
export interface LeadScoutSummary {
  profile_type: ProfileCategory;
  confidence: number;
  emails: string[];
  phones: string[];
  source_username: string;
  discovery_method: string;
  last_seen_at: string | null;
}
export interface LeadFoundVia {
  source_username: string;
  discovery_method: string;
  origin_url: string | null;
  first_seen_at: string;
  last_seen_at: string;
  times_seen: number;
}
export interface LeadDetail extends Lead {
  outreach?: LeadOutreach;
  scout?: {
    explanation: string;
    services: Record<string, { score: number; reasons: { text: string }[] }>;
  } | null;
  classification?: {
    category: ProfileCategory;
    confidence: number;
    decided_by: 'local' | 'ai' | 'local+ai';
    reasons: string[];
    ai_model: string | null;
    local_category?: ProfileCategory | null;
    local_confidence?: number | null;
    ai_category?: ProfileCategory | null;
    ai_confidence?: number | null;
  } | null;
  found_via?: LeadFoundVia[];
  analysis: {
    signals: string[];
    confidence: number;
    extracted_signals?: {
      browser_capture?: {
        bio_method?: string;
        captured_at: string;
        unknown_fields: string[];
        description: string;
        header: string;
      };
    };
  } | null;
  breakdown: { rule: string; reason: string; points: number }[];
}
export interface SearchConfig {
  name: string;
  seed_accounts: string[];
  keywords: string[];
  hashtags: string[];
  genres: string[];
  min_followers: number;
  max_followers: number;
  activity_days: number;
  minimum_score: number;
  target_leads: number;
}
export interface SearchJob extends SearchConfig {
  id: number;
  status: string;
  stage: string;
  candidates_found: number;
  profiles_analyzed: number;
  artists_detected: number;
  qualified_leads: number;
  created_at: string;
  started_at: string | null;
  completed_at: string | null;
  errors: { message: string; provider?: string }[];
}
export interface InstagramWarmupHistoryRun {
  id: string;
  profile_id: string;
  profile_name: string;
  status: 'running' | 'done' | 'stopped' | 'interrupted' | 'failed';
  stage: string;
  started_at: number;
  completed_at: number | null;
  targets: { messages: number; likes: number; follows: number };
  sent: number;
  liked: number;
  followed: number;
  checked: number;
}
export interface InstagramWarmupHistoryDetail extends InstagramWarmupHistoryRun {
  events: { at: number; text: string; username: string; outcome: string }[];
  settings: {
    queries: string[];
    message: string;
    messages: number;
    likes: number;
    follows: number;
    delay_seconds: number;
  } | null;
}
export interface DashboardData {
  total: number;
  qualified: number;
  today: number;
  active: number;
  genres: { name: string; count: number }[];
  distribution: number[];
  jobs: SearchJob[];
  leads: Lead[];
}
export interface LeadQuery {
  page: number;
  page_size: number;
  search: string;
  genre: string;
  status: string;
  source: string;
  minimum_score: number;
  min_followers: number;
  max_followers: number;
  activity_days: number | null;
  sort: string;
  descending: boolean;
  job_id?: number;
}
export interface SettingsData {
  min_followers: number;
  max_followers: number;
  activity_days: number;
  minimum_score: number;
  target_leads: number;
  enabled_providers: string[];
  weights: Record<string, number>;
  page_delay_min: number;
  page_delay_max: number;
  profiles_per_hour: number;
  profiles_per_run: number;
  rate_limit_pause_minutes: number;
  scout_methods: ScoutMethod[];
  scout_profile_type: 'artists' | 'artists_producers' | 'everyone';
  scout_use_followers_range: boolean;
  scout_min_followers: number;
  scout_max_followers: number;
  scout_only_contacts: boolean;
  scout_allow_unknown_followers: boolean;
  scout_min_confidence: number;
  scout_lead_status: 'new' | 'reviewed' | 'qualified';
  scout_add_to_outreach: boolean;
  scout_skip_processed: boolean;
  scout_skip_recent_sources: boolean;
  scout_rotate_sources: boolean;
  scout_source_cooldown_hours: number;
  scout_sources_per_run: number;
  scout_follow_page_size: number;
  scout_follow_delay_seconds: number;
  scout_followers_max: number;
  scout_following_max: number;
  scout_close_browser: boolean;
  scout_auto_sources: Array<'producer' | 'media' | 'artist'>;
  scout_auto_source_min_followers: number;
  scout_auto_source_min_confidence: number;
  scout_ai_mode: 'off' | 'uncertain' | 'always';
  scout_ai_provider: 'openrouter' | 'cloudflare';
  scout_ai_model: string;
  scout_ai_cloudflare_model: string;
  scout_ai_timeout_seconds: number;
  scout_ai_concurrency: number;
  scout_ai_min_confidence: number;
  scout_max_posts_per_source: number;
  scout_max_scroll_rounds: number;
  scout_scroll_delay_ms: number;
  scout_max_no_progress_rounds: number;
  scout_max_retries: number;
  scout_max_item_failures: number;
  scout_debug: boolean;
  outreach_skip_previously_contacted: boolean;
  outreach_send_interval_seconds: number;
  outreach_daily_limit_per_sender: number;
  outreach_max_attempts: number;
  outreach_rate_limit_pause_minutes: number;
  inbox_region: string;
  inbox_max_threads: number;
  inbox_delay_min_seconds: number;
  inbox_delay_max_seconds: number;
  scout_ignore_usernames: string[];
  scout_profile_cache_hours: number;
  scout_recent_captions: number;
  scout_fast_profiles: boolean;
}
export interface DiscoveryMetrics {
  itemsSeen: number;
  itemsProcessed: number;
  candidatesFound: number;
  duplicatesSkipped: number;
  alreadyProcessed: number;
  failures: number;
}
export type ScoutMethod = 'profiles' | 'posts' | 'tagged' | 'followers' | 'following';
export interface ScoutStats {
  discovered: number;
  resolved?: number;
  classified?: number;
  analyzed: number;
  leads: number;
  leads_updated?: number;
  skipped: number;
  errors: number;
  /** Skips per LeadSkipReason in this run. */
  skips?: Record<string, number>;
  current_source: string | null;
  current_profile: string | null;
  sources: string[];
  sources_done: string[];
  providers?: Record<string, Record<string, DiscoveryMetrics>>;
}
export interface ScoutSourceRow {
  url: string;
  username: string;
  enabled: boolean;
  last_scanned_at: string | null;
  status: string;
  availability?: 'ready' | 'busy' | 'cooldown' | 'rate_limited' | 'disabled';
  available_at?: string | null;
  leads_found: number;
  candidates_found?: number;
  profiles_resolved?: number;
  profiles_skipped?: number;
  errors_count?: number;
  /** Added by the scout itself: the profile's category and where it was found. */
  found_as?: 'producer' | 'media' | 'artist' | null;
  found_via?: string | null;
}
export type ScoutEventType =
  | 'scout:run-started'
  | 'scout:source-started'
  | 'scout:source-completed'
  | 'scout:candidate-found'
  | 'scout:profile-resolving'
  | 'scout:profile-resolved'
  | 'scout:classification-started'
  | 'scout:classification-completed'
  | 'scout:profile-skipped'
  | 'scout:lead-created'
  | 'scout:lead-updated'
  | 'scout:error'
  | 'scout:paused'
  | 'scout:resumed'
  | 'scout:cancelled'
  | 'scout:completed'
  | 'scout:discovery-page';
export interface ScoutEvent {
  id: number;
  job_id: number;
  type: ScoutEventType;
  payload: {
    run_id?: number;
    lead_id?: number;
    username?: string;
    source?: string;
    method?: string;
    reason?: string;
    details?: string | null;
    kind?: 'profile' | 'source' | 'fatal' | 'rate_limit';
    category?: string | null;
    confidence?: number | null;
    change?: string;
    log?: string;
    [key: string]: unknown;
  };
  created_at: string;
}
export interface ProviderHealth {
  provider: string;
  status: string;
  last_request_at?: string;
  last_success_at?: string;
  last_error: string | null;
}
export interface BrowserProxy {
  scheme: 'http' | 'socks5';
  host: string;
  port: number;
  username?: string | null;
  has_password?: boolean;
}
export type ExternalBrowserProvider = 'nst' | 'dolphin';
export interface ExternalBrowserProfile {
  provider: ExternalBrowserProvider;
  id: string;
  port: number;
}
export interface BrowserProfile {
  id: string;
  browser_channel?: 'bundled' | 'chrome';
  name: string;
  cookie_count: number;
  proxy: BrowserProxy | null;
  external?: ExternalBrowserProfile;
}
export interface CaptureQueue {
  id: number;
  scout?: boolean;
  kind?: string;
  status: string;
  stage: string;
  cursor: number;
  total: number;
  url: string | null;
  error: string | null;
  candidates?: number;
  notices?: string[];
  wait_seconds?: number;
  wait_reason?: string | null;
  profile_id?: string;
  found?: number;
  backlog?: number;
  stats?: ScoutStats;
}
export interface ScoutAccountRow {
  profile: BrowserProfile;
  target: number;
  found: number;
  run: CaptureQueue | null;
}

// ---------- Outreach ----------

export type CampaignStatus =
  'draft' | 'scheduled' | 'running' | 'paused' | 'completed' | 'cancelled' | 'failed';
export type RecipientStatus = 'pending' | 'queued' | 'sending' | 'sent' | 'skipped' | 'failed' | 'cancelled';
export type SenderStatus = 'active' | 'paused' | 'auth_required' | 'checkpoint' | 'rate_limited' | 'disabled';

export interface OutreachTemplate {
  id: number;
  name: string;
  body: string;
  enabled: boolean;
  created_at: string;
  updated_at: string;
}
export interface FollowUpStep {
  delay_days: number;
  text: string;
}
/** A saved chain: a template of follow-ups. Saving it sends nothing. */
export interface FollowUpSequence {
  id: number;
  name: string;
  steps: FollowUpStep[];
  enabled: boolean;
  version: number;
  /** Chains started from it that are still going (active, paused, review). */
  open_runs: number;
}
export interface SequencePreview {
  steps: (FollowUpStep & { day: number; valid: boolean; errors: string[]; fallbacks: string[] })[];
}
export type FollowUpRunStatus = 'active' | 'paused' | 'review' | 'completed' | 'stopped' | 'failed';
/** A started chain of one conversation. */
export interface FollowUpRun {
  id: number;
  lead_id: number;
  username: string;
  display_name: string;
  sender_id: string;
  sender_name: string;
  sequence_name: string;
  status: FollowUpRunStatus;
  reason: string | null;
  details: string | null;
  /** Index of the next step; equals `total` once every step went out. */
  step: number;
  total: number;
  last_sent_at: string | null;
  next_at: string | null;
  sending: boolean;
  review_job_id: number | null;
  review_step: number | null;
  conversation_status: 'waiting_reply' | 'replied' | 'stopped';
  steps: {
    delay_days: number;
    text: string;
    status: 'pending' | 'sending' | 'sent' | 'unconfirmed' | 'failed' | 'cancelled' | null;
    sent_at: string | null;
    error: string | null;
  }[];
}
export interface FollowUpRuns {
  total: number;
  counts: Partial<Record<FollowUpRunStatus, number>>;
  items: FollowUpRun[];
}
export interface RenderedTemplate {
  text: string;
  valid: boolean;
  errors: string[];
  fallbacks: string[];
  length: number;
}
export interface AudienceLead {
  id: number;
  username: string;
  display_name: string;
  followers: number;
  status: string;
  do_not_contact: boolean;
  contacted: boolean;
  created_at: string;
  profile_type: string | null;
  confidence: number | null;
  email: string | null;
  phone: string | null;
  source_username: string | null;
  discovery_method: string | null;
}
export interface AudienceQuery {
  search: string;
  profile_types: string[];
  min_followers: number;
  max_followers: number | null;
  has_email: boolean;
  has_phone: boolean;
  statuses: string[];
  source_username: string;
  discovery_method: string;
  min_confidence: number;
  created_from: string | null;
  created_to: string | null;
  include_dnc: boolean;
  include_contacted: boolean;
  page: number;
  page_size: number;
}
export interface OutreachSender {
  id: string;
  name: string;
  has_session: boolean;
  open: boolean;
  status: SenderStatus;
  reason: string | null;
  until: string | null;
  last_sent_at: string | null;
  sent_24h: number;
  daily_limit: number;
}
/** «Найти и написать»: the parser run of one account, then «Рассылка» to its new leads. */
export interface AutopilotState {
  status: 'idle' | 'starting' | 'scouting' | 'sending' | 'done' | 'failed' | 'stopped' | 'cancelled';
  profile_ids: string[];
  accounts: string[];
  /** New leads per account; `goal` is the total over the accounts. */
  target: number;
  goal: number;
  scout_found: number;
  found?: number;
  sent: number;
  total: number;
  message: string;
}
/** «Ответы»: one reading of an account's outreach threads. */
export interface InboxScan {
  id: number;
  sender: string;
  sender_name: string;
  status: 'running' | 'done' | 'stopped';
  days: number;
  total: number;
  done: number;
  replied: number;
  found: number;
  errors: number;
  reason: string;
  /** Why the next thread waits (closed window, parser running); empty while reading. */
  waiting: string;
  started_at: string;
  finished_at: string | null;
}
export interface InboxFinding {
  id: number;
  username: string;
  kind: 'phone' | 'email';
  value: string;
  raw: string;
  snippet: string;
  /** The country code came from the default region. */
  guessed: boolean;
  sender: string;
  found_at: string;
}
export interface InboxState {
  scan: InboxScan | null;
  findings: InboxFinding[];
  counts: { new: number; added: number; hidden: number };
}
export interface CampaignPreview {
  total: number;
  eligible: number;
  skipped: Record<string, number>;
  invalid_messages: number;
  accounts: number;
  active_accounts: number;
  estimated_queued: number;
  examples: {
    lead_id: number;
    username: string;
    display_name: string;
    sender_id: string | null;
    sender_name: string;
    message: string;
    fallbacks: string[];
  }[];
}
export interface OutreachCampaign {
  id: number;
  name: string;
  status: CampaignStatus;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  scheduled_at: string | null;
  template_id: number;
  followup_sequence_id: number | null;
  sender_strategy: 'single' | 'round_robin';
  sender_ids: string[];
  total_recipients: number;
  queued_count: number;
  sent_count: number;
  skipped_count: number;
  failed_count: number;
  replied_count: number;
}
export interface CampaignDetail extends OutreachCampaign {
  template: OutreachTemplate | null;
  sequence: FollowUpSequence | null;
  senders: Pick<OutreachSender, 'id' | 'name' | 'status' | 'reason' | 'until' | 'sent_24h' | 'daily_limit'>[];
  reasons: Record<string, number>;
}
export interface CampaignRecipient {
  id: number;
  campaign_id: number;
  lead_id: number;
  username: string;
  display_name: string;
  followers: number;
  profile_type: string | null;
  sender_account_id: string | null;
  sender_name: string | null;
  status: RecipientStatus;
  skip_reason: string | null;
  failure_reason: string | null;
  reason_details: string | null;
  needs_review: boolean;
  queued_at: string | null;
  sent_at: string | null;
  failed_at: string | null;
  replied_at: string | null;
  rendered_message: string | null;
}
export type OutreachEventType =
  | 'campaign:created'
  | 'campaign:started'
  | 'campaign:paused'
  | 'campaign:resumed'
  | 'campaign:cancelled'
  | 'campaign:completed'
  | 'recipient:queued'
  | 'recipient:sending'
  | 'recipient:sent'
  | 'recipient:skipped'
  | 'recipient:failed'
  | 'recipient:replied'
  | 'sender:unavailable'
  | 'followup:sent'
  | 'followup:review'
  | 'followup:stopped';
export interface OutreachEvent {
  id: number;
  campaign_id: number | null;
  type: OutreachEventType;
  payload: Record<string, unknown>;
  created_at: string;
}
export interface LeadOutreach {
  do_not_contact: boolean;
  contacted: boolean;
  last_contacted_at: string | null;
  sender_name: string | null;
  conversation_status: 'waiting_reply' | 'replied' | 'stopped' | null;
  campaign: {
    id: number;
    recipient_id: number;
    name: string;
    status: RecipientStatus;
    reason: string | null;
    needs_review: boolean;
  } | null;
  pending_followups: number;
  followup: FollowUpRun | null;
  messages: { direction: 'outbound' | 'inbound'; type: string; body: string; sent_at: string }[];
}
export type WorkspaceStatus = 'new' | 'contacted' | 'review' | RecipientStatus;
export interface WorkspaceUsername {
  username: string;
  status: WorkspaceStatus;
  reason: string | null;
  details: string | null;
}
export interface OutreachWorkspace {
  usernames: WorkspaceUsername[];
  messages: string[];
  sender_ids: string[];
  /** The chain the next «Рассылка» starts after each confirmed message; null: none. */
  followup_sequence_id: number | null;
  campaign: OutreachCampaign | null;
  running: boolean;
}

// ---------- iMessage through the iPhone ----------
export type IMessageJobStatus = 'pending' | 'issued' | 'execution_acknowledged' | 'uncertain' | 'failed';
export type IMessageProtocol = 'legacy' | 'v2';
export interface IMessageRecipient {
  phone: string;
  message: string;
  /** Latest status of the number in a real (non-test) campaign. */
  status: IMessageJobStatus | null;
}
export interface IMessageAttachment {
  id: string;
  filename: string;
  mime: string;
  size: number;
}
/** One message of a template or chain: text, files or both. */
export interface IMessagePart {
  text: string;
  attachments: IMessageAttachment[];
}
/** How the signed Shortcut sends a chain; `error` when it cannot. */
export interface IMessagePlan {
  messages: number;
  launches: number;
  error: string | null;
}
export interface IMessageTemplate {
  id: number;
  name: string;
  folder: string;
  parts: IMessagePart[];
  plan: IMessagePlan;
  updated_at: string;
}
export interface IMessageCampaign {
  id: number;
  protocol: IMessageProtocol;
  status: 'running' | 'paused' | 'stopped' | 'finished';
  is_test: boolean;
  delay_seconds: number;
  /** Jobs: one per recipient, or one per message of a chain. */
  total: number;
  /** Messages per recipient, launches of the Shortcut, and the launch the phone gets next. */
  messages: number;
  runs: number;
  next_run: number | null;
  created_at: string;
  finished_at: string | null;
  counts: Record<IMessageJobStatus, number>;
}
export interface IMessageJob {
  id: number;
  key: string;
  position: number;
  /** Index of the message in the chain. */
  step: number;
  phone: string;
  message: string;
  status: IMessageJobStatus;
  attempts: number;
  issued_at: string | null;
  text_acked_at: string | null;
  acked_at: string | null;
  ack_scope: 'text' | 'complete' | 'manual' | null;
  resolution: string | null;
  note: string | null;
}
export interface IMessageBridge {
  running: boolean;
  ip: string | null;
  port: number;
  addresses: string[];
  token_valid: boolean;
  token_expires_at: string | null;
  last_seen: { ip: string; at: string; user_agent: string } | null;
  connect_url: string | null;
  urls: Record<IMessageProtocol, string> | null;
  deep_links: Record<IMessageProtocol, string> | null;
}
export interface IMessageState {
  bridge: IMessageBridge;
  workspace: {
    recipients: IMessageRecipient[];
    /** Variants given to recipients in turn; {Phone} becomes the recipient. */
    messages: string[];
    attachments: IMessageAttachment[];
    /** A chain every recipient gets in order; empty when the variants are used. */
    sequence: IMessagePart[];
    plan: IMessagePlan | null;
    protocol: IMessageProtocol;
    shortcut_name: string;
    legacy_shortcut_name: string;
    delay_seconds: number;
  };
  campaign: IMessageCampaign | null;
  active: boolean;
  jobs: IMessageJob[];
  skipped?: number;
  added?: number;
}
export interface IMessageEvent {
  id: number;
  campaign_id: number | null;
  job_id: number | null;
  type: string;
  detail: string;
  created_at: string;
}
export interface IMessagePreview {
  protocol: IMessageProtocol;
  items: {
    phone: string;
    text: string;
    individual: boolean;
    messages?: { text: string; files: number; launch: number }[];
  }[];
  payload: Record<string, unknown>;
}

export type CrmId = 'instagram' | 'imessage' | 'email';
export type CrmChannelKind = 'instagram' | 'email' | 'phone';
export interface CrmChannel {
  kind: CrmChannelKind;
  value: string;
}
export type CrmColor = 'violet' | 'blue' | 'green' | 'amber' | 'red' | 'pink' | 'slate';
export interface CrmStatus {
  label: string;
  color: CrmColor;
  /** Shown before the label; empty or absent when there is none. */
  emoji?: string;
}
export interface CrmContact {
  id: number;
  /** Shared CRM: whose contact it is; `mine` is false only in an admin's view of others. */
  owner_id: string | null;
  owner_name: string;
  mine: boolean;
  name: string;
  /** 'Cloud Parser' for contacts the cloud parser created. */
  source?: string;
  /** What the cloud parser found; set on the server only. */
  cloud?: CloudContactInfo | null;
  statuses: string[];
  channels: CrmChannel[];
  notes: string;
  last_contact_at: string | null;
  next_action: string;
  next_action_at: string | null;
  earned: number;
  potential: number;
  lead_id: number | null;
  deleted_at: string | null;
  attention: boolean;
}
// ---------- Cloud parser (what it left on CRM contacts) ----------
export type CloudCategory = 'ARTIST' | 'PRODUCER' | 'MEDIA' | 'OTHER' | 'UNKNOWN';
// ---------- Assistant ----------
export interface AssistantItem {
  images?: string[];
  kind: 'user' | 'assistant' | 'tool' | 'send';
  text: string;
  workspace?: string;
  message_id?: number;
  command_result?: AssistantCommandResult;
}
export interface AssistantCommandResult {
  command: string;
  directory: string;
  exit_code: number;
  output: string;
  truncated: boolean;
  stopped?: 'cancelled' | 'timeout' | 'output_limit';
}
/** A message submitted from the current chat. */
export interface AssistantChatSend {
  attachments?: string[];
  id: number;
  handle: string;
  contact_name: string;
  text: string;
  campaign_id: number | null;
}
/** An action the assistant proposed; it runs on «Выполнить». */
export interface AssistantAction {
  id: number;
  kind: string;
  summary: string;
  threads_review?: { text: string; account: string; when?: string };
  warmup_review?: {
    account: string;
    queries: string[];
    message: string;
    messages: number;
    likes: number;
    follows: number;
    delay_seconds: number;
  };
  status: 'pending' | 'done' | 'failed';
  result: string;
  done_at: string | null;
}
/** A message sent through Messages on this Mac; the state comes from chat.db. */
export type MacSendState = 'queued' | 'dispatched' | 'sent' | 'delivered' | 'uncertain' | 'failed';
export interface AssistantSend {
  id: number;
  draft_id: number;
  handle: string;
  contact_name: string;
  text: string;
  state: MacSendState;
  note: string;
  confirmed_at: string | null;
  delivered_at: string | null;
}
export interface AssistantProvider {
  provider: 'anthropic' | 'compatible';
  base_url: string;
  main: string;
  anthropic_key: boolean;
  compatible_key: boolean;
  shared_key_available?: boolean;
}
export interface AssistantState {
  configured: boolean;
  running: boolean;
  step: string;
  error: string;
  models: { main: string };
  provider: AssistantProvider;
  messages: { available: boolean; reason: string };
  items: AssistantItem[];
  chat_sends: AssistantChatSend[];
  actions: AssistantAction[];
  usage: { today: number; month: number; by_model: Record<string, number> };
  /** Sending through Messages on this Mac: off outside macOS. */
  mac_send: { enabled: boolean; description: string };
  sends: AssistantSend[];
  agent?: {
    workspace: string | null;
    task: {
      id: number;
      status: 'running' | 'waiting' | 'paused' | 'done' | 'failed' | 'cancelled';
      steps: number;
      error: string;
      waiting_for: number | null;
      waiting_kind: 'search' | 'outreach' | null;
      command?: { id: string; cwd: string; command: string } | null;
      approval?: { id: string; tool: string; title: string; params: Record<string, unknown> } | null;
    } | null;
  };
}
/** «Диалоги» iMessage: a one-to-one chat of the Mac's Messages and its CRM contact. */
export interface IMessageDialogContact {
  id: number;
  crm: string;
  name: string;
  statuses: string[];
}
export interface IMessageDialog {
  handle: string;
  last_text: string;
  last_at: string | null;
  last_from_me: boolean;
  waiting_since: string | null;
  service: string;
  messages: number;
  contact: IMessageDialogContact | null;
  /** Why a reply cannot go from here; empty when it can. */
  reply_block: string;
}
export interface IMessageDialogsState {
  messages: { available: boolean; reason: string };
  sending: { enabled: boolean; description: string };
  threads: IMessageDialog[];
  sends: AssistantSend[];
}
export interface IMessageDialogThread {
  handle: string;
  contact: IMessageDialogContact | null;
  reply_block: string;
  messages: { from_me: boolean; text: string; at: string | null }[];
}
export interface TelegramStatus {
  linked: boolean;
  username?: string;
  notify?: boolean;
  bot?: string | null;
}
export interface TelegramLink {
  code: string;
  expires_at: string;
  bot: string;
  url: string;
}
export interface CloudContactInfo {
  job_id: string;
  checked_at: string;
  category: CloudCategory | null;
  confidence: number | null;
  reason: string | null;
  ai: boolean | null;
  via: string[];
  profile?: { followers?: number | null; full_name?: string | null };
}
export type CrmTab = 'all' | 'attention' | 'trash';
export interface CrmFilters {
  statuses?: string[];
  channels?: CrmChannelKind[];
  last?: 'never' | 'week' | 'month' | 'older';
  next?: 'none' | 'due' | 'planned';
  notes?: 'with' | 'without';
  money?: 'earned' | 'potential' | 'none';
}
export interface CrmList {
  items: CrmContact[];
  total: number;
  counts: Record<CrmTab, number>;
  totals: { earned: number; potential: number };
  statuses: CrmStatus[];
  labels: string[];
  /** Owners in an admin's copy, for the owner filter; empty for a user. */
  owners: { id: string; name: string; count: number; mine: boolean }[];
}
export interface CrmSource {
  id: 'leads' | CrmId;
  count: number;
}
export interface CrmImportResult {
  added: number;
  merged: number;
  skipped: number;
}

/** The signed-in account (core `account.state`); `configured` is false without a server. */
export interface AccountState {
  configured: boolean;
  signed_in: boolean;
  licensed: boolean;
  online: boolean;
  ready: boolean;
  /** Signed in and the first status check since the start is still on its way. */
  checking?: boolean;
  user: { id: string; email: string; display_name: string; role: Role } | null;
  role: Role | null;
  reason: string | null;
  /** While the server is unreachable: until when the offline pass keeps the app open. */
  offline_until?: string | null;
}

/** admin: everything; moderator: every CRM; user: own CRM. */
export type Role = 'user' | 'moderator' | 'admin';
export type KeyRole = 'user' | 'moderator';
export interface AdminUser {
  id: string;
  email: string;
  display_name: string;
  role: Role;
  blocked: boolean;
  created_at: string;
}
export interface AdminKey {
  id: string;
  key_hint: string;
  user_id: string | null;
  bound: boolean;
  note: string;
  /** The role the key grants on activation. */
  role: KeyRole;
  created_at: string | null;
  activated_at: string | null;
  revoked_at: string | null;
}
export interface AdminOverview {
  me: string;
  users: AdminUser[];
  keys: AdminKey[];
  key?: string;
}
export interface SpotifySettings {
  min_listeners: number;
  max_listeners: number;
  queries: string[];
  seeds: string[];
  use_playlists: boolean;
  use_search: boolean;
  use_related: boolean;
  release_days: number;
  target: number;
}
export interface SpotifyRun {
  id: number;
  status: 'running' | 'done' | 'stopped' | 'failed' | 'interrupted';
  target: number;
  checked: number;
  found: number;
  step: string;
  message: string;
  started_at: string | null;
  finished_at: string | null;
}
export interface SpotifyState {
  running: boolean;
  settings: SpotifySettings;
  run: SpotifyRun | null;
  totals: { found: number; new: number; checked: number };
}
export interface SpotifyArtist {
  id: string;
  name: string;
  url: string;
  listeners: number;
  followers: number;
  instagram: string | null;
  release_name: string;
  release_date: string | null;
  city: string;
  country: string;
  status: 'found' | 'out_of_range' | 'no_instagram' | 'old_release' | 'known';
  status_text: string;
  source: string;
  checked_at: string | null;
  outreach_at: string | null;
  crm_at: string | null;
}
export type SpotifyView = 'new' | 'found' | 'skipped';
export type EmailAccountStatus = 'active' | 'paused' | 'auth_failed' | 'limited' | 'bounces';
export interface EmailAccount {
  id: number;
  address: string;
  display_name: string;
  status: EmailAccountStatus;
  status_label: string;
  reason: string;
  until: string | null;
  daily_limit: number;
  warmup: boolean;
  cap_today: number;
  sent_24h: number;
  next_send_at: string | null;
  checked_at: string | null;
}
export interface EmailRecipient {
  email: string;
  name: string;
  lead_id: number | null;
}
export interface EmailFollowup {
  days: number;
  body: string;
}
export interface EmailWorkspace {
  recipients: EmailRecipient[];
  subjects: string[];
  bodies: string[];
  followups: EmailFollowup[];
  signature: string;
  interval_min_seconds: number;
  interval_max_seconds: number;
  window_zone: string;
  window_start_hour: number;
  window_end_hour: number;
  skip_previously_emailed: boolean;
  window_open_now: boolean;
}
export interface EmailCampaign {
  id: number;
  status: 'running' | 'paused' | 'stopped' | 'finished';
  total: number;
  sent: number;
  pending: number;
  failed: number;
  skipped: number;
  followups_sent: number;
  replies: number;
  bounces: number;
  window: string;
  created_at: string;
  finished_at: string | null;
}
export interface EmailJob {
  id: number;
  campaign_id: number;
  step: number;
  email: string;
  name: string;
  subject: string;
  status: string;
  label: string;
  note: string;
  due_at: string | null;
  sent_at: string | null;
  account_id: number | null;
}
export interface EmailState {
  accounts: EmailAccount[];
  workspace: EmailWorkspace;
  campaigns: EmailCampaign[];
  jobs: EmailJob[];
  stats: {
    sent_24h: number;
    replies_24h: number;
    sent_total: number;
    replies_total: number;
    bounces_total: number;
    suppressed: number;
  };
  inbox: { at: string; replies: number; bounces: number; unsubscribed: number; errors: string[] } | null;
  inbox_pending: boolean;
  zones: string[];
}
export interface EmailPreview {
  to: string;
  subject: string;
  body: string;
  followups: EmailFollowup[];
}

export interface EmailThreadMessage {
  direction: 'in' | 'out';
  kind: 'campaign' | 'followup' | 'reply' | 'manual';
  subject: string;
  body: string;
  at: string | null;
  account_id: number | null;
  account: string;
}
export interface EmailThread {
  address: string;
  from: string;
  can_reply: boolean;
  blocker: string;
  unsubscribed: boolean;
  messages: EmailThreadMessage[];
}

export interface WarmupAccount {
  id: number;
  address: string;
  status: EmailAccountStatus;
  pool_warmup: boolean;
  warm_target: number;
  cap_today: number;
  sent_24h: number;
  next_at: string | null;
  started_at: string | null;
  inbox_7d: number;
  spam_7d: number;
  missing_7d: number;
  inbox_rate: number | null;
}
export interface WarmupPartner {
  id: number;
  profile_id: string;
  profile_name: string;
  address: string;
  enabled: boolean;
  status: 'new' | 'ok' | 'error';
  note: string;
  last_used_at: string | null;
  handled_7d: number;
}
export interface WarmupEvent {
  id: number;
  at: string | null;
  from: string;
  to: string;
  depth: number;
  status: 'pending' | 'done' | 'failed';
  placement: 'inbox' | 'spam' | 'missing' | null;
  answered: boolean;
  note: string;
}
export interface WarmupState {
  accounts: WarmupAccount[];
  partners: WarmupPartner[];
  recent: WarmupEvent[];
  pending: number;
  pending_partners: number;
  nst: { configured: boolean; url: string; note: string };
  detect: { running: boolean; done: number; total: number; found: number };
  hours: { zone: string; start: number; end: number; open_now: boolean };
  limits: { start: number; step: number; max: number };
}

export type ThreadsPostStatus =
  'draft' | 'scheduled' | 'publishing' | 'published' | 'failed' | 'review' | 'cancelled' | 'missed';
export interface ThreadsAccount {
  id: number;
  username: string;
  name: string;
  status: 'active' | 'reauth' | 'disconnected';
  status_label: string;
  reason: string;
  paused: boolean;
  /** Daily posting times on the computer's clock, "HH:MM". */
  slots: string[];
  expires_at: string | null;
  expiring: boolean;
  connected_at: string;
  auth_mode: 'api' | 'browser';
  browser_profile_id: string | null;
}
export interface ThreadsPost {
  id: number;
  account_id: number | null;
  text: string;
  status: ThreadsPostStatus;
  status_label: string;
  scheduled_at: string | null;
  slot: boolean;
  attempts: number;
  next_attempt_at: string | null;
  permalink: string | null;
  published_at: string | null;
  error: string;
  updated_at: string;
  manual: boolean;
}
export interface ThreadsState {
  accounts: ThreadsAccount[];
  browser_profiles: BrowserProfile[];
  browser_auth: { profile_id: string; status: 'waiting' | 'done' | 'error'; message: string } | null;
  posts: ThreadsPost[];
  paused: boolean;
  zone: { name: string; offset_minutes: number };
  today: string;
}
export interface BackgroundSettings {
  close_to_tray: boolean;
  start_in_tray: boolean;
  notifications: boolean;
  keep_awake: boolean;
  autostart: boolean;
  autostart_supported: boolean;
}
