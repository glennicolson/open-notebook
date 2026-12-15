'use client'

import { Suspense, useCallback, useEffect, useRef, useState } from 'react'
import { useSearchParams } from 'next/navigation'
import { useQueryClient } from '@tanstack/react-query'
import { Camera, FileUp, Link2, Loader2, Mic, Share2, Type, X } from 'lucide-react'
import { toast } from 'sonner'

import { AppShell } from '@/components/layout/AppShell'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { Textarea } from '@/components/ui/textarea'
import { MicButton } from '@/components/voice/MicButton'
import { NotebookPicker } from '@/components/voice/NotebookPicker'
import { RecorderPanel } from '@/components/voice/RecorderPanel'
import { RecordingList } from '@/components/voice/RecordingList'
import { sourcesApi } from '@/lib/api/sources'
import { QUERY_KEYS } from '@/lib/api/query-client'
import { useTranslation } from '@/lib/hooks/use-translation'
import { getApiErrorMessage } from '@/lib/utils/error-handler'
import {
  clearShareInbox,
  readShareInbox,
  shareFromParams,
  type SharedItem,
} from '@/lib/pwa/share-inbox'

type CaptureTab = 'link' | 'text' | 'photo' | 'voice'

function CaptureContent() {
  const { t } = useTranslation()
  const params = useSearchParams()
  const queryClient = useQueryClient()
  const [notebookId, setNotebookId] = useState<string | null>(null)
  const [tab, setTab] = useState<CaptureTab>('link')
  const [title, setTitle] = useState('')
  const [url, setUrl] = useState('')
  const [text, setText] = useState('')
  const [files, setFiles] = useState<File[]>([])
  const [saving, setSaving] = useState(false)
  const [shared, setShared] = useState<SharedItem | null>(null)
  const photoInput = useRef<HTMLInputElement>(null)
  const fileInput = useRef<HTMLInputElement>(null)

  // Pick up what was shared to the app (service worker inbox or address).
  useEffect(() => {
    let cancelled = false
    const apply = (item: SharedItem | null) => {
      if (!item || cancelled) return
      setShared(item)
      setTitle(item.title)
      setUrl(item.url)
      setText(item.text)
      setFiles(item.files)
      setTab(item.files.length ? 'photo' : item.url ? 'link' : 'text')
      if (item.filesDropped) toast.warning(t('voice.capture.filesDropped'))
    }
    if (params.get('shared') === '1') {
      void readShareInbox().then(apply)
    } else {
      apply(shareFromParams(params))
    }
    return () => {
      cancelled = true
    }
  }, [params, t])

  const reset = useCallback(() => {
    setTitle('')
    setUrl('')
    setText('')
    setFiles([])
    setShared(null)
    void clearShareInbox()
  }, [])

  const save = async () => {
    if (!notebookId || saving) return
    setSaving(true)
    try {
      const base = {
        notebooks: [notebookId],
        embed: true,
        async_processing: true,
        title: title.trim() || undefined,
      }
      if (tab === 'link') {
        await sourcesApi.create({ ...base, type: 'link', url: url.trim() })
        if (text.trim()) {
          await sourcesApi.create({ ...base, type: 'text', content: text.trim() })
        }
      } else if (tab === 'text') {
        await sourcesApi.create({ ...base, type: 'text', content: text.trim() })
      } else if (tab === 'photo') {
        for (const file of files) {
          await sourcesApi.create({
            ...base,
            type: 'upload',
            title: files.length === 1 ? base.title : undefined,
            file,
          })
        }
      }
      void queryClient.invalidateQueries({ queryKey: QUERY_KEYS.sources(notebookId) })
      void queryClient.invalidateQueries({ queryKey: ['sources'] })
      toast.success(t('voice.capture.saved'))
      reset()
    } catch (error) {
      toast.error(getApiErrorMessage(error, t))
    } finally {
      setSaving(false)
    }
  }

  const canSave =
    !!notebookId &&
    !saving &&
    ((tab === 'link' && /^https?:\/\/\S+$/i.test(url.trim())) ||
      (tab === 'text' && !!text.trim()) ||
      (tab === 'photo' && files.length > 0))

  const addFiles = (list: FileList | null) => {
    if (!list?.length) return
    setFiles((current) => [...current, ...Array.from(list)].slice(0, 10))
  }

  return (
    <div className="mx-auto w-full max-w-2xl space-y-4 p-4 sm:p-6">
      <div>
        <h1 className="font-display text-2xl font-bold tracking-tight">{t('voice.capture.title')}</h1>
        <p className="text-sm text-muted-foreground">{t('voice.capture.description')}</p>
      </div>

      {shared && (
        <div className="flex items-start gap-2 rounded-md border bg-teal-tint p-3 text-sm">
          <Share2 className="mt-0.5 h-4 w-4 flex-shrink-0 text-teal" />
          <p className="flex-1">{t('voice.capture.sharedReceived')}</p>
          <Button variant="ghost" size="sm" className="h-7 px-2" onClick={reset} aria-label={t('common.cancel')}>
            <X className="h-4 w-4" />
          </Button>
        </div>
      )}

      <Card>
        <CardContent className="space-y-4 pt-6">
          <NotebookPicker value={notebookId} onChange={setNotebookId} />

          <Tabs value={tab} onValueChange={(value) => setTab(value as CaptureTab)}>
            <TabsList className="grid w-full grid-cols-4">
              <TabsTrigger value="link" className="gap-1 px-1">
                <Link2 className="h-4 w-4" />
                <span className="text-xs sm:text-sm">{t('voice.capture.link')}</span>
              </TabsTrigger>
              <TabsTrigger value="text" className="gap-1 px-1">
                <Type className="h-4 w-4" />
                <span className="text-xs sm:text-sm">{t('voice.capture.text')}</span>
              </TabsTrigger>
              <TabsTrigger value="photo" className="gap-1 px-1">
                <Camera className="h-4 w-4" />
                <span className="text-xs sm:text-sm">{t('voice.capture.photo')}</span>
              </TabsTrigger>
              <TabsTrigger value="voice" className="gap-1 px-1">
                <Mic className="h-4 w-4" />
                <span className="text-xs sm:text-sm">{t('voice.capture.voice')}</span>
              </TabsTrigger>
            </TabsList>

            {tab !== 'voice' && (
              <div className="mt-4 space-y-1.5">
                <Label htmlFor="capture-title">{t('voice.capture.titleLabel')}</Label>
                <Input
                  id="capture-title"
                  value={title}
                  maxLength={200}
                  onChange={(e) => setTitle(e.target.value)}
                  placeholder={t('voice.capture.titlePlaceholder')}
                />
              </div>
            )}

            <TabsContent value="link" className="space-y-3 pt-2">
              <div className="space-y-1.5">
                <Label htmlFor="capture-url">{t('voice.capture.url')}</Label>
                <Input
                  id="capture-url"
                  type="url"
                  inputMode="url"
                  value={url}
                  onChange={(e) => setUrl(e.target.value)}
                  placeholder="https://"
                />
              </div>
              {text && (
                <div className="space-y-1.5">
                  <Label htmlFor="capture-link-text">{t('voice.capture.alsoText')}</Label>
                  <Textarea id="capture-link-text" value={text} rows={3} onChange={(e) => setText(e.target.value)} />
                </div>
              )}
            </TabsContent>

            <TabsContent value="text" className="space-y-1.5 pt-2">
              <Label htmlFor="capture-text">{t('voice.capture.text')}</Label>
              <Textarea
                id="capture-text"
                value={text}
                rows={6}
                onChange={(e) => setText(e.target.value)}
                placeholder={t('voice.capture.textPlaceholder')}
              />
              <div className="flex items-center gap-2 pt-1">
                <MicButton onText={(spoken) => setText((current) => (current.trim() ? `${current.trimEnd()} ${spoken}` : spoken))} />
                <span className="text-xs text-muted-foreground">{t('voice.capture.dictateHint')}</span>
              </div>
            </TabsContent>

            <TabsContent value="photo" className="space-y-3 pt-2">
              <input
                ref={photoInput}
                type="file"
                accept="image/*"
                capture="environment"
                className="hidden"
                onChange={(e) => {
                  addFiles(e.target.files)
                  e.target.value = ''
                }}
              />
              <input
                ref={fileInput}
                type="file"
                multiple
                className="hidden"
                onChange={(e) => {
                  addFiles(e.target.files)
                  e.target.value = ''
                }}
              />
              <div className="grid grid-cols-2 gap-2">
                <Button type="button" variant="outline" onClick={() => photoInput.current?.click()}>
                  <Camera className="h-4 w-4" />
                  {t('voice.capture.takePhoto')}
                </Button>
                <Button type="button" variant="outline" onClick={() => fileInput.current?.click()}>
                  <FileUp className="h-4 w-4" />
                  {t('voice.capture.chooseFile')}
                </Button>
              </div>
              {files.length > 0 && (
                <ul className="space-y-1 text-sm">
                  {files.map((file, index) => (
                    <li key={`${file.name}-${index}`} className="flex items-center gap-2 rounded border bg-card px-2 py-1">
                      <span className="min-w-0 flex-1 truncate">{file.name}</span>
                      <span className="text-xs text-muted-foreground">{Math.ceil(file.size / 1024)} KB</span>
                      <Button
                        type="button"
                        variant="ghost"
                        size="sm"
                        className="h-6 px-1"
                        onClick={() => setFiles((current) => current.filter((_, i) => i !== index))}
                        aria-label={t('voice.capture.removeFile')}
                      >
                        <X className="h-3.5 w-3.5" />
                      </Button>
                    </li>
                  ))}
                </ul>
              )}
              <p className="text-xs text-muted-foreground">{t('voice.capture.photoHint')}</p>
            </TabsContent>

            <TabsContent value="voice" className="space-y-4 pt-2">
              <p className="text-sm text-muted-foreground">{t('voice.capture.voiceHint')}</p>
              <RecorderPanel notebookId={notebookId} kind="note" />
            </TabsContent>
          </Tabs>

          {tab !== 'voice' && (
            <Button className="w-full" size="lg" onClick={() => void save()} disabled={!canSave}>
              {saving && <Loader2 className="h-4 w-4 animate-spin" />}
              {t('voice.capture.save')}
            </Button>
          )}
        </CardContent>
      </Card>

      {tab === 'voice' && (
        <Card>
          <CardHeader className="pb-2">
            <CardTitle className="text-base">{t('voice.recordings.recent')}</CardTitle>
          </CardHeader>
          <CardContent>
            <RecordingList notebookId={notebookId} />
          </CardContent>
        </Card>
      )}
    </div>
  )
}

export default function CapturePage() {
  return (
    <AppShell>
      <div className="flex-1 overflow-y-auto">
        <Suspense fallback={null}>
          <CaptureContent />
        </Suspense>
      </div>
    </AppShell>
  )
}
