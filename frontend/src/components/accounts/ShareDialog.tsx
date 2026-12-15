'use client'

import { FormEvent, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Link2, Share2, Trash2, UserPlus } from 'lucide-react'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { ConfirmDialog } from '@/components/common/ConfirmDialog'
import { LoadingSpinner } from '@/components/common/LoadingSpinner'
import { chatApi } from '@/lib/api/chat'
import { ShareLinkCreated, ShareLinkKind, ShareRole } from '@/lib/api/sharing'
import { useAccountRole, useUserDirectory } from '@/lib/hooks/use-accounts'
import { useArtifacts } from '@/lib/hooks/use-artifacts'
import {
  useChangeShares,
  useCreateShareLink,
  useNotebookShares,
  useRevokeShareLink,
  useShareLinks,
} from '@/lib/hooks/use-sharing'
import { useTranslation } from '@/lib/hooks/use-translation'
import { CopyField, NativeSelect, useRoleLabel, useWhen } from './common'

const EXPIRY_CHOICES = ['7', '30', '90', ''] as const

/** The public address of a share link. */
export function shareLinkUrl(created: ShareLinkCreated): string {
  return `${window.location.origin}${created.url_path}`
}

function PeopleTab({ notebookId }: { notebookId: string }) {
  const { t } = useTranslation()
  const roleLabel = useRoleLabel()
  const { data, isLoading } = useNotebookShares(notebookId)
  const isOwner = data?.your_role === 'owner'
  const { data: directory } = useUserDirectory(isOwner)
  const { share, unshare, transfer } = useChangeShares(notebookId)
  const [userId, setUserId] = useState('')
  const [role, setRole] = useState<ShareRole>('viewer')
  const [newOwner, setNewOwner] = useState('')
  const [confirmTransfer, setConfirmTransfer] = useState(false)

  if (isLoading || !data) return <LoadingSpinner />

  const taken = new Set([data.owner?.id, ...data.shares.map((entry) => entry.user_id)])
  const candidates = (directory ?? []).filter((user) => !taken.has(user.id))
  const name = (user: { display_name: string; username: string }) =>
    user.display_name && user.display_name !== user.username
      ? `${user.display_name} (${user.username})`
      : user.username

  const add = (event: FormEvent) => {
    event.preventDefault()
    if (!userId) return
    share.mutate({ userId, role }, { onSuccess: () => setUserId('') })
  }

  return (
    <div className="space-y-4">
      {!isOwner && <p className="text-sm text-muted-foreground">{t('accounts.shareOwnerOnly')}</p>}
      <ul className="space-y-2">
        {data.owner && (
          <li className="flex items-center gap-3 rounded-md border p-2 text-sm">
            <span className="flex-1 truncate">{name(data.owner)}</span>
            <Badge>{t('accounts.owner')}</Badge>
          </li>
        )}
        {data.shares.map((entry) => (
          <li key={entry.user_id} className="flex items-center gap-3 rounded-md border p-2 text-sm">
            <span className="flex-1 truncate">{name(entry)}</span>
            {isOwner ? (
              <>
                <NativeSelect
                  aria-label={`${t('accounts.role')}: ${entry.username}`}
                  value={entry.role}
                  onChange={(e) => share.mutate({ userId: entry.user_id, role: e.target.value as ShareRole })}
                  disabled={share.isPending}
                >
                  <option value="viewer">{t('accounts.canView')}</option>
                  <option value="editor">{t('accounts.canEdit')}</option>
                </NativeSelect>
                <Button
                  variant="ghost"
                  size="sm"
                  aria-label={`${t('accounts.stopSharing')}: ${entry.username}`}
                  onClick={() => unshare.mutate(entry.user_id)}
                  disabled={unshare.isPending}
                >
                  <Trash2 className="h-4 w-4" />
                </Button>
              </>
            ) : (
              <Badge variant="secondary">{roleLabel(entry.role)}</Badge>
            )}
          </li>
        ))}
      </ul>
      {data.shares.length === 0 && <p className="text-sm text-muted-foreground">{t('accounts.notSharedYet')}</p>}

      {isOwner && (
        <>
          <form onSubmit={add} className="flex flex-wrap items-end gap-2 border-t pt-4">
            <div className="min-w-48 flex-1 space-y-1">
              <Label htmlFor="share-user">{t('accounts.sharePerson')}</Label>
              <NativeSelect id="share-user" value={userId} onChange={(e) => setUserId(e.target.value)} className="w-full">
                <option value="">{t('accounts.choosePerson')}</option>
                {candidates.map((user) => (
                  <option key={user.id} value={user.id}>
                    {name(user)}
                  </option>
                ))}
              </NativeSelect>
            </div>
            <div className="space-y-1">
              <Label htmlFor="share-role">{t('accounts.role')}</Label>
              <NativeSelect id="share-role" value={role} onChange={(e) => setRole(e.target.value as ShareRole)}>
                <option value="viewer">{t('accounts.canView')}</option>
                <option value="editor">{t('accounts.canEdit')}</option>
              </NativeSelect>
            </div>
            <Button type="submit" disabled={!userId || share.isPending}>
              <UserPlus className="mr-1 h-4 w-4" />
              {t('accounts.share')}
            </Button>
          </form>

          <div className="flex flex-wrap items-end gap-2 border-t pt-4">
            <div className="min-w-48 flex-1 space-y-1">
              <Label htmlFor="share-owner">{t('accounts.transferTo')}</Label>
              <NativeSelect id="share-owner" value={newOwner} onChange={(e) => setNewOwner(e.target.value)} className="w-full">
                <option value="">{t('accounts.choosePerson')}</option>
                {(directory ?? [])
                  .filter((user) => user.id !== data.owner?.id)
                  .map((user) => (
                    <option key={user.id} value={user.id}>
                      {name(user)}
                    </option>
                  ))}
              </NativeSelect>
            </div>
            <Button variant="outline" disabled={!newOwner} onClick={() => setConfirmTransfer(true)}>
              {t('accounts.transfer')}
            </Button>
          </div>
          <ConfirmDialog
            open={confirmTransfer}
            onOpenChange={setConfirmTransfer}
            title={t('accounts.transfer')}
            description={t('accounts.transferDesc')}
            confirmText={t('accounts.transfer')}
            isLoading={transfer.isPending}
            onConfirm={() =>
              transfer.mutate(newOwner, {
                onSuccess: () => {
                  setConfirmTransfer(false)
                  setNewOwner('')
                },
              })
            }
          />
        </>
      )}
    </div>
  )
}

