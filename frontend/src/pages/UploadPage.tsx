import { useRef, useState, type ChangeEvent, type DragEvent } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  AlertCircle,
  FileVideo,
  Loader2,
  UploadCloud,
  X,
} from 'lucide-react';
import { Button } from '@/components/ui/button';
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from '@/components/ui/card';
import { cn } from '@/lib/utils';
import { uploadVideo } from '@/services/lectureService';
import { ApiRequestError } from '@/types/job';
import { formatFileSize } from '@/utils/format';
import {
  VIDEO_ACCEPT_ATTRIBUTE,
  validateVideoFile,
} from '@/utils/validation';

export function UploadPage() {
  const navigate = useNavigate();
  const fileInputRef = useRef<HTMLInputElement>(null);

  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [isDragging, setIsDragging] = useState(false);
  const [isUploading, setIsUploading] = useState(false);
  const [uploadProgress, setUploadProgress] = useState(0);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  function handleFileSelection(file: File | undefined) {
    if (!file || isUploading) return;

    const validationError = validateVideoFile(file);
    if (validationError) {
      setSelectedFile(null);
      setErrorMessage(validationError);
      setUploadProgress(0);
      return;
    }

    setSelectedFile(file);
    setErrorMessage(null);
    setUploadProgress(0);
  }

  function handleInputChange(event: ChangeEvent<HTMLInputElement>) {
    handleFileSelection(event.target.files?.[0]);
    // Reset input value so re-selecting the same file still triggers onChange.
    event.target.value = '';
  }

  function handleDragOver(event: DragEvent<HTMLDivElement>) {
    event.preventDefault();
    if (!isUploading) {
      setIsDragging(true);
    }
  }

  function handleDragLeave(event: DragEvent<HTMLDivElement>) {
    event.preventDefault();
    setIsDragging(false);
  }

  function handleDrop(event: DragEvent<HTMLDivElement>) {
    event.preventDefault();
    setIsDragging(false);
    if (isUploading) return;
    handleFileSelection(event.dataTransfer.files?.[0]);
  }

  function handleClearFile() {
    if (isUploading) return;
    setSelectedFile(null);
    setErrorMessage(null);
    setUploadProgress(0);
  }

  async function handleUpload() {
    if (!selectedFile || isUploading) return;

    setIsUploading(true);
    setErrorMessage(null);
    setUploadProgress(0);

    try {
      const result = await uploadVideo(selectedFile, {
        onProgress: (percent) => setUploadProgress(percent),
      });

      navigate(`/process/${result.video_id}`, {
        state: { upload: result },
      });
    } catch (err) {
      const message =
        err instanceof ApiRequestError
          ? err.message
          : 'Upload failed. Please try again.';
      setErrorMessage(message);
      setIsUploading(false);
    }
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">
          Upload Lecture Video
        </h1>
        <p className="mt-1 text-sm text-muted-foreground">
          Select a local lecture recording to upload and prepare for processing.
        </p>
      </div>

      <Card>
        <CardHeader>
          <CardTitle>Video File</CardTitle>
          <CardDescription>
            Supported containers: MP4, M4V, MOV, 3GP, MKV, WebM, AVI, WMV, FLV,
            and MPEG (up to 2 GiB).
          </CardDescription>
        </CardHeader>

        <CardContent className="space-y-5">
          <input
            ref={fileInputRef}
            type="file"
            accept={VIDEO_ACCEPT_ATTRIBUTE}
            onChange={handleInputChange}
            className="sr-only"
            aria-label="Choose lecture video file"
            disabled={isUploading}
          />

          <div
            onDragOver={handleDragOver}
            onDragLeave={handleDragLeave}
            onDrop={handleDrop}
            className={cn(
              'flex flex-col items-center justify-center rounded-lg border-2 border-dashed px-6 py-10 text-center transition-colors',
              isDragging
                ? 'border-primary bg-primary/5'
                : 'border-border bg-muted/20',
              isUploading && 'pointer-events-none opacity-60',
            )}
          >
            <div className="mb-3 flex h-12 w-12 items-center justify-center rounded-full bg-muted">
              <UploadCloud
                className="h-6 w-6 text-muted-foreground"
                aria-hidden="true"
              />
            </div>

            <p className="text-sm font-medium">
              Drag and drop your lecture video here
            </p>
            <p className="mt-1 text-xs text-muted-foreground">
              or browse from your computer
            </p>

            <Button
              type="button"
              variant="outline"
              size="sm"
              className="mt-4"
              onClick={() => fileInputRef.current?.click()}
              disabled={isUploading}
            >
              Browse Files
            </Button>
          </div>

          {selectedFile && (
            <div className="rounded-lg border border-border bg-muted/30 p-4">
              <div className="flex items-start justify-between gap-3">
                <div className="flex min-w-0 items-center gap-3">
                  <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-md bg-background border border-border">
                    <FileVideo
                      className="h-5 w-5 text-muted-foreground"
                      aria-hidden="true"
                    />
                  </div>
                  <div className="min-w-0">
                    <p className="truncate text-sm font-medium">
                      {selectedFile.name}
                    </p>
                    <p className="text-xs text-muted-foreground">
                      {formatFileSize(selectedFile.size)}
                    </p>
                  </div>
                </div>

                {!isUploading && (
                  <button
                    type="button"
                    onClick={handleClearFile}
                    className="rounded-md p-1 text-muted-foreground hover:bg-accent hover:text-foreground"
                    aria-label="Remove selected file"
                  >
                    <X className="h-4 w-4" aria-hidden="true" />
                  </button>
                )}
              </div>

              {isUploading && (
                <div className="mt-4 space-y-1.5">
                  <div className="flex items-center justify-between text-xs text-muted-foreground">
                    <span>Uploading video...</span>
                    <span>{uploadProgress}%</span>
                  </div>
                  <div
                    className="h-2 w-full overflow-hidden rounded-full bg-secondary"
                    role="progressbar"
                    aria-valuenow={uploadProgress}
                    aria-valuemin={0}
                    aria-valuemax={100}
                    aria-label="Upload progress"
                  >
                    <div
                      className="h-full bg-primary transition-all duration-150"
                      style={{ width: `${uploadProgress}%` }}
                    />
                  </div>
                </div>
              )}
            </div>
          )}

          {errorMessage && (
            <div
              role="alert"
              className="flex items-start gap-2.5 rounded-lg border border-destructive/30 bg-destructive/10 px-4 py-3 text-sm text-destructive"
            >
              <AlertCircle
                className="mt-0.5 h-4 w-4 shrink-0"
                aria-hidden="true"
              />
              <span>{errorMessage}</span>
            </div>
          )}

          <div className="flex justify-end">
            <Button
              type="button"
              onClick={handleUpload}
              disabled={!selectedFile || isUploading}
            >
              {isUploading ? (
                <>
                  <Loader2
                    className="h-4 w-4 animate-spin"
                    aria-hidden="true"
                  />
                  Uploading ({uploadProgress}%)
                </>
              ) : (
                'Upload Video'
              )}
            </Button>
          </div>
        </CardContent>
      </Card>
    </div>
  );
}
