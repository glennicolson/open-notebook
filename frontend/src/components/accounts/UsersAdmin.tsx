'use client'

import { FormEvent, useState } from 'react'
import { MoreHorizontal, Plus, UserPlus } from 'lucide-react'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { LoadingSpinner } from '@/components/common/LoadingSpinner'
import { Role, SetupCodeResponse, UserInfo } from '@/lib/api/accounts'
import {
  useCreateUser,
  useDeleteUser,
  useResetUser,
  useSignOutUser,
  useUpdateUser,
  useUsers,
} from '@/lib/hooks/use-accounts'
import { useTranslation } from '@/lib/hooks/use-translation'
import { getApiErrorMessage } from '@/lib/utils/error-handler'
import { CopyField, ErrorLine, NativeSelect, PasswordConfirmField, useRoleLabel, useWhen } from './common'

const ROLES: Role[] = ['viewer', 'editor', 'admin']

/** The link a new account (or a reset one) opens to choose its password. */
export function setupLink(result: SetupCodeResponse): string {
  const params = new URLSearchParams({ username: result.user.username, code: result.setup_code ?? '' })
  return `${window.location.origin}${result.setup_url_path || '/setup-account'}?${params.toString()}`
}

function RoleSelect({ id, value, onChange }: { id: string; value: Role; onChange: (role: Role) => void }) {
  const roleLabel = useRoleLabel()
  return (
    <NativeSelect id={id} value={value} onChange={(e) => onChange(e.target.value as Role)} className="w-full">
      {ROLES.map((role) => (
        <option key={role} value={role}>
          {roleLabel(role)}
        </option>
      ))}
    </NativeSelect>
  )
}

/** The setup code, shown once with the link to hand to the person. */
function SetupCodeView({ result }: { result: SetupCodeResponse }) {
  const { t, language } = useTranslation()
  const expires = result.user.setup_code_expires
  return (
    <div className="space-y-3">
      <CopyField id="setup-link" label={t('accounts.setupLink')} value={setupLink(result)} />
      <CopyField id="setup-code-value" label={t('accounts.setupCode')} value={result.setup_code ?? ''} />
      <p className="text-xs text-muted-foreground">
        {t('accounts.setupLinkHint')}
        {expires ? ` ${t('accounts.setupExpires', { date: new Date(expires).toLocaleString(language) })}` : ''}
      </p>
    </div>
  )
}

export function CreateUserDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (open: boolean) => void }) {
  const { t } = useTranslation()
  const create = useCreateUser()
  const [username, setUsername] = useState('')
  const [displayName, setDisplayName] = useState('')
  const [email, setEmail] = useState('')
  const [role, setRole] = useState<Role>('editor')
  const [password, setPassword] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [result, setResult] = useState<SetupCodeResponse | null>(null)

  const close = () => {
    setUsername('')
    setDisplayName('')
    setEmail('')
    setRole('editor')
    setPassword('')
    setError(null)
    setResult(null)
    onOpenChange(false)
  }

  const submit = (event: FormEvent) => {
    event.preventDefault()
    setError(null)
    create.mutate(
      {
        username: username.trim(),
        display_name: displayName.trim() || null,
        email: email.trim() || null,
        role,
        current_password: role === 'admin' ? password : null,
      },
      { onSuccess: setResult, onError: (err) => setError(getApiErrorMessage(err, t)) }
    )
  }

  return (
    <Dialog open={open} onOpenChange={(isOpen) => !isOpen && !create.isPending && close()}>
      <DialogContent>
        {result ? (
          <>
            <DialogHeader>
              <DialogTitle>{t('accounts.userCreatedTitle', { username: result.user.username })}</DialogTitle>
              <DialogDescription>{t('accounts.userCreatedDesc')}</DialogDescription>
            </DialogHeader>
            <SetupCodeView result={result} />
            <DialogFooter>
              <Button onClick={close}>{t('common.done')}</Button>
            </DialogFooter>
          </>
        ) : (
          <form onSubmit={submit} className="space-y-4">
            <DialogHeader>
              <DialogTitle>{t('accounts.newUser')}</DialogTitle>
              <DialogDescription>{t('accounts.newUserDesc')}</DialogDescription>
            </DialogHeader>
            <div className="space-y-1">
              <Label htmlFor="new-username">{t('accounts.username')}</Label>
              <Input
                id="new-username"
                autoCapitalize="none"
                spellCheck={false}
                value={username}
                onChange={(e) => setUsername(e.target.value)}
              />
            </div>
            <div className="grid gap-4 sm:grid-cols-2">
              <div className="space-y-1">
                <Label htmlFor="new-display-name">{t('accounts.displayName')}</Label>
                <Input id="new-display-name" value={displayName} onChange={(e) => setDisplayName(e.target.value)} />
              </div>
              <div className="space-y-1">
                <Label htmlFor="new-email">{t('accounts.email')}</Label>
                <Input id="new-email" type="email" value={email} onChange={(e) => setEmail(e.target.value)} />
              </div>
            </div>
            <div className="space-y-1">
              <Label htmlFor="new-role">{t('accounts.role')}</Label>
              <RoleSelect id="new-role" value={role} onChange={setRole} />
            </div>
            {role === 'admin' && (
              <PasswordConfirmField
                id="new-user-password"
                value={password}
                onChange={setPassword}
                hint={t('accounts.adminNeedsPassword')}
              />
            )}
            <ErrorLine>{error}</ErrorLine>
            <DialogFooter>
              <Button
                type="submit"
                disabled={create.isPending || !username.trim() || (role === 'admin' && !password)}
              >
                <UserPlus className="mr-1 h-4 w-4" />
                {t('accounts.createUser')}
              </Button>
            </DialogFooter>
          </form>
        )}
      </DialogContent>
    </Dialog>
  )
}

