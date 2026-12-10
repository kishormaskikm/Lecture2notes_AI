import { useCallback, useEffect, useRef, useState } from 'react';
import {
  PROCESSING_STAGES,
  getStageStatus,
  getVideoMetadata,
  runProcessingStage,
} from '@/services/lectureService';
import {
  ApiRequestError,
  type ProcessingStageId,
  type StageProgress,
  type StageState,
  type StageStatusResponse,
} from '@/types/job';

export type OverallJobStatus =
  | 'loading'
  | 'running'
  | 'completed'
  | 'failed'
  | 'interrupted'
  | 'not_found';

function createInitialStages(): StageProgress[] {
  return PROCESSING_STAGES.map((stage) => ({
    id: stage.id,
    label: stage.label,
    description: stage.description,
    state: 'pending',
    backendStatus: null,
    detail: null,
    error: null,
    warnings: [],
  }));
}

function mapBackendStatus(status?: string): StageState {
  switch (status?.toLowerCase()) {
    case 'completed':
    case 'complete':
    case 'success':
    case 'succeeded':
    case 'done':
    case 'finished':
    case 'ok':
    case 'available':
    case 'generated':
    case 'extracted':
    case 'transcribed':
    case 'selected':
    case 'aligned':
    case 'prepared':
    case 'ready':
      return 'completed';
    case 'processing':
    case 'running':
    case 'in_progress':
    case 'queued':
    case 'started':
      return 'running';
    case 'interrupted':
    case 'cancelled':
      return 'interrupted';
    case 'failed':
    case 'error':
    case 'partial':
      return 'failed';
    default:
      return 'pending';
  }
}

function extractStageDetail(
  stageId: ProcessingStageId,
  data: StageStatusResponse,
): string | null {
  if (stageId === 'transcription' && typeof data.segment_count === 'number') {
    return `${data.segment_count} transcript segments`;
  }
  if (stageId === 'frames' && typeof data.frame_count === 'number') {
    return `${data.frame_count} frames extracted`;
  }
  if (
    stageId === 'frame_selection' &&
    typeof data.selected_count === 'number'
  ) {
    return `${data.selected_count} representative frames selected`;
  }
  if (
    (stageId === 'evidence_chunks' || stageId === 'ai_evidence') &&
    typeof data.total_chunks === 'number'
  ) {
    return `${data.total_chunks} evidence chunks`;
  }
  return null;
}

function toStageProgress(
  base: StageProgress,
  data: StageStatusResponse | null,
  assumeCompletedOnSuccess = false,
): StageProgress {
  if (!data) {
    return {
      ...base,
      state: 'pending',
      backendStatus: null,
      detail: null,
      error: null,
      warnings: [],
    };
  }

  let state = mapBackendStatus(data.status);
  if (data.error && state !== 'interrupted') {
    state = 'failed';
  } else if (assumeCompletedOnSuccess && state === 'pending') {
    state = 'completed';
  }

  return {
    ...base,
    state,
    backendStatus: data.status ?? null,
    detail: extractStageDetail(base.id, data),
    error: data.error ?? null,
    warnings: data.warnings ?? [],
  };
}

