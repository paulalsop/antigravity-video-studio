export type StationId = "cn" | "global";
export type TrackId = "education" | "ecommerce" | "game_cg";
export type AspectRatio = "16:9" | "9:16" | "21:9" | "1:1";
export type ThemeMode = "dark" | "light";
export type SafeZoneMode = "off" | "douyin_9x16" | "subtitle_16x9" | "cinema_21x9";

export interface StationSummary {
  station: StationId;
  label: string;
  short_label?: string;
  authenticated: boolean;
  key_masked: string;
  currency: string;
  currency_symbol: string;
  web_base: string;
  api_base: string;
}

export interface AuthStatus {
  authenticated: boolean;
  station: StationId;
  station_label: string;
  station_short?: string;
  web_base: string;
  api_base: string;
  currency: string;
  currency_symbol: string;
  key_masked: string;
  configured_stations: Record<StationId, StationSummary>;
}

export interface QuotaInfo {
  station: StationId;
  currency: string;
  currency_symbol: string;
  available_balance: number;
  frozen_amount: number;
  key_limit: number | null;
}

export interface GuardrailsConfig {
  min_balance_floor_cny: number | null;
  min_balance_floor_usd: number | null;
  default_project_budget_cny: number;
  default_project_budget_usd: number;
  require_pilot_for_long_projects: boolean;
  pilot_shot_threshold: number;
}

export interface AnchorAsset {
  anchor_id: string;
  name: string;
  asset_type: "image" | "audio" | "video";
  local_path: string;
  sha256?: string;
  asset_id?: string | null;
  reused_from_cache?: boolean;
  crop_mode?: string;
  aspect_ratio?: string;
  status?: string;
  media_url?: string;
  tags?: string[];
}

export interface ShotTake {
  take_number: number;
  task_id?: string | null;
  kind?: "ai_video" | "motion_card";
  model?: string;
  template?: string;
  resolution?: string;
  is_draft?: boolean;
  starred?: boolean;
  local_video_path?: string | null;
  local_last_frame_path?: string | null;
  media_url?: string | null;
  last_frame_media_url?: string | null;
  poster_url?: string | null;
  charged_amount: number;
  prompt_used?: string;
  created_at?: string;
  upgraded_from_take?: number;
}

export interface Shot {
  shot_id: string;
  chapter_id: string;
  index: number;
  title: string;
  kind: "ai_video" | "motion_card";
  duration: number;
  model: string;
  mode: string;
  resolution: string;
  draft: boolean;
  chain_from_previous_last_frame?: boolean;
  anchor_ids: string[];
  voice_anchor_id?: string | null;
  action_prompt: string;
  style_tags: string[];
  camera: string;
  lighting: string;
  dialogue: string;
  sfx_prompt: string;
  no_embedded_text: boolean;
  custom_prompt_override?: string | null;
  compiled_prompt?: string;
  motion_template?: string;
  motion_payload?: Record<string, unknown>;
  external_audio_path?: string | null;
  status: "pending" | "queued" | "submitting" | "running" | "succeeded" | "failed" | "paused_budget" | "cancelled";
  progress: number;
  error?: string | null;
  attempts?: number;
  reserved_amount?: number;
  active_take_index: number;
  takes: ShotTake[];
}

export interface Chapter {
  chapter_id: string;
  title: string;
  shots: Shot[];
}

export interface ProjectDeliverables {
  platform_preset?: string;
  subtitled_mp4?: string;
  subtitled_mp4_url?: string;
  clean_mp4?: string;
  clean_mp4_url?: string;
  srt_path?: string;
  srt_path_url?: string;
  vtt_path?: string;
  vtt_path_url?: string;
  ass_path?: string;
  cover_jpg?: string | null;
  cover_jpg_url?: string | null;
  animatic_mp4?: string | null;
  animatic_mp4_url?: string | null;
  subtitles_burned?: boolean;
  subtitle_count?: number;
  chapter_pack?: Array<{
    chapter_id: string;
    title: string;
    path: string;
    duration: number;
    media_url?: string;
  }>;
}

export interface CostLedgerEntry {
  entry_id: string;
  timestamp: string;
  operation: string;
  shot_id?: string | null;
  take_number?: number | null;
  model: string;
  resolution?: string | null;
  is_draft: boolean;
  simulated: boolean;
  currency: string;
  amount: number;
  task_id?: string | null;
  note?: string;
}