function LinksTab({
  notebookId,
  initialKind,
  initialTarget,
}: {
  notebookId: string
  initialKind: ShareLinkKind
  initialTarget?: string
}) {
  const { t } = useTranslation()
  const when = useWhen()
  const { data: links, isLoading } = useShareLinks(notebookId)
  const create = useCreateShareLink(notebookId)
  const revoke = useRevokeShareLink(notebookId)
  const { data: artifacts } = useArtifacts(notebookId)
  const { data: chats } = useQuery({
    queryKey: ['sharing', notebookId, 'chats'],
    queryFn: () => chatApi.listSessions(notebookId),
  })
  const [kind, setKind] = useState<ShareLinkKind>(initialKind)
  const [targetId, setTargetId] = useState(initialTarget ?? '')
  const [label, setLabel] = useState('')
  const [expiry, setExpiry] = useState('30')
  const [created, setCreated] = useState<ShareLinkCreated | null>(null)

  const targets =
    kind === 'artifact'
      ? (artifacts ?? []).filter((item) => item.status === 'completed').map((item) => ({ id: item.id, title: item.title }))
      : kind === 'chat'
        ? (chats ?? []).map((item) => ({ id: item.id, title: item.title }))
        : []
  const kindLabel = (value: string) =>
    value === 'artifact' ? t('accounts.linkArtifact') : value === 'chat' ? t('accounts.linkChat') : t('accounts.linkNotebook')

  const submit = (event: FormEvent) => {
    event.preventDefault()
    create.mutate(
      {
        kind,
        target_id: kind === 'notebook' ? null : targetId,
        label: label.trim() || null,
        expires_in_days: expiry ? Number(expiry) : null,
      },
      {
        onSuccess: (result) => {
          setCreated(result)
          setLabel('')
        },
      }
    )
  }

  return (
    <div className="space-y-4">
      <p className="text-sm text-muted-foreground">{t('accounts.linksDesc')}</p>
      <form onSubmit={submit} className="grid gap-3 sm:grid-cols-2">
        <div className="space-y-1">
          <Label htmlFor="link-kind">{t('accounts.linkWhat')}</Label>
          <NativeSelect
            id="link-kind"
            className="w-full"
            value={kind}
            onChange={(e) => {
              setKind(e.target.value as ShareLinkKind)
              setTargetId('')
            }}
          >
            <option value="notebook">{t('accounts.linkNotebook')}</option>
            <option value="artifact">{t('accounts.linkArtifact')}</option>
            <option value="chat">{t('accounts.linkChat')}</option>
          </NativeSelect>
        </div>
        {kind !== 'notebook' && (
          <div className="space-y-1">
            <Label htmlFor="link-target">{kindLabel(kind)}</Label>
            <NativeSelect id="link-target" className="w-full" value={targetId} onChange={(e) => setTargetId(e.target.value)}>
              <option value="">{t('accounts.chooseItem')}</option>
              {targets.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.title}
                </option>
              ))}
            </NativeSelect>
          </div>
        )}
        <div className="space-y-1">
          <Label htmlFor="link-label">{t('accounts.linkLabel')}</Label>
          <Input id="link-label" maxLength={200} value={label} onChange={(e) => setLabel(e.target.value)} />
        </div>
        <div className="space-y-1">
          <Label htmlFor="link-expiry">{t('accounts.keyExpiry')}</Label>
          <NativeSelect id="link-expiry" className="w-full" value={expiry} onChange={(e) => setExpiry(e.target.value)}>
            {EXPIRY_CHOICES.map((days) => (
              <option key={days} value={days}>
                {days ? t('accounts.inDays', { count: Number(days) }) : t('accounts.never')}
              </option>
            ))}
          </NativeSelect>
        </div>
        <div className="sm:col-span-2">
          <Button type="submit" disabled={create.isPending || (kind !== 'notebook' && !targetId)}>
            <Link2 className="mr-1 h-4 w-4" />
            {t('accounts.createLink')}
          </Button>
        </div>
      </form>

      {created && (
        <div className="space-y-1 rounded-md border border-fern/30 bg-fern-tint p-3">
          <CopyField id="new-share-link" label={t('accounts.newLink')} value={shareLinkUrl(created)} />
          <p className="text-xs text-muted-foreground">{t('accounts.newLinkHint')}</p>
        </div>
      )}

      {isLoading && <LoadingSpinner />}
      <ul className="space-y-2">
        {(links ?? []).map((link) => (
          <li key={link.id} className="flex items-center gap-3 rounded-md border p-2 text-sm">
            <div className="min-w-0 flex-1">
              <div className="flex flex-wrap items-center gap-2">
                <span className="truncate font-medium">{link.label || kindLabel(link.kind)}</span>
                <Badge variant="outline">{kindLabel(link.kind)}</Badge>
                <span className="font-mono text-xs text-muted-foreground">{link.hint}</span>
                {link.expired && <Badge variant="destructive">{t('accounts.expired')}</Badge>}
              </div>
              <div className="text-xs text-muted-foreground">
                {t('accounts.linkStats', {
                  views: link.views,
                  expires: link.expires_at ? when(link.expires_at) : t('accounts.never'),
                })}
              </div>
            </div>
            <Button
              variant="outline"
              size="sm"
              onClick={() => revoke.mutate(link.id)}
              disabled={revoke.isPending}
              aria-label={`${t('accounts.revoke')}: ${link.label || link.hint}`}
            >
              {t('accounts.revoke')}
            </Button>
          </li>
        ))}
      </ul>
      {links && links.length === 0 && <p className="text-sm text-muted-foreground">{t('accounts.noLinks')}</p>}
    </div>
  )
}

