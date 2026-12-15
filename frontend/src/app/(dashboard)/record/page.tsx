'use client'

import { useRef, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { FileAudio, Loader2, Mic, Upload } from 'lucide-react'
import { toast } from 'sonner'

import { AppShell } from '@/components/layout/AppShell'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { RadioGroup, RadioGroupItem } from '@/components/ui/radio-group'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { NotebookPicker } from '@/components/voice/NotebookPicker'
import { RecorderPanel } from '@/components/voice/RecorderPanel'
import { RecordingList } from '@/components/voice/RecordingList'
import { voiceApi, type RecordingKind } from '@/lib/api/voice'
import { useVoiceStatus } from '@/lib/hooks/use-voice'
import { useTranslation } from '@/lib/hooks/use-translation'
import { getApiErrorMessage } from '@/lib/utils/error-handler'
import { PROXY_MAX_UPLOAD_BYTES } from '@/lib/upload-limits'

function UploadRecording({ notebookId, kind }: { notebookId: string | null; kind: RecordingKind }) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const { data: status } = useVoiceStatus()
  const input = useRef<HTMLInputElement>(null)
  const [file, setFile] = useState<File | null>(null)
  const [title, setTitle] = useState('')
  const [progress, setProgress] = useState<number | null>(null)
  // The smaller of the API's limit and the web server's upload limit.
  const maxBytes = Math.min(status?.limits.upload_max_bytes ?? PROXY_MAX_UPLOAD_BYTES, PROXY_MAX_UPLOAD_BYTES)
  const tooBig = !!file && file.size > maxBytes

  const upload = async () => {
    if (!file || !notebookId || tooBig) return
    setProgress(0)
    try {
      await voiceApi.uploadRecording(file, notebookId, { title: title.trim() || file.name, kind }, setProgress)
      toast.success(t('voice.recorder.uploaded'))
      setFile(null)
      setTitle('')
      void queryClient.invalidateQueries({ queryKey: ['voice', 'recordings'] })
    } catch (error) {
      toast.error(getApiErrorMessage(error, t))
    } finally {
      setProgress(null)
    }
  }

  return (
    <div className="space-y-3">
      <input
        ref={input}
        type="file"
        accept="audio/*,video/mp4,video/webm,.m4a,.mp3,.wav,.ogg,.webm,.aac,.flac"
        className="hidden"
        onChange={(e) => {
          const chosen = e.target.files?.[0] ?? null
          setFile(chosen)
          if (chosen && !title) setTitle(chosen.name.replace(/\.[^.]+$/, ''))
          e.target.value = ''
        }}
      />
      <Button type="button" variant="outline" className="w-full" onClick={() => input.current?.click()}>
        <FileAudio className="h-4 w-4" />
        {file ? file.name : t('voice.recorder.chooseAudio')}
      </Button>
      {tooBig && (
        <p className="text-sm text-destructive">
          {t('voice.recorder.tooBig', { size: Math.round(maxBytes / (1024 * 1024)) })}
        </p>
      )}
      <div className="space-y-1.5">
        <Label htmlFor="upload-title">{t('voice.recorder.title')}</Label>
        <Input id="upload-title" value={title} maxLength={200} onChange={(e) => setTitle(e.target.value)} />
      </div>
      <Button
        type="button"
        className="w-full"
        onClick={() => void upload()}
        disabled={!file || !notebookId || tooBig || progress !== null}
      >
        {progress !== null ? <Loader2 className="h-4 w-4 animate-spin" /> : <Upload className="h-4 w-4" />}
        {progress !== null
          ? t('voice.recorder.uploading', { percent: Math.round(progress * 100) })
          : t('voice.recorder.upload')}
      </Button>
    </div>
  )
}

export default function RecordPage() {
  const { t } = useTranslation()
  const { data: status } = useVoiceStatus()
  const [notebookId, setNotebookId] = useState<string | null>(null)
  const [kind, setKind] = useState<RecordingKind>('meeting')

  return (
    <AppShell>
      <div className="flex-1 overflow-y-auto">
        <div className="mx-auto w-full max-w-2xl space-y-4 p-4 sm:p-6">
          <div>
            <h1 className="font-display text-2xl font-bold tracking-tight">{t('voice.recorder.pageTitle')}</h1>
            <p className="text-sm text-muted-foreground">{t('voice.recorder.pageDescription')}</p>
          </div>

          {status && !status.stt && (
            <div className="rounded-md bg-warn-tint p-3 text-sm text-warn" role="status">
              {t('voice.errors.noSttModel')}
            </div>
          )}

          <Card>
            <CardContent className="space-y-4 pt-6">
              <NotebookPicker value={notebookId} onChange={setNotebookId} id="record-notebook" />

              <RadioGroup
                value={kind}
                onValueChange={(value) => setKind(value as RecordingKind)}
                className="grid gap-2 sm:grid-cols-2"
              >
                <Label className="flex cursor-pointer items-start gap-2 rounded-md border p-3 font-normal">
                  <RadioGroupItem value="meeting" className="mt-0.5" />
                  <span>
                    <span className="block font-medium">{t('voice.recorder.kindMeeting')}</span>
                    <span className="block text-xs text-muted-foreground">{t('voice.recorder.kindMeetingHint')}</span>
                  </span>
                </Label>
                <Label className="flex cursor-pointer items-start gap-2 rounded-md border p-3 font-normal">
                  <RadioGroupItem value="note" className="mt-0.5" />
                  <span>
                    <span className="block font-medium">{t('voice.recorder.kindNote')}</span>
                    <span className="block text-xs text-muted-foreground">{t('voice.recorder.kindNoteHint')}</span>
                  </span>
                </Label>
              </RadioGroup>

              <Tabs defaultValue="record">
                <TabsList className="grid w-full grid-cols-2">
                  <TabsTrigger value="record" className="gap-1">
                    <Mic className="h-4 w-4" />
                    {t('voice.recorder.tabRecord')}
                  </TabsTrigger>
                  <TabsTrigger value="upload" className="gap-1">
                    <Upload className="h-4 w-4" />
                    {t('voice.recorder.tabUpload')}
                  </TabsTrigger>
                </TabsList>
                <TabsContent value="record" className="pt-3">
                  <RecorderPanel notebookId={notebookId} kind={kind} />
                </TabsContent>
                <TabsContent value="upload" className="pt-3">
                  <UploadRecording notebookId={notebookId} kind={kind} />
                </TabsContent>
              </Tabs>
              <p className="text-xs text-muted-foreground">{t('voice.recorder.privacyHint')}</p>
            </CardContent>
          </Card>

          <Card>
            <CardHeader className="pb-2">
              <CardTitle className="text-base">{t('voice.recordings.recent')}</CardTitle>
            </CardHeader>
            <CardContent>
              <RecordingList notebookId={notebookId} />
            </CardContent>
          </Card>
        </div>
      </div>
    </AppShell>
  )
}
