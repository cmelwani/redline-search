import { ApiError } from '../api';

interface Props {
  error: unknown;
  onReload?: () => void;
  onDismiss?: () => void;
}

/** Shows the API's own error message; a version conflict gets a Reload button. */
export default function ErrorBanner({ error, onReload, onDismiss }: Props) {
  const apiError = error instanceof ApiError ? error : null;
  const conflict = apiError?.errorCode === 'VERSION_CONFLICT';
  const current = apiError?.details?.currentVersion;

  const message = conflict
    ? `This contract changed since you opened it${
        typeof current === 'number' ? ` (it is now at version ${current})` : ''
      }. Reload to see the latest, then make your edit again.`
    : errorMessage(error);

  return (
    <div className="banner" role="alert">
      <span>{message}</span>
      <span className="banner-actions">
        {conflict && onReload && (
          <button type="button" className="primary small" onClick={onReload}>
            Reload
          </button>
        )}
        {onDismiss && (
          <button type="button" className="link" onClick={onDismiss}>
            Dismiss
          </button>
        )}
      </span>
    </div>
  );
}

export function errorMessage(e: unknown): string {
  return e instanceof Error ? e.message : String(e);
}