/**
 * Who a notebook is shared with, and its read-only links. Owners change the
 * people; editors see them and make links; viewers only see the people.
 */
export function ShareDialog({
  notebookId,
  open,
  onOpenChange,
  initialTab = 'people',
  initialKind = 'notebook',
  initialTarget,
}: {
  notebookId: string
  open: boolean
  onOpenChange: (open: boolean) => void
  initialTab?: 'people' | 'links'
  initialKind?: ShareLinkKind
  initialTarget?: string
}) {
  const { t } = useTranslation()
  const { data } = useNotebookShares(notebookId, open)
  const canLink = data ? data.your_role !== 'viewer' : false

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[90vh] max-w-2xl overflow-y-auto">
        <DialogHeader>
          <DialogTitle>{t('accounts.shareTitle')}</DialogTitle>
          <DialogDescription>{t('accounts.shareDesc')}</DialogDescription>
        </DialogHeader>
        {open && (
          // Remounted once the role is known, so the links tab can be the first.
          <Tabs key={canLink ? 'links' : 'people'} defaultValue={canLink ? initialTab : 'people'}>
            <TabsList>
              <TabsTrigger value="people">{t('accounts.peopleTab')}</TabsTrigger>
              {canLink && <TabsTrigger value="links">{t('accounts.linksTab')}</TabsTrigger>}
            </TabsList>
            <TabsContent value="people" className="pt-3">
              <PeopleTab notebookId={notebookId} />
            </TabsContent>
            {canLink && (
              <TabsContent value="links" className="pt-3">
                <LinksTab notebookId={notebookId} initialKind={initialKind} initialTarget={initialTarget} />
              </TabsContent>
            )}
          </Tabs>
        )}
      </DialogContent>
    </Dialog>
  )
}

/** The notebook header's Share button; only where accounts exist. */
export function ShareButton({ notebookId }: { notebookId: string }) {
  const { t } = useTranslation()
  const { multiUser } = useAccountRole()
  const [open, setOpen] = useState(false)
  if (!multiUser) return null
  return (
    <>
      <Button variant="outline" size="sm" onClick={() => setOpen(true)}>
        <Share2 className="mr-1 h-4 w-4" />
        {t('accounts.share')}
      </Button>
      <ShareDialog notebookId={notebookId} open={open} onOpenChange={setOpen} />
    </>
  )
}
