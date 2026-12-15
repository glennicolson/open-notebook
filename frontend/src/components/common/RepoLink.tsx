import { ExternalLink } from 'lucide-react'
import { cn } from '@/lib/utils'

/**
 * Where this build's source code can be read, down to the branch, for example
 * `https://git.example.com/me/open-notebook/blob/main`. Guides and client apps
 * that upstream does not have live there, so there is no address to assume.
 */
const REPO_URL = (process.env.NEXT_PUBLIC_REPO_URL ?? '').trim().replace(/\/+$/, '')

/** A link to a file or folder of the repository, or its path when the address is not known. */
export function RepoLink({
  path,
  children,
  className,
  baseUrl = REPO_URL,
}: {
  path: string
  children: React.ReactNode
  className?: string
  baseUrl?: string
}) {
  if (!/^https?:\/\//i.test(baseUrl)) {
    return (
      <span className={cn('text-xs text-muted-foreground', className)}>
        {children}: <code className="font-mono [overflow-wrap:anywhere]">{path.replace(/#.*$/, '')}</code>
      </span>
    )
  }
  return (
    <a
      href={`${baseUrl}/${path}`}
      target="_blank"
      rel="noopener noreferrer"
      className={cn('inline-flex items-center gap-1 text-xs text-primary hover:underline', className)}
    >
      {children}
      <ExternalLink className="h-3 w-3" aria-hidden />
    </a>
  )
}