type Action =
  | { kind: 'edit'; user: UserInfo }
  | { kind: 'reset'; user: UserInfo }
  | { kind: 'delete'; user: UserInfo }

function EditUserForm({ user, onDone }: { user: UserInfo; onDone: () => void }) {
  const { t } = useTranslation()
  const update = useUpdateUser()
  const [displayName, setDisplayName] = useState(user.display_name)
  const [email, setEmail] = useState(user.email ?? '')
  const [role, setRole] = useState<Role>(user.role as Role)
  const [disabled, setDisabled] = useState(user.disabled)
  const [password, setPassword] = useState('')
  const [error, setError] = useState<string | null>(null)
  const promoting = role === 'admin' && user.role !== 'admin'

  const submit = (event: FormEvent) => {
    event.preventDefault()
    setError(null)
    update.mutate(
      {
        id: user.id,
        body: {
          display_name: displayName.trim(),
          email: email.trim() || null,
          role,
          disabled,
          current_password: promoting ? password : null,
        },
      },
      { onSuccess: onDone, onError: (err) => setError(getApiErrorMessage(err, t)) }
    )
  }

  return (
    <form onSubmit={submit} className="space-y-4">
      <DialogHeader>
        <DialogTitle>{t('accounts.editUser', { username: user.username })}</DialogTitle>
        <DialogDescription>{t('accounts.editUserDesc')}</DialogDescription>
      </DialogHeader>
      <div className="grid gap-4 sm:grid-cols-2">
        <div className="space-y-1">
          <Label htmlFor="edit-display-name">{t('accounts.displayName')}</Label>
          <Input id="edit-display-name" value={displayName} onChange={(e) => setDisplayName(e.target.value)} />
        </div>
        <div className="space-y-1">
          <Label htmlFor="edit-email">{t('accounts.email')}</Label>
          <Input id="edit-email" type="email" value={email} onChange={(e) => setEmail(e.target.value)} />
        </div>
      </div>
      <div className="space-y-1">
        <Label htmlFor="edit-role">{t('accounts.role')}</Label>
        <RoleSelect id="edit-role" value={role} onChange={setRole} />
      </div>
      <label className="flex items-center gap-2 text-sm">
        <Checkbox checked={disabled} onCheckedChange={(on) => setDisabled(on === true)} />
        {t('accounts.disabledLabel')}
      </label>
      {promoting && (
        <PasswordConfirmField id="edit-password" value={password} onChange={setPassword} hint={t('accounts.adminNeedsPassword')} />
      )}
      <ErrorLine>{error}</ErrorLine>
      <DialogFooter>
        <Button type="submit" disabled={update.isPending || (promoting && !password)}>
          {t('common.save')}
        </Button>
      </DialogFooter>
    </form>
  )
}