export interface CostLedgerSummary {
  currency: string;
  currency_symbol: string;
  entry_count: number;
  total_charged: number;
  draft_charged: number;
  final_hd_charged: number;
  image_anchor_charged: number;
  free_motion_renders: number;
  simulated_dry_runs: number;
  by_model: Record<string, number>;
  by_shot: Record<string, number>;
  budget_limit?: number | null;
  entries: CostLedgerEntry[];
}

export interface ValidationIssue {
  code: string;
  shot_id: string | null;
  message: string;
  fix_hint: string;
}

export interface StoryboardValidation {
  valid: boolean;
  blocking_errors: ValidationIssue[];
  warnings: ValidationIssue[];
  summary: {
    chapters: number;
    total_shots: number;
    ai_shots: number;
    motion_card_shots: number;
    total_duration_seconds: number;
    aspect_ratio: string;
    blocking_error_count: number;
    warning_count: number;
  };
}

export interface DoctorCheck {
  id: string;
  name: string;
  status: "pass" | "warn" | "fail";
  detail: string;
  fix_hint: string;
}

export interface DoctorReport {
  ok: boolean;
  overall_status: "healthy" | "degraded" | "action_required";
  passed: number;
  warnings: number;
  failed: number;
  summary_lines: string[];
  checks: DoctorCheck[];
}

export interface ConnectivityResult {
  ok: boolean;
  station: StationId;
  station_label: string;
  api_base: string;
  latency_ms: number;
  currency: string;
  available_balance: number;
  frozen_amount: number;
  models_count: number;
}

export interface PlatformPreset {
  id: string;
  label: string;
  aspect_ratio: AspectRatio;
  resolution: string;
  width: number;
  height: number;
  fps: number;
  loudnorm_i: number;
  safe_zone: string;
}

export interface VideoProject {
  project_id: string;
  slug: string;
  title: string;
  track: TrackId;
  aspect_ratio: AspectRatio;
  resolution: string;
  budget_limit?: number | null;
  pilot_approved?: boolean;
  project_dir?: string;
  anchors: AnchorAsset[];
  chapters: Chapter[];
  deliverables?: ProjectDeliverables;
  cost_ledger?: CostLedgerEntry[];
  charged_amount: number;
  reserved_amount: number;
  updated_at?: string;
}

export interface IPLibraryItem {
  id: string;
  name: string;
  asset_type: "image" | "audio" | "video";
  tags: string[];
  local_path: string;
  sha256: string;
  asset_id?: string | null;
  media_url?: string;
}

export interface StarterTemplate {
  id: string;
  track: TrackId;
  badge: string;
  title: string;
  subtitle: string;
  aspect_ratio: AspectRatio;
  resolution: string;
  budget_limit: number;
  chapters: Chapter[];
}

export interface RecentProjectEntry {
  project_id: string;
  slug: string;
  title: string;
  track: TrackId;
  project_dir: string;
  updated_at: string;
}

export interface StudioSnapshot {
  auth: AuthStatus;
  quota: QuotaInfo | null;
  remote_error?: string | null;
  models: Array<Record<string, unknown>>;
  guardrails: GuardrailsConfig;
  ffmpeg: { available: boolean; ffmpeg_path?: string | null; ffprobe_path?: string | null; version?: string | null };
  media_daemon: { origin: string; base_url: string };
  active_project: VideoProject | null;
  cost_estimate?: {
    currency: string;
    currency_symbol: string;
    estimated_total_configured: number;
    estimated_all_draft_480p: number;
    estimated_all_1080p: number;
    project_budget_limit: number;
    min_balance_floor?: number | null;
    exceeds_project_budget?: boolean;
  } | null;
  validation?: StoryboardValidation | null;
  cost_ledger?: CostLedgerSummary | null;
  platform_presets?: PlatformPreset[];
  recent_projects: RecentProjectEntry[];
  ip_library: IPLibraryItem[];
  starter_templates: StarterTemplate[];
}

export interface BrowserAuthSession {
  session_id: string;
  station: StationId;
  port: number;
  auth_url: string;
  callback_url: string;
  status: "pending" | "completed" | "expired" | "error" | "not_found";
  error?: string | null;
  expires_in_seconds?: number;
}
