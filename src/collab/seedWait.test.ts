import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import * as Y from 'yjs'

// Fake room and storage, so each test decides when they answer.
const h = vi.hoisted(() => ({ provider: null as any, idbSynced: true }))

vi.mock('y-websocket', () => ({
  WebsocketProvider: class {
    wsconnected = false
    awareness = { clientID: 1, setLocalStateField() {}, getStates: () => new Map(), on() {} }
    private syncCbs: ((synced: boolean) => void)[] = []
    constructor() {
      h.provider = this
    }
    on(event: string, cb: (synced: boolean) => void) {
      if (event === 'sync') this.syncCbs.push(cb)
    }
    sync(value: boolean) {
      this.syncCbs.forEach((cb) => cb(value))
    }
    destroy() {}
  },
}))
vi.mock('y-indexeddb', () => ({
  IndexeddbPersistence: class {
    whenSynced = h.idbSynced ? Promise.resolve() : new Promise(() => {})
    destroy() {
      return Promise.resolve()
    }
  },
}))

import { connectDossier, disconnectAll } from './dossierTransport'

describe('waiting for the room before seeding', () => {
  const onReady = vi.fn()
  const onSlow = vi.fn()

  async function open(online: boolean) {
    vi.stubGlobal('navigator', { onLine: online })
    connectDossier(new Y.Doc(), 'd1', onReady, onSlow)
    await vi.dynamicImportSettled()
    await vi.advanceTimersByTimeAsync(0)
  }
  const seconds = (n: number) => vi.advanceTimersByTimeAsync(n * 1000)

  beforeEach(() => {
    vi.useFakeTimers()
    vi.stubGlobal('WebSocket', class {})
    vi.stubGlobal('indexedDB', {})
    vi.stubGlobal('location', { protocol: 'https:', host: 'test' })
    h.idbSynced = true
    onReady.mockClear()
    onSlow.mockClear()
  })
  afterEach(() => {
    disconnectAll()
    vi.useRealTimers()
    vi.unstubAllGlobals()
  })

  it('does not seed during a cold start, only once the room has synced', async () => {
    await open(true)
    await seconds(70)
    expect(onReady).not.toHaveBeenCalled()
    expect(onSlow).toHaveBeenCalledTimes(1)
    h.provider.wsconnected = true
    await seconds(14)
    expect(onReady).not.toHaveBeenCalled()
    h.provider.sync(true)
    expect(onReady).toHaveBeenCalledTimes(1)
    await seconds(200)
    expect(onReady).toHaveBeenCalledTimes(1)
  })

  it('a connection made just before the limit still gets its full time to sync', async () => {
    await open(true)
    await seconds(88)
    h.provider.wsconnected = true
    await seconds(14)
    expect(onReady).not.toHaveBeenCalled()
    await seconds(1)
    expect(onReady).toHaveBeenCalledTimes(1)
  })

  it('does not report a quick sync as slow', async () => {
    await open(true)
    h.provider.sync(true)
    await seconds(5)
    expect(onReady).toHaveBeenCalledTimes(1)
    expect(onSlow).not.toHaveBeenCalled()
  })

  it('ignores the sync=false of a dropped socket', async () => {
    await open(true)
    h.provider.sync(false)
    await seconds(10)
    expect(onReady).not.toHaveBeenCalled()
  })

  it('seeds after 4 seconds when the browser is offline', async () => {
    await open(false)
    await seconds(3)
    expect(onReady).not.toHaveBeenCalled()
    await seconds(1)
    expect(onReady).toHaveBeenCalledTimes(1)
  })

  it('gives up on an unreachable server after 90 seconds', async () => {
    await open(true)
    await seconds(89)
    expect(onReady).not.toHaveBeenCalled()
    await seconds(1)
    expect(onReady).toHaveBeenCalledTimes(1)
  })

  it('does not let hanging storage block a synced room', async () => {
    h.idbSynced = false
    await open(true)
    h.provider.sync(true)
    expect(onReady).not.toHaveBeenCalled()
    await seconds(4)
    expect(onReady).toHaveBeenCalledTimes(1)
  })

  it('never seeds a dossier that was disconnected while waiting', async () => {
    await open(true)
    disconnectAll()
    h.provider.sync(true)
    await seconds(200)
    expect(onReady).not.toHaveBeenCalled()
  })
})
