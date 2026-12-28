import {supported,operationCount} from './tools/kompas/compat.mjs'
import fs from 'node:fs'
import {dirname,join} from 'node:path'
import {createHash} from 'node:crypto'
import assert from 'node:assert/strict'
import {hostPaths} from './tools/kompas/host96.mjs'

if(process.argv[2]==='host'){
  const paths=hostPaths(),root=dirname(paths.host)
  const data=JSON.parse(fs.readFileSync(join(root,'release-manifest.json'),'utf8').replace(/^\uFEFF/,''))
  assert(supported(data.version),'Unsupported KompasMCP')
  if(paths.bundled)assert.equal(data.version,paths.bundledVersion)
  const pins={
    '0.24.0':'979eb48f7dee80ec759459233e623a19a735730a7146a21d490f1955d656eb4f',
    '0.25.0':'ce526f6bb5617f8b463a53028a919abfe151c47c62a28075272c749dbb45ac3f'
  }
  if(pins[data.version]){
    const hash=createHash('sha256').update(fs.readFileSync(join(root,'release-manifest.json'))).digest('hex')
    assert.equal(hash,pins[data.version],'MCP manifest')
  }
  assert.equal(Object.keys(data.own_assemblies).length,7)
  for(const [name,sha] of Object.entries(data.own_assemblies)){
    assert.equal(createHash('sha256').update(fs.readFileSync(join(root,name))).digest('hex'),sha.toLowerCase(),name)
  }
  const schemas=fs.readdirSync(join(root,'schemas')).filter(f=>/^kompas_.*\.json$/.test(f))
  assert.equal(schemas.length,operationCount(data.version))
  assert.equal(schemas.length,data.operations_count)
  if(pins[data.version])assert.deepEqual(schemas.sort(),data.tools.map(op=>op+'.json').sort(),'MCP inventory')
  // hostPaths verifies both root lists and the writable sandbox independently.
  console.log(JSON.stringify({mcp:data.version,localMcp:paths.bundled,schemas:schemas.length,assemblies:7,
    writable:paths.roots.length,exports:paths.exports.length}))
}else{
  assert.equal(process.argv[2],'sdk')
  const {searchSDK}=await import('./consumer/kontur.mjs')
  assert(/\[sdk\]/.test(searchSDK('ILineDimension')))
  console.log(JSON.stringify({sdk:'query OK'}))
}
