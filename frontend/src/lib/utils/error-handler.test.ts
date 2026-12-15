import { describe, expect, it } from 'vitest'
import { AxiosError, AxiosHeaders } from 'axios'
import { getApiErrorKey, getApiErrorMessage, isForbiddenError } from './error-handler'

const t = (key: string) => `t:${key}`

describe('getApiErrorMessage', () => {
  // Insight generation on a source with no text (#1394): the API's 400 detail
  // and the worker's failure message both map to one translated string.
  it.each(['Source has no text content', 'There is no text content to transform'])(
    'maps %j to the translated empty-source message',
    (detail) => {
      expect(getApiErrorMessage(detail, t, 'common.error')).toBe('t:apiErrors.sourceHasNoText')
    }
  )

  // Credential saves refused under the public example encryption key: the
  // API message starts with a fixed sentence and continues with instructions.
  it('maps the placeholder-encryption-key refusal to its translated message', () => {
    const detail =
      'OPEN_NOTEBOOK_ENCRYPTION_KEY is still the public example value ' +
      '(change-me-to-a-secret-string), so a credential saved now could be decrypted by anyone.'
    expect(getApiErrorMessage(detail, t, 'common.error')).toBe(
      't:credentialSafety.placeholderKeyRefused'
    )
  })

  it('falls back to the given key when there is no server detail', () => {
    // SourceDetailContent passes '' for a network error with no response.
    expect(getApiErrorMessage('', t, 'common.error')).toBe('t:common.error')
  })

  it('returns an unmapped server detail as is', () => {
    expect(getApiErrorMessage('Something specific', t, 'common.error')).toBe('Something specific')
  })
})

function apiError(status: number, detail: string) {
  const headers = new AxiosHeaders()
  return new AxiosError('failed', String(status), undefined, undefined, {
    status,
    statusText: '',
    headers,
    config: { headers },
    data: { detail },
  })
}

describe('a refusal (403)', () => {
  it("passes the API's own sentence through", () => {
    const error = apiError(403, 'Viewers can read this notebook but not change it.')
    expect(isForbiddenError(error)).toBe(true)
    expect(getApiErrorKey(error)).toBe('Viewers can read this notebook but not change it.')
  })

  it('still maps a known message', () => {
    expect(getApiErrorKey(apiError(403, 'Notebook not found'))).toBe('apiErrors.notebookNotFound')
  })

  it('is not a refusal for other statuses', () => {
    expect(isForbiddenError(apiError(404, 'x'))).toBe(false)
    expect(isForbiddenError(new Error('x'))).toBe(false)
  })
})
