/**
 * The two passkey ceremonies of the browser (WebAuthn), and the conversion
 * between the server's JSON (base64url text) and the binary values the
 * browser works with. Hand-written: it is small, and it keeps a dependency
 * out of the sign-in path.
 */

type Json = Record<string, unknown>

export type PasskeyErrorKind = 'unsupported' | 'cancelled' | 'duplicate' | 'failed'

export class PasskeyError extends Error {
  kind: PasskeyErrorKind

  constructor(kind: PasskeyErrorKind, message?: string) {
    super(message ?? kind)
    this.name = 'PasskeyError'
    this.kind = kind
  }
}

/** Browsers offer passkeys on https pages and on localhost only. */
export function passkeysSupported(): boolean {
  return (
    typeof window !== 'undefined' &&
    window.isSecureContext === true &&
    typeof window.PublicKeyCredential === 'function' &&
    typeof navigator.credentials?.create === 'function'
  )
}

export function base64urlToBuffer(value: string): ArrayBuffer {
  const base64 = value.replace(/-/g, '+').replace(/_/g, '/')
  const padded = base64 + '='.repeat((4 - (base64.length % 4)) % 4)
  const binary = atob(padded)
  const bytes = new Uint8Array(binary.length)
  for (let i = 0; i < binary.length; i += 1) {
    bytes[i] = binary.charCodeAt(i)
  }
  return bytes.buffer
}

export function bufferToBase64url(buffer: ArrayBuffer | null | undefined): string {
  if (!buffer) return ''
  const bytes = new Uint8Array(buffer)
  let binary = ''
  for (let i = 0; i < bytes.length; i += 1) {
    binary += String.fromCharCode(bytes[i])
  }
  return btoa(binary).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '')
}

function descriptors(value: unknown): PublicKeyCredentialDescriptor[] {
  if (!Array.isArray(value)) return []
  return value.map((entry: Json) => ({
    ...(entry as unknown as PublicKeyCredentialDescriptor),
    id: base64urlToBuffer(String(entry.id)),
  }))
}

function asPasskeyError(error: unknown): PasskeyError {
  if (error instanceof PasskeyError) return error
  // Read the fields rather than testing `instanceof Error`: a DOMException is
  // not one in every environment.
  const thrown = (error ?? {}) as { name?: unknown; message?: unknown }
  const name = typeof thrown.name === 'string' ? thrown.name : ''
  const message = typeof thrown.message === 'string' ? thrown.message : undefined
  // NotAllowedError covers "closed the prompt", "timed out" and "no passkey
  // for this site on this device": browsers do not say which.
  if (name === 'NotAllowedError' || name === 'AbortError') {
    return new PasskeyError('cancelled', message)
  }
  if (name === 'InvalidStateError') return new PasskeyError('duplicate', message)
  if (name === 'SecurityError' || name === 'NotSupportedError') {
    return new PasskeyError('unsupported', message)
  }
  return new PasskeyError('failed', message)
}

/** Registers a new passkey; `options` is the server's JSON, the result goes back to it. */
export async function createPasskey(options: Json): Promise<Json> {
  if (!passkeysSupported()) throw new PasskeyError('unsupported')
  const user = options.user as Json
  const publicKey = {
    ...options,
    challenge: base64urlToBuffer(String(options.challenge)),
    user: { ...user, id: base64urlToBuffer(String(user.id)) },
    excludeCredentials: descriptors(options.excludeCredentials),
  } as unknown as PublicKeyCredentialCreationOptions

  let credential: PublicKeyCredential | null
  try {
    credential = (await navigator.credentials.create({ publicKey })) as PublicKeyCredential | null
  } catch (error) {
    throw asPasskeyError(error)
  }
  if (!credential) throw new PasskeyError('cancelled')

  const response = credential.response as AuthenticatorAttestationResponse
  return {
    id: credential.id,
    rawId: bufferToBase64url(credential.rawId),
    type: credential.type,
    authenticatorAttachment: credential.authenticatorAttachment ?? undefined,
    clientExtensionResults: {},
    response: {
      clientDataJSON: bufferToBase64url(response.clientDataJSON),
      attestationObject: bufferToBase64url(response.attestationObject),
      transports: typeof response.getTransports === 'function' ? response.getTransports() : [],
    },
  }
}

/** Asks a registered passkey to answer the server's sign-in challenge. */
export async function getPasskey(options: Json, signal?: AbortSignal): Promise<Json> {
  if (!passkeysSupported()) throw new PasskeyError('unsupported')
  const publicKey = {
    ...options,
    challenge: base64urlToBuffer(String(options.challenge)),
    allowCredentials: descriptors(options.allowCredentials),
  } as unknown as PublicKeyCredentialRequestOptions

  let credential: PublicKeyCredential | null
  try {
    credential = (await navigator.credentials.get({ publicKey, signal })) as PublicKeyCredential | null
  } catch (error) {
    throw asPasskeyError(error)
  }
  if (!credential) throw new PasskeyError('cancelled')

  const response = credential.response as AuthenticatorAssertionResponse
  return {
    id: credential.id,
    rawId: bufferToBase64url(credential.rawId),
    type: credential.type,
    clientExtensionResults: {},
    response: {
      clientDataJSON: bufferToBase64url(response.clientDataJSON),
      authenticatorData: bufferToBase64url(response.authenticatorData),
      signature: bufferToBase64url(response.signature),
      userHandle: response.userHandle ? bufferToBase64url(response.userHandle) : undefined,
    },
  }
}
