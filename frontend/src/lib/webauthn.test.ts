import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  base64urlToBuffer,
  bufferToBase64url,
  createPasskey,
  getPasskey,
  PasskeyError,
  passkeysSupported,
} from './webauthn'

function bytes(...values: number[]): ArrayBuffer {
  return new Uint8Array(values).buffer
}

function browserWithPasskeys(credentials: Partial<CredentialsContainer>) {
  vi.stubGlobal('isSecureContext', true)
  vi.stubGlobal('PublicKeyCredential', function PublicKeyCredential() {})
  vi.stubGlobal('navigator', { ...navigator, credentials })
}

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('base64url', () => {
  it('round-trips bytes without padding or URL-unsafe characters', () => {
    const buffer = bytes(251, 255, 254, 0, 1, 2, 3)
    const text = bufferToBase64url(buffer)
    expect(text).toBe('-__-AAECAw')
    expect(new Uint8Array(base64urlToBuffer(text))).toEqual(new Uint8Array(buffer))
  })

  it('reads every padding length', () => {
    for (const length of [1, 2, 3, 4, 5]) {
      const buffer = new Uint8Array(length).map((_, i) => i * 37 + 200).buffer
      expect(new Uint8Array(base64urlToBuffer(bufferToBase64url(buffer)))).toEqual(
        new Uint8Array(buffer)
      )
    }
    expect(bufferToBase64url(null)).toBe('')
  })
})

describe('passkeysSupported', () => {
  it('is false on a plain http page of another computer', () => {
    vi.stubGlobal('isSecureContext', false)
    vi.stubGlobal('PublicKeyCredential', function PublicKeyCredential() {})
    expect(passkeysSupported()).toBe(false)
  })

  it('is false in a browser without passkeys', () => {
    vi.stubGlobal('isSecureContext', true)
    vi.stubGlobal('PublicKeyCredential', undefined)
    expect(passkeysSupported()).toBe(false)
  })

  it('is true on a secure page of a browser with passkeys', () => {
    browserWithPasskeys({ create: vi.fn(), get: vi.fn() })
    expect(passkeysSupported()).toBe(true)
  })
})

describe('createPasskey', () => {
  const options = {
    rp: { id: 'notebook.example.com', name: 'Open Notebook' },
    user: { id: 'AQID', name: 'morgan', displayName: 'morgan' },
    challenge: 'BAUG',
    pubKeyCredParams: [{ type: 'public-key', alg: -7 }],
    excludeCredentials: [{ id: 'BwgJ', type: 'public-key', transports: ['internal'] }],
  }

  it('hands the browser binary values and returns text for the server', async () => {
    const create = vi.fn(async () => ({
      id: 'CgsM',
      rawId: bytes(10, 11, 12),
      type: 'public-key',
      authenticatorAttachment: 'platform',
      response: {
        clientDataJSON: bytes(1),
        attestationObject: bytes(2, 3),
        getTransports: () => ['internal'],
      },
    }))
    browserWithPasskeys({ create: create as never, get: vi.fn() })

    const result = await createPasskey(options)

    const sent = (create.mock.calls[0] as unknown as [{ publicKey: PublicKeyCredentialCreationOptions }])[0]
      .publicKey
    expect(new Uint8Array(sent.challenge as ArrayBuffer)).toEqual(new Uint8Array([4, 5, 6]))
    expect(new Uint8Array(sent.user.id as ArrayBuffer)).toEqual(new Uint8Array([1, 2, 3]))
    expect(new Uint8Array(sent.excludeCredentials![0].id as ArrayBuffer)).toEqual(
      new Uint8Array([7, 8, 9])
    )
    expect(sent.rp.id).toBe('notebook.example.com')
    expect(result).toEqual({
      id: 'CgsM',
      rawId: 'CgsM',
      type: 'public-key',
      authenticatorAttachment: 'platform',
      clientExtensionResults: {},
      response: { clientDataJSON: 'AQ', attestationObject: 'AgM', transports: ['internal'] },
    })
  })

  it.each([
    ['NotAllowedError', 'cancelled'],
    ['InvalidStateError', 'duplicate'],
    ['SecurityError', 'unsupported'],
    ['UnknownError', 'failed'],
  ])('names what went wrong in the browser: %s', async (name, kind) => {
    const create = vi.fn(async () => {
      throw new DOMException('refused', name)
    })
    browserWithPasskeys({ create: create as never, get: vi.fn() })
    await expect(createPasskey(options)).rejects.toMatchObject({ kind })
  })

  it('refuses without asking where passkeys cannot work', async () => {
    vi.stubGlobal('isSecureContext', false)
    await expect(createPasskey(options)).rejects.toBeInstanceOf(PasskeyError)
  })
})

describe('getPasskey', () => {
  it('converts the challenge and the answer', async () => {
    const get = vi.fn(async () => ({
      id: 'CgsM',
      rawId: bytes(10, 11, 12),
      type: 'public-key',
      response: {
        clientDataJSON: bytes(1),
        authenticatorData: bytes(2),
        signature: bytes(3),
        userHandle: null,
      },
    }))
    browserWithPasskeys({ create: vi.fn(), get: get as never })

    const result = await getPasskey({
      challenge: 'BAUG',
      rpId: 'notebook.example.com',
      allowCredentials: [{ id: 'BwgJ', type: 'public-key' }],
    })

    const sent = (get.mock.calls[0] as unknown as [{ publicKey: PublicKeyCredentialRequestOptions }])[0]
      .publicKey
    expect(new Uint8Array(sent.challenge as ArrayBuffer)).toEqual(new Uint8Array([4, 5, 6]))
    expect(new Uint8Array(sent.allowCredentials![0].id as ArrayBuffer)).toEqual(
      new Uint8Array([7, 8, 9])
    )
    expect(result.response).toEqual({
      clientDataJSON: 'AQ',
      authenticatorData: 'Ag',
      signature: 'Aw',
      userHandle: undefined,
    })
  })

  it('treats a closed prompt as cancelled', async () => {
    browserWithPasskeys({ create: vi.fn(), get: vi.fn(async () => null) as never })
    await expect(getPasskey({ challenge: 'BAUG' })).rejects.toMatchObject({ kind: 'cancelled' })
  })
})
