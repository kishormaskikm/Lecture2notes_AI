import { useEffect, useRef, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import {
  AlertCircle,
  ArrowLeft,
  Check,
  Copy,
  Download,
  FileText,
  Loader2,
} from 'lucide-react';
import { Button } from '@/components/ui/button';
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from '@/components/ui/card';
import { useArtifacts } from '@/hooks/useArtifacts';

export function ResultsPage() {
  const { videoId } = useParams<{ videoId: string }>();
  const {
    filename,
    handoffStatus,
    promptContent,
    isLoading,
    error,
    isNotReady,
    isDownloadingContext,
    downloadError,
    downloadContext,
  } = useArtifacts(videoId);

  const [copyState, setCopyState] = useState<'idle' | 'copied' | 'error'>('idle');
  const [copyError, setCopyError] = useState<string | null>(null);
  const copyTimerRef = useRef<number | null>(null);

  useEffect(() => {
    return () => {
      if (copyTimerRef.current !== null) {
        window.clearTimeout(copyTimerRef.current);
      }
    };
  }, []);

  async function handleCopyPrompt() {
    if (!promptContent) return;

    if (copyTimerRef.current !== null) {
      window.clearTimeout(copyTimerRef.current);
    }

    try {
      await navigator.clipboard.writeText(promptContent);
      setCopyState('copied');
      setCopyError(null);
      copyTimerRef.current = window.setTimeout(() => {
        setCopyState('idle');
      }, 2500);
    } catch {
      setCopyState('error');
      setCopyError(
        'Could not access the clipboard. You can select the prompt text below and copy it manually.',
      );
    }
  }

  if (isLoading) {
    return (
      <Card>
        <CardContent className="flex items-center justify-center gap-3 py-12 text-sm text-muted-foreground">
          <Loader2 className="h-5 w-5 animate-spin" aria-hidden="true" />
          <span>Loading handoff results...</span>
        </CardContent>
      </Card>
    );
  }

  if (error) {
    return (
      <div className="space-y-6">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">
            Handoff Results
          </h1>
          <p className="mt-1 truncate text-sm text-muted-foreground">
            {filename ? filename : `Job ID: ${videoId ?? 'Unknown'}`}
          </p>
        </div>

        <Card>
          <CardContent className="space-y-4 pt-6">
            <div
              role="alert"
              className="flex items-start gap-2.5 rounded-lg border border-destructive/30 bg-destructive/10 px-4 py-3 text-sm text-destructive"
            >
              <AlertCircle
                className="mt-0.5 h-4 w-4 shrink-0"
                aria-hidden="true"
              />
              <span>{error}</span>
            </div>

            <div className="flex flex-wrap items-center gap-3">
              {isNotReady && videoId && (
                <Link
                  to={`/process/${videoId}`}
                  className="inline-flex h-9 items-center justify-center rounded-md bg-primary px-4 text-sm font-medium text-primary-foreground hover:bg-primary/90"
                >
                  Return to Processing
                </Link>
              )}
              <Link
                to="/"
                className="inline-flex h-9 items-center justify-center gap-1.5 rounded-md border border-input bg-background px-4 text-sm font-medium hover:bg-accent"
              >
                <ArrowLeft className="h-4 w-4" aria-hidden="true" />
                Upload Another Video
              </Link>
            </div>
          </CardContent>
        </Card>
      </div>
    );
  }

  const wordCount = handoffStatus?.context_metrics?.word_count;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0">
          <h1 className="text-2xl font-semibold tracking-tight">
            Handoff Results
          </h1>
          <p className="mt-1 truncate text-sm text-muted-foreground">
            {filename ? filename : `Job ID: ${videoId ?? 'Unknown'}`}
          </p>
        </div>

        <Link
          to="/"
          className="inline-flex h-9 items-center justify-center gap-1.5 rounded-md border border-input bg-background px-3.5 text-sm font-medium shadow-xs hover:bg-accent hover:text-accent-foreground"
        >
          <ArrowLeft className="h-4 w-4" aria-hidden="true" />
          Upload Another Video
        </Link>
      </div>

      {/* Deliverable A: context.md */}
      <Card>
        <CardHeader>
          <CardTitle>1. Download Context</CardTitle>
          <CardDescription>
            Structured lecture context generated for your Claude session.
          </CardDescription>
        </CardHeader>

        <CardContent className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-4 rounded-lg border border-border bg-muted/30 p-4">
            <div className="flex items-center gap-3">
              <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-md border border-border bg-background">
                <FileText
                  className="h-5 w-5 text-muted-foreground"
                  aria-hidden="true"
                />
              </div>
              <div>
                <p className="text-sm font-medium">context.md</p>
                <p className="text-xs text-muted-foreground">
                  {typeof wordCount === 'number'
                    ? `${wordCount.toLocaleString()} words · Markdown`
                    : 'Markdown document'}
                </p>
              </div>
            </div>

            <Button
              type="button"
              onClick={downloadContext}
              disabled={isDownloadingContext}
            >
              {isDownloadingContext ? (
                <>
                  <Loader2
                    className="h-4 w-4 animate-spin"
                    aria-hidden="true"
                  />
                  Downloading...
                </>
              ) : (
                <>
                  <Download className="h-4 w-4" aria-hidden="true" />
                  Download context.md
                </>
              )}
            </Button>
          </div>

          {downloadError && (
            <div
              role="alert"
              className="flex items-start gap-2.5 rounded-lg border border-destructive/30 bg-destructive/10 px-4 py-3 text-sm text-destructive"
            >
              <AlertCircle
                className="mt-0.5 h-4 w-4 shrink-0"
                aria-hidden="true"
              />
              <span>{downloadError}</span>
            </div>
          )}
        </CardContent>
      </Card>

      {/* Deliverable B: prompt.md */}
      <Card>
        <CardHeader className="flex flex-row flex-wrap items-start justify-between gap-4 space-y-0">
          <div className="space-y-1.5">
            <CardTitle>2. Copy Prompt (prompt.md)</CardTitle>
            <CardDescription>
              Paste this prompt into Claude alongside your downloaded{' '}
              <code>context.md</code> file.
            </CardDescription>
          </div>

          <Button
            type="button"
            onClick={handleCopyPrompt}
            disabled={!promptContent}
            variant={copyState === 'copied' ? 'secondary' : 'default'}
          >
            {copyState === 'copied' ? (
              <>
                <Check
                  className="h-4 w-4 text-emerald-600 dark:text-emerald-400"
                  aria-hidden="true"
                />
                Copied Prompt
              </>
            ) : (
              <>
                <Copy className="h-4 w-4" aria-hidden="true" />
                Copy Prompt
              </>
            )}
          </Button>
        </CardHeader>

        <CardContent className="space-y-3">
          {copyError && (
            <div
              role="alert"
              className="flex items-start gap-2.5 rounded-lg border border-destructive/30 bg-destructive/10 px-4 py-3 text-sm text-destructive"
            >
              <AlertCircle
                className="mt-0.5 h-4 w-4 shrink-0"
                aria-hidden="true"
              />
              <span>{copyError}</span>
            </div>
          )}

          <textarea
            readOnly
            value={promptContent}
            rows={18}
            aria-label="Generated prompt.md content"
            className="w-full resize-y rounded-lg border border-border bg-muted/20 p-4 font-mono text-xs leading-relaxed text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          />
        </CardContent>
      </Card>
    </div>
  );
}
