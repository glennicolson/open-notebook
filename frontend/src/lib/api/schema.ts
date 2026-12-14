/**
 * The API's types, taken from its OpenAPI schema.
 *
 * `generated.ts` is written by `npm run generate:api` from `openapi.json`
 * (which `scripts/export_openapi.py` exports from the FastAPI app). Do not
 * edit either file by hand. Types in `src/lib/types/` are derived from these
 * helpers, so a renamed or retyped field in the API fails `tsc` here instead
 * of at runtime.
 */
import type { components } from './generated'

export type Schemas = components['schemas']

/**
 * A request body, as the API accepts it: a field with a default may be left
 * out, and a nullable field may be `null`.
 */
export type ApiRequest<Name extends keyof Schemas> = Schemas[Name]

/**
 * A response body, as the API sends it.
 *
 * The schema marks a response field with a default as optional, but FastAPI
 * serializes every field of a response model (no route sets
 * `response_model_exclude_unset` / `_none`), so each one is present. Fields
 * that can be `null` stay nullable.
 */
export type ApiResponse<Name extends keyof Schemas> = Present<Schemas[Name]>

/** `T` with no optional properties, at every depth. `null` is kept. */
export type Present<T> = T extends readonly (infer Item)[]
  ? Present<Item>[]
  : T extends object
    ? { [Key in keyof T]-?: Present<Exclude<T[Key], undefined>> }
    : T