function ResetUserForm({ user, onDone }: { user: UserInfo; onDone: () => void }) {
  const { t } = useTranslation()
  const reset = useResetUser()
  const [password, setPassword] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [result, setResult] = useState<SetupCodeResponse | null>(null)

  if (result) {
    return (
      <>
        <DialogHeader>
          <DialogTitle>{t('accounts.resetDoneTitle', { username: user.username })}</DialogTitle>
          <DialogDescription>{t('accounts.userCreatedDesc')}</DialogDescription>
        </DialogHeader>
        <SetupCodeView result={result} />
        <DialogFooter>
          <Button onClick={onDone}>{t('common.done')}</Button>
        </DialogFooter>
      </>
    )
  }

  return (
    <form
      onSubmit={(event) => {
        event.preventDefault()
        setError(null)
        reset.mutate(
          { id: user.id, password },
          { onSuccess: setResult, onError: (err) => setError(getApiErrorMessage(err, t)) }
        )
      }}
      className="space-y-4"
    >
      <DialogHeader>
        <DialogTitle>{t('accounts.resetUser')}</DialogTitle>
        <DialogDescription>{t('accounts.resetUserDesc', { username: user.username })}</DialogDescription>
      </DialogHeader>
      <PasswordConfirmField id="reset-password" value={password} onChange={setPassword} />
      <ErrorLine>{error}</ErrorLine>
      <DialogFooter>
        <Button type="submit" disabled={reset.isPending || !password}>
          {t('accounts.resetUser')}
        </Button>
      </DialogFooter>
    </form>
  )
}

function DeleteUserForm({ user, users, onDone }: { user: UserInfo; users: UserInfo[]; onDone: () => void }) {
  const { t } = useTranslation()
  const remove = useDeleteUser()
  const others = users.filter((other) => other.id !== user.id)
  const [reassignTo, setReassignTo] = useState(others.find((other) => other.role === 'admin')?.id ?? others[0]?.id ?? '')
  const [password, setPassword] = useState('')
  const [error, setError] = useState<string | null>(null)

  return (
    <form
      onSubmit={(event) => {
        event.preventDefault()
        setError(null)
        remove.mutate(
          { id: user.id, reassignTo, password },
          { onSuccess: onDone, onError: (err) => setError(getApiErrorMessage(err, t)) }
        )
      }}
      className="space-y-4"
    >
      <DialogHeader>
        <DialogTitle>{t('accounts.deleteUser')}</DialogTitle>
        <DialogDescription>{t('accounts.deleteUserDesc', { username: user.username })}</DialogDescription>
      </DialogHeader>
      <div className="space-y-1">
        <Label htmlFor="reassign-to">{t('accounts.reassignTo')}</Label>
        <NativeSelect id="reassign-to" value={reassignTo} onChange={(e) => setReassignTo(e.target.value)} className="w-full">
          {others.map((other) => (
            <option key={other.id} value={other.id}>
              {other.display_name || other.username} ({other.username})
            </option>
          ))}
        </NativeSelect>
      </div>
      <PasswordConfirmField id="delete-password" value={password} onChange={setPassword} />
      <ErrorLine>{error}</ErrorLine>
      <DialogFooter>
        <Button type="submit" variant="destructive" disabled={remove.isPending || !password || !reassignTo}>
          {t('accounts.deleteUser')}
        </Button>
      </DialogFooter>
    </form>
  )
}

