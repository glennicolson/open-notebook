// Featured notebooks, the gallery, notebook copies and nested folders
// (api/routers/gallery.py, api/routers/organization.py; ADR-044).
// Hand-written to match the API models until the generated types are refreshed.
import type { Collection } from '@/lib/types/organization'

export interface FeaturedNotebook {
  notebook_id: string
  name: string
  description: string
  owner_name: string
  featured_at: string | null
  source_count: number
  note_count: number
}

export interface GalleryEntry {
  id: string
  notebook_id: string
  notebook_name: string
  title: string
  summary: string
  pinned: boolean
  hidden: boolean
  position: number
  published_by: string
  published_at: string | null
  link_alive: boolean
  url_path: string | null
}

export interface GalleryResponse {
  featured: FeaturedNotebook[]
  entries: GalleryEntry[]
  public_enabled: boolean
  public_title: string
  can_copy: boolean
  is_admin: boolean
}

export interface NotebookGalleryStatus {
  notebook_id: string
  featured: boolean
  entry: GalleryEntry | null
  can_manage: boolean
  can_copy: boolean
  public_enabled: boolean
}

export interface PublishRequest {
  title?: string
  summary?: string
}

export interface DuplicateRequest {
  name?: string
  include_chats?: boolean
}

export interface DuplicateResponse {
  notebook_id: string
  name: string
  sources: number
  notes: number
  artifacts: number
  chat_sessions: number
  files: number
}

export interface GallerySettings {
  public_enabled: boolean
  title: string
}

export interface CurateRequest {
  pinned?: boolean
  hidden?: boolean
  position?: number
}

export interface AdminGalleryResponse {
  settings: GallerySettings
  entries: GalleryEntry[]
  featured: FeaturedNotebook[]
}

export interface PublicGalleryEntry {
  title: string
  summary: string
  notebook_name: string
  pinned: boolean
  url_path: string
}

export interface PublicGalleryResponse {
  title: string
  entries: PublicGalleryEntry[]
}

/** A collection is a folder: it may sit inside another one. */
export type Folder = Collection & {
  parent_id?: string | null
  position?: number
}

export interface FolderPathEntry {
  id: string
  name: string
}
