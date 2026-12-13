import type { AxiosResponse } from 'axios'

import apiClient from './client'
import type { QuizAttempt, Rating, StudyCard, StudyStats, StudySummary } from '@/lib/types/study'

/** Minutes east of UTC: the server uses it to decide where a day starts. */
export const tzOffset = () => -new Date().getTimezoneOffset()

export const studyApi = {
  summary: async () => (await apiClient.get<StudySummary>('/study/summary', { params: { tz_offset: tzOffset() } })).data,
  stats: async (notebookId?: string, days = 30) =>
    (await apiClient.get<StudyStats>('/study/stats', { params: { notebook_id: notebookId, days, tz_offset: tzOffset() } })).data,
  cards: async (params: { notebook_id?: string; artifact_id?: string }) =>
    (await apiClient.get<StudyCard[]>('/study/cards', { params })).data,
  queue: async (notebookId?: string, limit = 20) =>
    (await apiClient.get<StudyCard[]>('/study/queue', { params: { notebook_id: notebookId, limit, tz_offset: tzOffset() } })).data,
  createCard: async (data: { notebook_id: string; front: string; back: string }) =>
    (await apiClient.post<StudyCard>('/study/cards', data)).data,
  updateCard: async (id: string, data: Partial<Pick<StudyCard, 'front' | 'back' | 'tags' | 'suspended'>>) =>
    (await apiClient.put<StudyCard>(`/study/cards/${id}`, data)).data,
  deleteCard: async (id: string) => {
    await apiClient.delete(`/study/cards/${id}`)
  },
  review: async (id: string, rating: Rating) =>
    (await apiClient.post<StudyCard>(`/study/cards/${id}/review`, { rating, tz_offset: tzOffset() })).data,
  exportCards: async (notebookId: string, format: 'apkg' | 'csv'): Promise<AxiosResponse<Blob>> =>
    apiClient.get('/study/export', { params: { notebook_id: notebookId, format }, responseType: 'blob' }),
  submitQuiz: async (artifactId: string, answers: Array<{ index: number; response: string }>) =>
    (await apiClient.post<QuizAttempt>('/study/quiz-attempts', { artifact_id: artifactId, answers })).data,
  quizAttempts: async (artifactId: string) =>
    (await apiClient.get<QuizAttempt[]>('/study/quiz-attempts', { params: { artifact_id: artifactId } })).data,
}