export function useJobStatus(
  videoId: string | undefined,
  initialFilename?: string,
) {
  const [filename, setFilename] = useState<string | null>(
    initialFilename ?? null,
  );
  const [stages, setStages] = useState<StageProgress[]>(createInitialStages);
  const [overallStatus, setOverallStatus] =
    useState<OverallJobStatus>('loading');
  const [globalError, setGlobalError] = useState<string | null>(null);

  const abortRef = useRef<AbortController | null>(null);
  const pollTimerRef = useRef<number | null>(null);
  const syncAndRunRef = useRef<
    ((id: string, retryStageId?: ProcessingStageId) => Promise<void>) | null
  >(null);

  const clearPollTimer = useCallback(() => {
    if (pollTimerRef.current !== null) {
      window.clearTimeout(pollTimerRef.current);
      pollTimerRef.current = null;
    }
  }, []);

  const updateSingleStage = useCallback(
    (
      stageId: ProcessingStageId,
      updater: (prev: StageProgress) => StageProgress,
    ) => {
      setStages((prev) =>
        prev.map((stage) => (stage.id === stageId ? updater(stage) : stage)),
      );
    },
    [],
  );

  const schedulePoll = useCallback(
    (id: string) => {
      clearPollTimer();
      pollTimerRef.current = window.setTimeout(() => {
        void syncAndRunRef.current?.(id);
      }, 3000);
    },
    [clearPollTimer],
  );

  const runFromStages = useCallback(
    async (
      id: string,
      currentStages: StageProgress[],
      signal: AbortSignal,
      retryStageId?: ProcessingStageId,
    ) => {
      for (const stage of currentStages) {
        if (signal.aborted) return;

        if (stage.state === 'completed' && stage.id !== retryStageId) {
          continue;
        }

        if (
          (stage.state === 'failed' || stage.state === 'interrupted') &&
          stage.id !== retryStageId
        ) {
          setOverallStatus(
            stage.state === 'interrupted' ? 'interrupted' : 'failed',
          );
          setGlobalError(stage.error);
          return;
        }

        setOverallStatus('running');
        setGlobalError(null);
        updateSingleStage(stage.id, (prev) => ({
          ...prev,
          state: 'running',
          error: null,
        }));

        try {
          const result = await runProcessingStage(id, stage.id, {
            retry: stage.id === retryStageId,
            signal,
          });
          if (signal.aborted) return;

          const updated = toStageProgress(stage, result, true);
          updateSingleStage(stage.id, () => updated);

          if (updated.state === 'failed' || updated.state === 'interrupted') {
            setOverallStatus(
              updated.state === 'interrupted' ? 'interrupted' : 'failed',
            );
            setGlobalError(
              updated.error ||
                `${stage.label} did not complete (${updated.backendStatus ?? 'failed'}).`,
            );
            return;
          }
        } catch (err) {
          if (signal.aborted) return;

          if (err instanceof ApiRequestError && err.status === 409) {
            // Check the real backend status instead of blindly polling 409 forever.
            try {
              const latest = await getStageStatus(id, stage.id, signal);
              if (signal.aborted) return;

              const updated = toStageProgress(stage, latest);
              updateSingleStage(stage.id, () => updated);

              if (updated.state === 'completed') {
                continue;
              }
              if (updated.state === 'running') {
                setOverallStatus('running');
                schedulePoll(id);
                return;
              }
              if (
                updated.state === 'failed' ||
                updated.state === 'interrupted'
              ) {
                setOverallStatus(
                  updated.state === 'interrupted' ? 'interrupted' : 'failed',
                );
                setGlobalError(updated.error || err.message);
                return;
              }
            } catch {
              // Fall through to showing the 409 error message below.
            }
          }

          const message =
            err instanceof ApiRequestError
              ? err.message
              : `${stage.label} failed.`;
          updateSingleStage(stage.id, (prev) => ({
            ...prev,
            state: 'failed',
            error: message,
          }));
          setOverallStatus('failed');
          setGlobalError(message);
          return;
        }
      }

      if (!signal.aborted) {
        setOverallStatus('completed');
      }
    },
    [schedulePoll, updateSingleStage],
  );

  const syncAndRun = useCallback(
    async (id: string, retryStageId?: ProcessingStageId) => {
      abortRef.current?.abort();
      clearPollTimer();

      const controller = new AbortController();
      abortRef.current = controller;
      const { signal } = controller;

      setOverallStatus('loading');
      setGlobalError(null);

      try {
        const metadata = await getVideoMetadata(id, signal);
        if (signal.aborted) return;

        const resolvedName = metadata.filename ?? metadata.original_filename;
        if (resolvedName) {
          setFilename((prev) => prev ?? resolvedName);
        }

        const statuses = await Promise.all(
          PROCESSING_STAGES.map((stage) =>
            getStageStatus(id, stage.id, signal),
          ),
        );
        if (signal.aborted) return;

        const baseStages = createInitialStages();
        const hydrated = baseStages.map((base, idx) =>
          toStageProgress(base, statuses[idx]),
        );
        setStages(hydrated);

        if (retryStageId) {
          await runFromStages(id, hydrated, signal, retryStageId);
          return;
        }

        const runningStage = hydrated.find((s) => s.state === 'running');
        if (runningStage) {
          setOverallStatus('running');
          schedulePoll(id);
          return;
        }

        const failedOrInterrupted = hydrated.find(
          (s) => s.state === 'failed' || s.state === 'interrupted',
        );
        if (failedOrInterrupted) {
          setOverallStatus(
            failedOrInterrupted.state === 'interrupted'
              ? 'interrupted'
              : 'failed',
          );
          setGlobalError(failedOrInterrupted.error);
          return;
        }

        if (hydrated.every((s) => s.state === 'completed')) {
          setOverallStatus('completed');
          return;
        }

        await runFromStages(id, hydrated, signal);
      } catch (err) {
        if (signal.aborted) return;

        if (err instanceof ApiRequestError && err.status === 404) {
          setOverallStatus('not_found');
          setGlobalError(err.message || 'Video job was not found.');
          return;
        }

        setOverallStatus('failed');
        setGlobalError(
          err instanceof ApiRequestError
            ? err.message
            : 'Unable to load processing status.',
        );
      }
    },
    [clearPollTimer, runFromStages, schedulePoll],
  );

  syncAndRunRef.current = syncAndRun;

  useEffect(() => {
    if (!videoId) {
      setOverallStatus('not_found');
      setGlobalError('Missing video ID in route.');
      return;
    }

    // Defer by one tick so React StrictMode's immediate dev unmount cancels
    // the first mount before firing duplicate POST requests to the backend.
    const startTimer = window.setTimeout(() => {
      void syncAndRun(videoId);
    }, 0);

    return () => {
      window.clearTimeout(startTimer);
      abortRef.current?.abort();
      clearPollTimer();
    };
  }, [videoId, syncAndRun, clearPollTimer]);

  const retryStage = useCallback(
    (stageId?: ProcessingStageId) => {
      if (!videoId) return;
      const target =
        stageId ??
        stages.find((s) => s.state === 'failed' || s.state === 'interrupted')
          ?.id;
      void syncAndRun(videoId, target);
    },
    [videoId, stages, syncAndRun],
  );

  const refreshStatus = useCallback(() => {
    if (!videoId) return;
    void syncAndRun(videoId);
  }, [videoId, syncAndRun]);

  return {
    filename,
    stages,
    overallStatus,
    globalError,
    retryStage,
    refreshStatus,
  };
}
