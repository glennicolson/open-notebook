/**
 * Flow builder form state <-> the API's flow steps.
 *
 * A tool step's arguments are edited as JSON text; text fields may use the
 * placeholders the server fills in (input, last, stepN).
 */

export type FlowStepType = 'prompt' | 'tool'

export interface FlowStepDraft {
  key: string
  type: FlowStepType
  label: string
  prompt: string
  tool: string
  argsText: string
}

export interface ApiFlowStep {
  type: FlowStepType
  label?: string | null
  prompt?: string | null
  tool?: string | null
  args?: Record<string, unknown> | null
}

export type StepProblem = 'prompt' | 'tool' | 'args'

let counter = 0
const nextKey = () => `step-${Date.now().toString(36)}-${(counter += 1)}`

export function newStep(type: FlowStepType = 'prompt'): FlowStepDraft {
  return { key: nextKey(), type, label: '', prompt: '', tool: '', argsText: '{}' }
}

export function fromApiSteps(steps: ApiFlowStep[]): FlowStepDraft[] {
  return steps.map((step) => ({
    key: nextKey(),
    type: step.type,
    label: step.label ?? '',
    prompt: step.prompt ?? '',
    tool: step.tool ?? '',
    argsText: JSON.stringify(step.args ?? {}, null, 2),
  }))
}

/** API steps, or the first problem (0-based step index and what is wrong). */
export function toApiSteps(
  drafts: FlowStepDraft[]
): { steps: ApiFlowStep[] } | { problem: { index: number; field: StepProblem } } {
  const steps: ApiFlowStep[] = []
  for (const [index, draft] of drafts.entries()) {
    const label = draft.label.trim() || null
    if (draft.type === 'prompt') {
      if (!draft.prompt.trim()) return { problem: { index, field: 'prompt' } }
      steps.push({ type: 'prompt', label, prompt: draft.prompt })
      continue
    }
    if (!draft.tool) return { problem: { index, field: 'tool' } }
    let args: unknown
    try {
      args = draft.argsText.trim() ? JSON.parse(draft.argsText) : {}
    } catch {
      return { problem: { index, field: 'args' } }
    }
    if (!args || typeof args !== 'object' || Array.isArray(args)) {
      return { problem: { index, field: 'args' } }
    }
    steps.push({ type: 'tool', label, tool: draft.tool, args: args as Record<string, unknown> })
  }
  return { steps }
}

/** Arguments skeleton for a tool from its JSON schema (required fields). */
export function argsTemplate(parameters: Record<string, unknown> | undefined): string {
  const properties = (parameters?.properties ?? {}) as Record<string, { type?: string }>
  const required = new Set(Array.isArray(parameters?.required) ? (parameters?.required as string[]) : [])
  const skeleton: Record<string, unknown> = {}
  for (const [name, spec] of Object.entries(properties)) {
    if (!required.has(name)) continue
    skeleton[name] =
      spec?.type === 'integer' || spec?.type === 'number'
        ? 0
        : spec?.type === 'boolean'
          ? false
          : spec?.type === 'array'
            ? []
            : ''
  }
  return JSON.stringify(skeleton, null, 2)
}

export function moveStep(drafts: FlowStepDraft[], index: number, delta: -1 | 1): FlowStepDraft[] {
  const target = index + delta
  if (target < 0 || target >= drafts.length) return drafts
  const copy = drafts.slice()
  ;[copy[index], copy[target]] = [copy[target], copy[index]]
  return copy
}
