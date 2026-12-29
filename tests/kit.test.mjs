import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { createHash } from 'node:crypto'
import { version, client, partSession, assembly, measurePart, measureAssembly, tools, runTool,
  exportChecked, verifyDelivery } from '../kit/tools/kontur100.mjs'
import { poses, layout, hits } from '../kit/consumer/case99.mjs'
import { runOwned } from '../kit/tools/kompas/host96.mjs'
import { operationCount } from '../kit/tools/kompas/compat.mjs'

const read = file => readFileSync(new URL('../kit/' + file, import.meta.url))
const sha = file => createHash('sha256').update(read(file)).digest('hex')

test('all seventeen command modules ship and the entry point rejects unknown commands', () => {
  const expected=['accept','capture','components','handoff','insert_joint','inspector','motion','printcheck','product','requirements','reverse','sheet','slicer','stepdiff','tolerance','toolpath','viewer']
  assert.deepEqual(Object.keys(tools).sort(),expected)
  for (const name of expected) assert.ok(read('tools/'+name+'.py').length)
  assert.throws(()=>runTool('../other',[]),TypeError)
  assert.throws(()=>runTool('motion','card.json'),TypeError)
})

test('all listed files match the RC checksums and the consumer lock', () => {
  const sums = JSON.parse(read('SHA256SUMS.json'))
  assert.ok(Object.keys(sums).length > 60)
  for (const [file, hash] of Object.entries(sums)) assert.equal(sha(file), hash, file)
  assert.equal(version, '1.13.0')
  assert.equal(read('VERSION').toString().trim(), version)
  assert.equal(JSON.parse(read('consumer/kontur.lock.json')).sha256, sha('releases/' + version + '.json'))
})

test('the public entry exposes the modeling and verification functions', () => {
  for (const fn of [partSession, assembly, measurePart, measureAssembly, exportChecked, verifyDelivery])
    assert.equal(typeof fn, 'function')
})

test('the MCP version guard accepts only pinned versions with contract 1.0 on a mock transport', async () => {
  const mock = (server_version, contract_version = '1.0') => async name => {
    assert.equal(name, 'kompas_capabilities')
    return { structuredContent: { status: 'succeeded', contract_version, result: { server_version } } }
  }
  await client(mock('0.21.1'), 'mock')
  await client(mock('0.24.0'), 'mock')
  await client(mock('0.25.0'), 'mock')
  await assert.rejects(client(mock('0.25.0', '2.0'), 'mock'), /KompasMCP/)
  for (const v of ['0.26.0', '0.24.1', '0.22.0', '', '0.24.0-dev', undefined])
    await assert.rejects(client(mock(v), 'mock'), /KompasMCP/)
  await assert.rejects(client(mock('0.24.0', '2.0'), 'mock'), /KompasMCP/)
})

test('the example specifies two collision controls and a return to the start', () => {
  assert.equal(Object.keys(poses).length, 7)
  assert.deepEqual(Object.keys(poses).filter(key => hits(key).length), ['front', 'rear'])
  assert.deepEqual(layout(poses.back), layout(poses.home))
  for (const z of Object.values(poses)) {
    const rows = layout(z)
    assert.equal(rows.length, 4)
    assert.deepEqual(rows.filter(row => !row.fixed).map(row => row.transform.origin_mm), [[0, 0, z]])
  }
})

test('only known schema inventories are accepted', () => {
  assert.equal(operationCount('0.24.0'), 149)
  assert.equal(operationCount('0.21.1'), 144)
  assert.equal(operationCount('0.25.0'), 150)
  assert.equal(operationCount('0.26.0'), undefined)
})

