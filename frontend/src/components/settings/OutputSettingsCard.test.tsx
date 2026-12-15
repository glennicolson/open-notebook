import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'

import type { OutputSettings, SandboxStatus } from '@/lib/types/artifacts'
import { OutputSettingsCard } from './OutputSettingsCard'

const update = vi.fn()
const build = vi.fn()
let settings: OutputSettings
let sandbox: SandboxStatus

vi.mock('@/lib/hooks/use-artifacts', () => ({
  useOutputSettings: () => ({ data: settings }),
  useUpdateOutputSettings: () => ({ mutate: update, isPending: false }),
  useSandboxStatus: () => ({ data: sandbox }),
  useBuildSandbox: () => ({ mutate: build, isPending: false }),
}))

const sandboxSwitch = () => screen.getByRole('checkbox', { name: 'outputs.settings.sandboxLabel' })
const buildButton = () => screen.getByRole('button', { name: /outputs\.settings\.(re)?build/ })

describe('OutputSettingsCard', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    settings = { sandbox_enabled: false, image_size: '1024x1024', image_quality: 'auto' }
    sandbox = { enabled: false, docker_available: true, image: 'sandbox-image:1', image_ready: false, build_status: null }
  })

  it('shows the default image size and quality and the risk', () => {
    render(<OutputSettingsCard />)
    expect(screen.getByLabelText('outputs.settings.defaultImageSize')).toHaveTextContent('outputs.generate.sizeSquare')
    expect(screen.getByLabelText('outputs.settings.defaultImageQuality')).toHaveTextContent('outputs.generate.qualityAuto')
    expect(screen.getByText('outputs.settings.sandboxWarning')).toBeInTheDocument()
  })

  it('asks for confirmation before running AI-written code', () => {
    update.mockImplementation((_changes, options) => options?.onSettled?.())
    render(<OutputSettingsCard />)
    fireEvent.click(sandboxSwitch())
    expect(update).not.toHaveBeenCalled()

    expect(screen.getByRole('alertdialog')).toHaveTextContent('outputs.settings.confirmTitle')
    fireEvent.click(screen.getByRole('button', { name: 'outputs.settings.confirm' }))
    expect(update.mock.calls[0][0]).toEqual({ sandbox_enabled: true })
  })

  it('does not enable when the confirmation is cancelled', () => {
    render(<OutputSettingsCard />)
    fireEvent.click(sandboxSwitch())
    fireEvent.click(screen.getByRole('button', { name: 'common.cancel' }))
    expect(update).not.toHaveBeenCalled()
  })

  it('turns the sandbox off without asking', () => {
    settings = { ...settings, sandbox_enabled: true }
    render(<OutputSettingsCard />)
    fireEvent.click(sandboxSwitch())
    expect(update).toHaveBeenCalledWith({ sandbox_enabled: false })
  })

  it('builds the sandbox image when Docker is reachable', () => {
    render(<OutputSettingsCard />)
    expect(screen.getByText('outputs.settings.dockerReachable')).toBeInTheDocument()
    expect(screen.getByText('outputs.settings.imageMissing')).toBeInTheDocument()
    fireEvent.click(buildButton())
    expect(build).toHaveBeenCalled()
  })

  it('cannot build without Docker, and shows a failed build', () => {
    sandbox = { ...sandbox, docker_available: false, build_status: 'failed', build_message: 'pull access denied' }
    render(<OutputSettingsCard />)
    expect(screen.getByText('outputs.settings.dockerUnreachable')).toBeInTheDocument()
    expect(screen.getByText('outputs.settings.buildFailed')).toBeInTheDocument()
    expect(screen.getByText('pull access denied')).toBeInTheDocument()
    expect(buildButton()).toBeDisabled()
  })

  it('shows a running build and does not start another', () => {
    sandbox = { ...sandbox, build_status: 'running' }
    render(<OutputSettingsCard />)
    expect(screen.getByText('outputs.settings.building')).toBeInTheDocument()
    expect(buildButton()).toBeDisabled()
  })
})