/** Settings > Users: the accounts of this instance, for admins. */
export function UsersAdmin({ currentUserId }: { currentUserId?: string | null }) {
  const { t } = useTranslation()
  const when = useWhen()
  const roleLabel = useRoleLabel()
  const { data: users, isLoading } = useUsers()
  const signOut = useSignOutUser()
  const [creating, setCreating] = useState(false)
  const [action, setAction] = useState<Action | null>(null)

  const status = (user: UserInfo) =>
    user.disabled
      ? t('accounts.statusDisabled')
      : user.setup_pending
        ? t('accounts.statusPending')
        : t('accounts.statusActive')

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between gap-3">
        <p className="text-sm text-muted-foreground">{t('accounts.usersDesc')}</p>
        <Button onClick={() => setCreating(true)}>
          <Plus className="mr-1 h-4 w-4" />
          {t('accounts.newUser')}
        </Button>
      </div>
      {isLoading && <LoadingSpinner />}
      <div className="overflow-x-auto rounded-md border">
        <table className="min-w-full text-sm">
          <thead className="bg-muted text-left text-xs text-muted-foreground">
            <tr>
              <th scope="col" className="px-3 py-2">{t('accounts.username')}</th>
              <th scope="col" className="px-3 py-2">{t('accounts.role')}</th>
              <th scope="col" className="px-3 py-2">{t('accounts.status')}</th>
              <th scope="col" className="px-3 py-2">{t('accounts.lastLogin')}</th>
              <th scope="col" className="px-3 py-2"><span className="sr-only">{t('accounts.actions')}</span></th>
            </tr>
          </thead>
          <tbody>
            {(users ?? []).map((user) => (
              <tr key={user.id} className="border-t">
                <td className="px-3 py-2">
                  <div className="font-medium">{user.display_name || user.username}</div>
                  <div className="text-xs text-muted-foreground">
                    {user.username}
                    {user.email ? ` · ${user.email}` : ''}
                  </div>
                </td>
                <td className="px-3 py-2">
                  <Badge variant={user.role === 'admin' ? 'default' : 'secondary'}>{roleLabel(user.role)}</Badge>
                </td>
                <td className="px-3 py-2">
                  <div className="flex flex-wrap gap-1">
                    <Badge variant={user.disabled ? 'destructive' : 'outline'}>{status(user)}</Badge>
                    {user.second_step && <Badge variant="outline">{t('accounts.secondStepOn')}</Badge>}
                    {user.sso && <Badge variant="outline">{t('accounts.ssoBadge')}</Badge>}
                  </div>
                </td>
                <td className="px-3 py-2 text-xs text-muted-foreground">{when(user.last_login)}</td>
                <td className="px-3 py-2 text-right">
                  <DropdownMenu>
                    <DropdownMenuTrigger asChild>
                      <Button variant="ghost" size="sm" aria-label={`${t('accounts.actions')}: ${user.username}`}>
                        <MoreHorizontal className="h-4 w-4" />
                      </Button>
                    </DropdownMenuTrigger>
                    <DropdownMenuContent align="end">
                      <DropdownMenuItem onClick={() => setAction({ kind: 'edit', user })}>
                        {t('common.edit')}
                      </DropdownMenuItem>
                      <DropdownMenuItem onClick={() => setAction({ kind: 'reset', user })}>
                        {t('accounts.resetUser')}
                      </DropdownMenuItem>
                      <DropdownMenuItem onClick={() => signOut.mutate(user.id)}>
                        {t('accounts.signOutUser')}
                      </DropdownMenuItem>
                      {user.id !== currentUserId && (
                        <DropdownMenuItem
                          className="text-destructive"
                          onClick={() => setAction({ kind: 'delete', user })}
                        >
                          {t('accounts.deleteUser')}
                        </DropdownMenuItem>
                      )}
                    </DropdownMenuContent>
                  </DropdownMenu>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <CreateUserDialog open={creating} onOpenChange={setCreating} />
      <Dialog open={action !== null} onOpenChange={(isOpen) => !isOpen && setAction(null)}>
        <DialogContent>
          {action?.kind === 'edit' && <EditUserForm key={action.user.id} user={action.user} onDone={() => setAction(null)} />}
          {action?.kind === 'reset' && <ResetUserForm key={action.user.id} user={action.user} onDone={() => setAction(null)} />}
          {action?.kind === 'delete' && (
            <DeleteUserForm key={action.user.id} user={action.user} users={users ?? []} onDone={() => setAction(null)} />
          )}
        </DialogContent>
      </Dialog>
    </div>
  )
}
