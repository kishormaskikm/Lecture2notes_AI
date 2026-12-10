import { useCallback, useEffect, useState } from 'react';
import {
  getHandoffContext,
  getHandoffPrompt,
  getHandoffStatus,
  getVideoMetadata,
} from '@/services/lectureService';
import {
  ApiRequestError,
  type HandoffStatusResponse,
} from '@/types/job';

export function useArtifacts(videoId: string | undefined) {
  const [filename, setFilename] = useState<string | null>(null);
  const [handoffStatus, setHandoffStatus] =
    useState<HandoffStatusResponse | null>(null);
  const [promptContent, setPromptContent] = useState<string>('');
  const [isLoading, setIsLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);
  const [isNotReady, setIsNotReady] = useState<boolean>(false);

  const [isDownloadingContext, setIsDownloadingContext] = useState(false);
  const [downloadError, setDownloadError] = useState<string | null>(null);

  useEffect(() => {
    if (!videoId) {
      setIsLoading(false);
      setError('Missing video ID in route.');
      return;
    }

    const controller = new AbortController();
    const { signal } = controller;

    async function load() {
      setIsLoading(true);
      setError(null);
      setIsNotReady(false);

      try {
        const [statusRes, metadataRes] = await Promise.allSettled([
          getHandoffStatus(videoId!, signal),
          getVideoMetadata(videoId!, signal),
        ]);

        if (signal.aborted) return;

        if (metadataRes.status === 'fulfilled') {
          const resolvedName =
            metadataRes.value.filename ?? metadataRes.value.original_filename;
          if (resolvedName) {
            setFilename(resolvedName);
          }
        }

        if (statusRes.status === 'rejected') {
          const err = statusRes.reason;
          if (err instanceof ApiRequestError && err.status === 404) {
            setIsNotReady(true);
            setError(
              err.message ||
                'Handoff artifacts have not been generated for this video yet.',
            );
          } else {
            setError(
              err instanceof ApiRequestError
                ? err.message
                : 'Failed to load handoff status.',
            );
          }
          return;
        }

        const statusData = statusRes.value;
        setHandoffStatus(statusData);

        if (
          statusData.status?.toLowerCase() !== 'completed' ||
          statusData.artifact_available === false
        ) {
          setIsNotReady(true);
          setError(
            statusData.last_error ||
              statusData.error ||
              `Handoff is not ready (status: ${statusData.status ?? 'unknown'}).`,
          );
          return;
        }

        const promptText = await getHandoffPrompt(videoId!, signal);
        if (signal.aborted) return;

        setPromptContent(promptText);
      } catch (err) {
        if (signal.aborted) return;
        setError(
          err instanceof ApiRequestError
            ? err.message
            : 'Failed to load handoff results.',
        );
      } finally {
        if (!signal.aborted) {
          setIsLoading(false);
        }
      }
    }

    void load();

    return () => {
      controller.abort();
    };
  }, [videoId]);

  const downloadContext = useCallback(async () => {
    if (!videoId || isDownloadingContext) return;

    setIsDownloadingContext(true);
    setDownloadError(null);

    try {
      const markdown = await getHandoffContext(videoId);
      const blob = new Blob([markdown], {
        type: 'text/markdown;charset=utf-8',
      });
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = 'context.md';
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(url);
    } catch (err) {
      setDownloadError(
        err instanceof ApiRequestError
          ? err.message
          : 'Failed to download context.md.',
      );
    } finally {
      setIsDownloadingContext(false);
    }
  }, [videoId, isDownloadingContext]);

  return {
    filename,
    handoffStatus,
    promptContent,
    isLoading,
    error,
    isNotReady,
    isDownloadingContext,
    downloadError,
    downloadContext,
  };
}
