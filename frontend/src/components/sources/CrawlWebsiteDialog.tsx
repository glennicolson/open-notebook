'use client'

import { useState } from 'react'
import { Loader2 } from 'lucide-react'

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
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { RadioGroup, RadioGroupItem } from '@/components/ui/radio-group'
import { useCrawlWebsite } from '@/lib/hooks/use-sources-batch'
import { useTranslation } from '@/lib/hooks/use-translation'

interface CrawlWebsiteDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  notebookId: string
}

const clamp = (value: number, min: number, max: number, fallback: number) =>
  Number.isFinite(value) ? Math.min(max, Math.max(min, value)) : fallback

/** Read a site, following its links up to a depth and a page cap. */
export function CrawlWebsiteDialog({ open, onOpenChange, notebookId }: CrawlWebsiteDialogProps) {
  const { t } = useTranslation()
  const crawl = useCrawlWebsite(notebookId)
  const [url, setUrl] = useState('')
  const [depth, setDepth] = useState(1)
  const [maxPages, setMaxPages] = useState(20)
  const [sameSection, setSameSection] = useState(true)
  const [delay, setDelay] = useState(1)
  const [mode, setMode] = useState<'pages' | 'combined'>('pages')

  const urlValid = /^https?:\/\/\S+$/i.test(url.trim())

  const submit = () => {
    if (!urlValid) return
    crawl.mutate(
      {
        url: url.trim(),
        max_depth: clamp(depth, 0, 5, 1),
        max_pages: clamp(maxPages, 1, 200, 20),
        same_section: sameSection,
        delay_seconds: clamp(delay, 0.5, 60, 1),
        mode,
      },
      {
        onSuccess: () => {
          setUrl('')
          onOpenChange(false)
        },
      }
    )
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-lg">
        <DialogHeader>
          <DialogTitle>{t('sourcesBatch.crawlTitle')}</DialogTitle>
          <DialogDescription>{t('sourcesBatch.crawlDesc')}</DialogDescription>
        </DialogHeader>

        <div className="space-y-4">
          <div className="space-y-1">
            <Label htmlFor="crawl-url">{t('sourcesBatch.crawlUrl')}</Label>
            <Input
              id="crawl-url"
              type="url"
              placeholder="https://example.com/docs/"
              value={url}
              onChange={(event) => setUrl(event.target.value)}
            />
          </div>
          <div className="grid grid-cols-3 gap-3">
            <div className="space-y-1">
              <Label htmlFor="crawl-depth">{t('sourcesBatch.crawlDepth')}</Label>
              <Input
                id="crawl-depth"
                type="number"
                min={0}
                max={5}
                value={depth}
                onChange={(event) => setDepth(Number(event.target.value))}
              />
            </div>
            <div className="space-y-1">
              <Label htmlFor="crawl-pages">{t('sourcesBatch.crawlMaxPages')}</Label>
              <Input
                id="crawl-pages"
                type="number"
                min={1}
                max={200}
                value={maxPages}
                onChange={(event) => setMaxPages(Number(event.target.value))}
              />
            </div>
            <div className="space-y-1">
              <Label htmlFor="crawl-delay">{t('sourcesBatch.crawlDelay')}</Label>
              <Input
                id="crawl-delay"
                type="number"
                min={0.5}
                max={60}
                step={0.5}
                value={delay}
                onChange={(event) => setDelay(Number(event.target.value))}
              />
            </div>
          </div>
          <div className="flex items-start gap-2">
            <Checkbox
              id="crawl-same-section"
              checked={sameSection}
              onCheckedChange={(checked) => setSameSection(checked === true)}
            />
            <div className="space-y-0.5">
              <Label htmlFor="crawl-same-section">{t('sourcesBatch.crawlSameSection')}</Label>
              <p className="text-xs text-muted-foreground">{t('sourcesBatch.crawlSameSectionHint')}</p>
            </div>
          </div>
          <div className="space-y-2">
            <Label>{t('sourcesBatch.crawlMode')}</Label>
            <RadioGroup value={mode} onValueChange={(value) => setMode(value as 'pages' | 'combined')}>
              <div className="flex items-center gap-2">
                <RadioGroupItem id="crawl-mode-pages" value="pages" />
                <Label htmlFor="crawl-mode-pages" className="font-normal">
                  {t('sourcesBatch.crawlModePages')}
                </Label>
              </div>
              <div className="flex items-center gap-2">
                <RadioGroupItem id="crawl-mode-combined" value="combined" />
                <Label htmlFor="crawl-mode-combined" className="font-normal">
                  {t('sourcesBatch.crawlModeCombined')}
                </Label>
              </div>
            </RadioGroup>
          </div>
        </div>

        <DialogFooter>
          <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
            {t('common.cancel')}
          </Button>
          <Button type="button" onClick={submit} disabled={!urlValid || crawl.isPending}>
            {crawl.isPending ? <Loader2 className="mr-2 h-4 w-4 animate-spin" /> : null}
            {t('sourcesBatch.crawlStart')}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
