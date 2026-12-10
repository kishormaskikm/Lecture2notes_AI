export interface VideoUploadResponse {
  video_id: string;
  filename: string;
  file_size: number;
  status: string;
  duration_seconds: number | null;
  width: number | null;
  height: number | null;
  has_audio: boolean | null;
}

export interface ApiErrorDetail {
  type?: string;
  message?: string;
  details?: unknown;
}

export interface ApiErrorEnvelope {
  error?: ApiErrorDetail;
  detail?: string | Array<{ msg?: string }>;
}

export class ApiRequestError extends Error {
  readonly status: number | null;
  readonly type: string | null;

  constructor(message: string, status: number | null = null, type: string | null = null) {
    super(message);
    this.name = 'ApiRequestError';
    this.status = status;
    this.type = type;
  }
}

export type ProcessingStageId =
  | 'audio'
  | 'transcription'
  | 'frames'
  | 'frame_selection'
  | 'ocr'
  | 'evidence_chunks'
  | 'ai_evidence'
  | 'claude_handoff';

export type StageState =
  | 'pending'
  | 'running'
  | 'completed'
  | 'failed'
  | 'interrupted';

export interface ProcessingStageInfo {
  id: ProcessingStageId;
  label: string;
  description: string;
  supportsRetry: boolean;
}

export interface StageProgress {
  id: ProcessingStageId;
  label: string;
  description: string;
  state: StageState;
  backendStatus: string | null;
  detail: string | null;
  error: string | null;
  warnings: string[];
}

export interface VideoMetadataResponse {
  video_id: string;
  filename?: string;
  original_filename?: string;
  file_size?: number;
  status?: string;
}

export interface StageStatusResponse {
  video_id?: string;
  status?: string;
  error?: string | null;
  warnings?: string[];
  segment_count?: number;
  frame_count?: number;
  selected_count?: number;
  total_chunks?: number;
}

export interface HandoffPreflightResponse {
  ready: boolean;
  blockers?: string[];
  warnings?: string[];
}

export interface HandoffContextMetrics {
  word_count?: number;
  character_count?: number;
  estimated_claude_text_tokens?: number;
}

export interface HandoffStatusResponse {
  status: string;
  artifact_available?: boolean;
  error?: string | null;
  last_error?: string | null;
  warnings?: string[];
  completed_at?: string | null;
  context_metrics?: HandoffContextMetrics;
}

