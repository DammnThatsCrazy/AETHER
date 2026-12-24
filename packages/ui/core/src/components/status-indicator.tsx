import { cn } from '../utils/cn';

interface StatusIndicatorProps {
  readonly status: 'healthy' | 'degraded' | 'unhealthy' | 'unknown';
  readonly label?: string;
  readonly size?: 'sm' | 'md';
  readonly className?: string;
}

const statusColors: Record<string, string> = {
  healthy: 'bg-success',
  degraded: 'bg-warning',
  unhealthy: 'bg-danger',
  unknown: 'bg-text-muted',
};

export function StatusIndicator({ status, label, size = 'sm', className }: StatusIndicatorProps) {
  return (
    <span className={cn('inline-flex items-center gap-1.5', className)}>
      <span
        className={cn(
          'rounded-full inline-block',
          statusColors[status],
          size === 'sm' ? 'h-2 w-2' : 'h-3 w-3',
        )}
        // The label beside it says what this means here; without one the status is all there is.
        {...(label ? { 'aria-hidden': true } : { role: 'img', 'aria-label': status })}
      />
      {label && (
        <span className={cn('font-mono', size === 'sm' ? 'text-xs' : 'text-sm', 'text-text-secondary')}>
          {label}
        </span>
      )}
    </span>
  );
}
