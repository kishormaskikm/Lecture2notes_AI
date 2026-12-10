import { api, toApiRequestError } from '@/services/api';
import {
  ApiRequestError,
  type HandoffPreflightResponse,
  type HandoffStatusResponse,
  type ProcessingStageId,
  type ProcessingStageInfo,
  type StageStatusResponse,
  type VideoMetadataResponse,
  type VideoUploadResponse,
} from '@/types/job';

export interface UploadVideoOptions {
  onProgress?: (percent: number) => void;
  signal?: AbortSignal;
}

interface StageEndpointConfig extends ProcessingStageInfo {
  getPath: (videoId: string) => string;
  postPath: (videoId: string) => string;
}

export const PROCESSING_STAGES: readonly StageEndpointConfig[] = [
  {
    id: 'audio',
    label: 'Extract Audio',
    description: 'Separating audio track from the uploaded video.',
    supportsRetry: false,
    getPath: (id) => `/api/v1/jobs/${id}/audio`,
    postPath: (id) => `/api/v1/jobs/${id}/audio/extract`,
  },
  {
    id: 'transcription',
    label: 'Transcribe Audio',
    description: 'Generating timestamped speech-to-text transcript.',
    supportsRetry: false,
    getPath: (id) => `/api/v1/jobs/${id}/transcription`,
    postPath: (id) => `/api/v1/jobs/${id}/transcribe`,
  },
  {
    id: 'frames',
    label: 'Extract Frames',
    description: 'Sampling video frames at configured intervals.',
    supportsRetry: true,
    getPath: (id) => `/api/v1/jobs/${id}/frames`,
    postPath: (id) => `/api/v1/jobs/${id}/frames/extract`,
  },
  {
    id: 'frame_selection',
    label: 'Select Representative Frames',
    description: 'Filtering duplicate frames to keep key visual slides.',
    supportsRetry: true,
    getPath: (id) => `/api/v1/jobs/${id}/frames/selection`,
    postPath: (id) => `/api/v1/jobs/${id}/frames/select`,
  },
  {
    id: 'ocr',
    label: 'Run OCR',
    description: 'Extracting on-screen text from selected frames.',
    supportsRetry: true,
    getPath: (id) => `/api/v1/jobs/${id}/ocr`,
    postPath: (id) => `/api/v1/jobs/${id}/ocr`,
  },
  {
    id: 'evidence_chunks',
    label: 'Align Evidence',
    description: 'Combining transcript segments, frames, and OCR into chunks.',
    supportsRetry: true,
    getPath: (id) => `/api/v1/jobs/${id}/evidence/chunks`,
    postPath: (id) => `/api/v1/jobs/${id}/evidence/chunks`,
  },
  {
    id: 'ai_evidence',
    label: 'Prepare AI Evidence',
    description: 'Building Phase 9.1 evidence manifest for handoff generation.',
    supportsRetry: true,
    getPath: (id) => `/api/v1/jobs/${id}/ai-evidence`,
    postPath: (id) => `/api/v1/jobs/${id}/ai-evidence`,
  },
  {
    id: 'claude_handoff',
    label: 'Generate Claude Handoff',
    description: 'Producing lecture_context.md and claude_prompt.md.',
    supportsRetry: false,
    getPath: (id) => `/api/v1/jobs/${id}/claude-handoff/status`,
    postPath: (id) => `/api/v1/jobs/${id}/claude-handoff/generate`,
  },
];

function getStageConfig(stageId: ProcessingStageId): StageEndpointConfig {
  const config = PROCESSING_STAGES.find((stage) => stage.id === stageId);
  if (!config) {
    throw new Error(`Unknown processing stage: ${stageId}`);
  }
  return config;
}

export async function uploadVideo(
  file: File,
  options: UploadVideoOptions = {},
): Promise<VideoUploadResponse> {
  const formData = new FormData();
  formData.append('file', file);

  try {
    const response = await api.post<VideoUploadResponse>('/api/v1/jobs', formData, {
      signal: options.signal,
      onUploadProgress: (event) => {
        if (!options.onProgress || !event.total) return;
        const percent = Math.min(100, Math.round((event.loaded / event.total) * 100));
        options.onProgress(percent);
      },
    });
    return response.data;
  } catch (err) {
    throw toApiRequestError(err);
  }
}

export async function getVideoMetadata(
  videoId: string,
  signal?: AbortSignal,
): Promise<VideoMetadataResponse> {
  try {
    const response = await api.get<VideoMetadataResponse>(
      `/api/v1/jobs/${videoId}/metadata`,
      { signal },
    );
    return response.data;
  } catch (err) {
    throw toApiRequestError(err);
  }
}

/**
 * Fetches the persisted status of a stage, returning null when the backend
 * reports 404 (not yet started / artifact does not exist).
 */
export async function getStageStatus(
  videoId: string,
  stageId: ProcessingStageId,
  signal?: AbortSignal,
): Promise<StageStatusResponse | null> {
  const config = getStageConfig(stageId);

  try {
    const response = await api.get<StageStatusResponse>(config.getPath(videoId), {
      signal,
    });
    return response.data;
  } catch (err) {
    const apiErr = toApiRequestError(err);
    if (apiErr.status === 404) {
      return null;
    }
    throw apiErr;
  }
}

export async function runProcessingStage(
  videoId: string,
  stageId: ProcessingStageId,
  options: { retry?: boolean; signal?: AbortSignal } = {},
): Promise<StageStatusResponse> {
  const config = getStageConfig(stageId);

  try {
    if (stageId === 'claude_handoff') {
      const preflight = await api.get<HandoffPreflightResponse>(
        `/api/v1/jobs/${videoId}/claude-handoff/preflight`,
        { signal: options.signal },
      );

      if (!preflight.data.ready) {
        const blockers = preflight.data.blockers?.filter(Boolean) ?? [];
        throw new ApiRequestError(
          blockers.length > 0
            ? blockers.join(' ')
            : 'Claude handoff preflight checks reported missing evidence.',
          422,
          'PreflightBlocked',
        );
      }

      const response = await api.post<HandoffStatusResponse>(
        config.postPath(videoId),
        undefined,
        { signal: options.signal },
      );
      return response.data;
    }

    const params =
      options.retry && config.supportsRetry ? { retry: true } : undefined;
    const response = await api.post<StageStatusResponse>(
      config.postPath(videoId),
      undefined,
      { params, signal: options.signal },
    );
    return response.data;
  } catch (err) {
    throw toApiRequestError(err);
  }
}

export async function getHandoffStatus(
  videoId: string,
  signal?: AbortSignal,
): Promise<HandoffStatusResponse> {
  try {
    const response = await api.get<HandoffStatusResponse>(
      `/api/v1/jobs/${videoId}/claude-handoff/status`,
      { signal },
    );
    return response.data;
  } catch (err) {
    throw toApiRequestError(err);
  }
}

export async function getHandoffContext(
  videoId: string,
  signal?: AbortSignal,
): Promise<string> {
  try {
    const response = await api.get<string>(
      `/api/v1/jobs/${videoId}/claude-handoff/context`,
      { responseType: 'text', signal },
    );
    return response.data;
  } catch (err) {
    throw toApiRequestError(err);
  }
}

export async function getHandoffPrompt(
  videoId: string,
  signal?: AbortSignal,
): Promise<string> {
  try {
    const response = await api.get<string>(
      `/api/v1/jobs/${videoId}/claude-handoff/prompt`,
      { responseType: 'text', signal },
    );
    return response.data;
  } catch (err) {
    throw toApiRequestError(err);
  }
}
