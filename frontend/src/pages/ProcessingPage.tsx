import { useEffect } from 'react';
import { Link, useLocation, useNavigate, useParams } from 'react-router-dom';
import {
  AlertCircle,
  AlertTriangle,
  CheckCircle2,
  Circle,
  Loader2,
  RotateCcw,
  XCircle,
} from 'lucide-react';
import { Button } from '@/components/ui/button';
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from '@/components/ui/card';
import { useJobStatus, type OverallJobStatus } from '@/hooks/useJobStatus';
import { cn } from '@/lib/utils';
import type { StageState, VideoUploadResponse } from '@/types/job';

interface ProcessingLocationState {
  upload?: VideoUploadResponse;
}

const OVERALL_STATUS_LABELS: Record<OverallJobStatus, string> = {
  loading: 'Checking Status',
  running: 'Processing',
  completed: 'Completed',
  failed: 'Failed',
  interrupted: 'Interrupted',
  not_found: 'Not Found',
};

const OVERALL_STATUS_CLASSES: Record<OverallJobStatus, string> = {
  loading: 'bg-muted text-muted-foreground',
  running:
    'bg-blue-50 text-blue-700 border-blue-200 dark:bg-blue-950/60 dark:text-blue-300 dark:border-blue-800/60',
  completed:
    'bg-emerald-50 text-emerald-700 border-emerald-200 dark:bg-emerald-950/60 dark:text-emerald-300 dark:border-emerald-800/60',
  failed: 'bg-destructive/10 text-destructive border-destructive/30',
  interrupted:
    'bg-amber-50 text-amber-700 border-amber-200 dark:bg-amber-950/60 dark:text-amber-300 dark:border-amber-800/60',
  not_found: 'bg-destructive/10 text-destructive border-destructive/30',
};

function StageIcon({ state }: { state: StageState }) {
  switch (state) {
    case 'completed':
      return (
        <CheckCircle2
          className="h-5 w-5 text-emerald-600 dark:text-emerald-400"
          aria-hidden="true"
        />
      );
    case 'running':
      return (
        <Loader2
          className="h-5 w-5 animate-spin text-blue-600 dark:text-blue-400"
          aria-hidden="true"
        />
      );
    case 'failed':
      return (
        <XCircle className="h-5 w-5 text-destructive" aria-hidden="true" />
      );
    case 'interrupted':
      return (
        <AlertTriangle
          className="h-5 w-5 text-amber-600 dark:text-amber-400"
          aria-hidden="true"
        />
      );
    default:
      return (
        <Circle
          className="h-5 w-5 text-muted-foreground/50"
          aria-hidden="true"
        />
      );
  }
}

export function ProcessingPage() {
  const { videoId } = useParams<{ videoId: string }>();
  const location = useLocation();
  const navigate = useNavigate();
  const state = location.state as ProcessingLocationState | null;

  const { filename, stages, overallStatus, globalError, retryStage, refreshStatus } =
    useJobStatus(videoId, state?.upload?.filename);

  useEffect(() => {
    if (overallStatus === 'completed' && videoId) {
      navigate(`/results/${videoId}`, { replace: true });
    }
  }, [overallStatus, videoId, navigate]);

  const canRetry =
    overallStatus === 'failed' || overallStatus === 'interrupted';

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0">
          <h1 className="text-2xl font-semibold tracking-tight">
            Processing Lecture
          </h1>
          <p className="mt-1 truncate text-sm text-muted-foreground">
            {filename ? filename : `Job ID: ${videoId ?? 'Unknown'}`}
          </p>
        </div>

        <span
          className={cn(
            'inline-flex items-center rounded-full border px-3 py-1 text-xs font-medium',
            OVERALL_STATUS_CLASSES[overallStatus],
          )}
        >
          {OVERALL_STATUS_LABELS[overallStatus]}
        </span>
      </div>

      <Card>
        <CardHeader>
          <CardTitle>Pipeline Stages</CardTitle>
          <CardDescription>
            Running local evidence extraction and generating the Claude handoff.
          </CardDescription>
        </CardHeader>

        <CardContent className="space-y-6">
          <ol className="space-y-0">
            {stages.map((stage, index) => {
              const isLast = index === stages.length - 1;
              return (
                <li key={stage.id} className="relative flex gap-4 pb-6 last:pb-0">
                  {!isLast && (
                    <span
                      className={cn(
                        'absolute left-2.5 top-6 h-[calc(100%-1.5rem)] w-px',
                        stage.state === 'completed'
                          ? 'bg-emerald-300 dark:bg-emerald-800'
                          : 'bg-border',
                      )}
                      aria-hidden="true"
                    />
                  )}

                  <div className="relative z-10 mt-0.5 shrink-0 bg-card">
                    <StageIcon state={stage.state} />
                  </div>

                  <div className="min-w-0 flex-1 space-y-1">
                    <div className="flex items-center justify-between gap-2">
                      <div className="flex items-center gap-2">
                        <p
                          className={cn(
                            'text-sm font-medium',
                            stage.state === 'pending' && 'text-muted-foreground',
                          )}
                        >
                          {stage.label}
                        </p>
                        {stage.state === 'completed' && (
                          <span className="rounded bg-emerald-50 px-1.5 py-0.5 text-[11px] font-medium text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300">
                            Completed
                          </span>
                        )}
                        {stage.state === 'running' && (
                          <span className="rounded bg-blue-50 px-1.5 py-0.5 text-[11px] font-medium text-blue-700 dark:bg-blue-950/60 dark:text-blue-300">
                            {stage.backendStatus
                              ? `In progress (${stage.backendStatus})`
                              : 'In progress'}
                          </span>
                        )}
                      </div>
                      {stage.detail && (
                        <span className="text-xs text-muted-foreground">
                          {stage.detail}
                        </span>
                      )}
                    </div>

                    <p className="text-xs text-muted-foreground">
                      {stage.description}
                    </p>

                    {stage.warnings.length > 0 && (
                      <div className="mt-1.5 rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800 dark:border-amber-800/60 dark:bg-amber-950/50 dark:text-amber-300">
                        {stage.warnings.join(' ')}
                      </div>
                    )}

                    {stage.error && (
                      <p className="mt-1 text-xs font-medium text-destructive">
                        {stage.error}
                      </p>
                    )}
                  </div>
                </li>
              );
            })}
          </ol>

          {globalError && (
            <div
              role="alert"
              className="flex items-start gap-2.5 rounded-lg border border-destructive/30 bg-destructive/10 px-4 py-3 text-sm text-destructive"
            >
              <AlertCircle
                className="mt-0.5 h-4 w-4 shrink-0"
                aria-hidden="true"
              />
              <span>{globalError}</span>
            </div>
          )}

          <div className="flex flex-wrap items-center justify-between gap-3 pt-2">
            <Link
              to="/"
              className="text-sm text-muted-foreground hover:text-foreground underline-offset-4 hover:underline"
            >
              Upload another video
            </Link>

            <div className="flex items-center gap-2">
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={refreshStatus}
              >
                <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
                Refresh Status
              </Button>

              {canRetry && (
                <Button type="button" onClick={() => retryStage()}>
                  <RotateCcw className="h-4 w-4" aria-hidden="true" />
                  Retry Failed Stage
                </Button>
              )}
            </div>
          </div>
        </CardContent>
      </Card>
    </div>
  );
}
