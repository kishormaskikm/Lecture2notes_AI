export const MAX_UPLOAD_SIZE_BYTES = 2 * 1024 * 1024 * 1024; // 2 GiB default backend limit

export const SUPPORTED_VIDEO_EXTENSIONS = [
  '.mp4',
  '.m4v',
  '.mov',
  '.3gp',
  '.3g2',
  '.mkv',
  '.webm',
  '.avi',
  '.wmv',
  '.asf',
  '.flv',
  '.mpg',
  '.mpeg',
  '.ts',
  '.m2ts',
  '.mts',
] as const;

export const VIDEO_ACCEPT_ATTRIBUTE = SUPPORTED_VIDEO_EXTENSIONS.join(',');

export function validateVideoFile(file: File): string | null {
  if (file.size === 0) {
    return 'The selected file is empty.';
  }

  if (file.size > MAX_UPLOAD_SIZE_BYTES) {
    return 'File exceeds the 2 GiB maximum upload size.';
  }

  const lowerName = file.name.toLowerCase();
  const hasSupportedExtension = SUPPORTED_VIDEO_EXTENSIONS.some((ext) =>
    lowerName.endsWith(ext),
  );

  if (!hasSupportedExtension) {
    return 'Unsupported video format. Supported formats include MP4, MOV, MKV, WebM, AVI, M4V, 3GP, WMV, FLV, and MPEG.';
  }

  return null;
}
