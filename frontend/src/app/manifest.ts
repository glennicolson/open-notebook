import type { MetadataRoute } from 'next'

/**
 * Web app manifest: makes Open Notebook installable on phones and desktops
 * and lets the installed app receive links, text and files shared to it
 * (the service worker in public/sw.js takes the shared POST, see ADR-040).
 */
export default function manifest(): MetadataRoute.Manifest {
  return {
    id: '/',
    name: 'Open Notebook',
    short_name: 'Notebook',
    description: 'Privacy-focused research and knowledge management',
    start_url: '/notebooks',
    scope: '/',
    display: 'standalone',
    orientation: 'any',
    background_color: '#f5f5f2',
    theme_color: '#0e1728',
    categories: ['education', 'productivity'],
    icons: [
      { src: '/icons/icon-96.png', sizes: '96x96', type: 'image/png' },
      { src: '/icons/icon-192.png', sizes: '192x192', type: 'image/png', purpose: 'any' },
      { src: '/icons/icon-512.png', sizes: '512x512', type: 'image/png', purpose: 'any' },
      {
        src: '/icons/icon-maskable-512.png',
        sizes: '512x512',
        type: 'image/png',
        purpose: 'maskable',
      },
    ],
    shortcuts: [
      { name: 'Quick capture', short_name: 'Capture', url: '/capture', icons: [{ src: '/icons/icon-96.png', sizes: '96x96' }] },
      { name: 'Record', short_name: 'Record', url: '/record', icons: [{ src: '/icons/icon-96.png', sizes: '96x96' }] },
      { name: 'Ask', short_name: 'Ask', url: '/search', icons: [{ src: '/icons/icon-96.png', sizes: '96x96' }] },
    ],
    share_target: {
      action: '/share-target',
      method: 'POST',
      enctype: 'multipart/form-data',
      params: {
        title: 'title',
        text: 'text',
        url: 'url',
        files: [
          {
            name: 'files',
            accept: ['image/*', 'audio/*', 'video/*', 'application/pdf', 'text/*', '.md', '.docx', '.pptx', '.xlsx', '.epub'],
          },
        ],
      },
    },
  }
}
