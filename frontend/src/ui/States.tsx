import type { ReactNode } from "react";

export function EmptyState({
  className,
  children,
}: {
  className?: string;
  children: ReactNode;
}) {
  return className ? (
    <div className={className}>{children}</div>
  ) : (
    <p>{children}</p>
  );
}

export function ErrorState({
  message,
  testId,
}: {
  message?: string;
  testId?: string;
}) {
  if (!message) return null;
  return (
    <p role="alert" data-testid={testId}>
      {message}
    </p>
  );
}