function fakeHost(state, overrides = {}, version = '0.24.0') {
  const calls = []
  const status = { host_pid: 7, session_state: state, can_acquire: true,
    operations_needing_reconciliation: 0, this_host: { owns_session: false,
      document_state_unknown: false, active_calls: 0, releasing: false }, ...overrides }
  const invoke = async name => {
    calls.push(name)
    if (name === 'kompas_acquire_session') throw Error('acquire reached')
    const result = name === 'kompas_session_status' ? status :
      { host_pid: 7, server_version: version, writable_roots: [process.cwd()] }
    return { structuredContent: { status: 'succeeded', contract_version: '1.0', result } }
  }
  return { invoke, calls, paths: { folder: process.cwd() }, pid: 7, serverVersion: '0.24.0' }
}

test('fresh and previously released sessions both reach the acquisition check', async () => {
  for (const state of ['free', 'released']) {
    const host = fakeHost(state)
    await assert.rejects(runOwned(host, null, () => true), /acquire reached/)
    assert.equal(host.calls.at(-1), 'kompas_acquire_session')
  }
})

test('no acquisition with busy CAD, conflicting owner, unverified status or changed version', async () => {
  for (const host of [fakeHost('owned'), fakeHost('unknown'), fakeHost('free', { can_acquire: false }),
      fakeHost('released', { operations_needing_reconciliation: 1 }), fakeHost('free', { host_pid: 8 }),
      fakeHost('free', {}, '0.21.1'), fakeHost('free', {}, '0.24.1')]) {
    await assert.rejects(runOwned(host, null, () => true), /SESSION_BUSY|MCP_VERSION/)
    assert(!host.calls.includes('kompas_acquire_session'))
  }
  const host = fakeHost('free')
  await assert.rejects(runOwned(host, null, () => false), /CAD_BUSY/)
  assert(!host.calls.includes('kompas_acquire_session'))
})

// Adapted from MarkinAndreyA, GitHub PR #1.
test('task rejection with a falsy reason survives CAD shutdown and session release', async t => {
  const { mkdtempSync, rmSync } = await import('node:fs')
  const { tmpdir } = await import('node:os')
  const { join } = await import('node:path')
  const folder = mkdtempSync(join(tmpdir(), 'kontur-owned-'))
  t.after(() => rmSync(folder, { recursive: true, force: true }))
  const host = fakeHost('free')
  host.paths.folder = folder
  host.stopped = () => false
  let state = 'free', failRelease = false
  const reply = result => ({ structuredContent: { status: 'succeeded', contract_version: '1.0', result } })
  host.invoke = async name => {
    switch (name) {
      case 'kompas_session_status':
        return reply({ host_pid: 7, session_state: state, can_acquire: state !== 'owned',
          operations_needing_reconciliation: 0, this_host: { owns_session: state === 'owned',
            generation: 1, active_calls: 0, document_state_unknown: false, releasing: false } })
      case 'kompas_capabilities':
        return reply({ host_pid: 7, server_version: host.serverVersion, writable_roots: [folder] })
      case 'kompas_acquire_session':
        state = 'owned'
        return reply({ acquired: true, new_generation: true, generation: 1 })
      case 'kompas_connect':
        return reply({ ownership: 'launched', application_id: 'mock', process_id: 8,
          version: '24.0.0.0', visible: false, open_document_count: 0 })
      case 'kompas_disconnect':
        return reply({ disconnected: true, owned_instance_shutdown: { process_exited: true } })
      case 'kompas_release_session':
        if (failRelease) throw false
        state = 'released'
        return reply({ released: true, released_by_this_request: true })
      default: assert.fail(name)
    }
  }
  for (const reason of [undefined, null, false, 0, '']) {
    await assert.rejects(runOwned(host, () => Promise.reject(reason), () => true),
      e => e instanceof Error && e.cause === reason && e.proof.exited && e.proof.released)
  }
  const original = Error('primary')
  await assert.rejects(runOwned(host, () => { throw original }, () => true),
    e => e === original && e.proof.released)
  failRelease = true
  await assert.rejects(runOwned(host, () => 1, () => true),
    e => e.cause === false && e.proof.exited && !e.proof.released)
  state = 'free'
  await assert.rejects(runOwned(host, () => Promise.reject(0), () => true),
    e => e.cause === 0 && !!e.cleanup && !e.proof.released)
})
