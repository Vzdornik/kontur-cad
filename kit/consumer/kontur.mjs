// One kit per Node process. Pin is relative to the consumer, never the shell CWD.
import fs from 'node:fs'
import {resolve,join,relative,isAbsolute} from 'node:path'
import {fileURLToPath,pathToFileURL} from 'node:url'
import {createHash} from 'node:crypto'
import assert from 'node:assert/strict'

const pin=JSON.parse(fs.readFileSync(new URL('./kontur.lock.json',import.meta.url),'utf8').replace(/^\uFEFF/,''))
assert.equal(pin.version,'1.13.0','Unsupported Kontur release')
const root=fs.realpathSync(resolve(fileURLToPath(new URL('.',import.meta.url)),pin.root))
function checked(file,digest){
  const path=fs.realpathSync(join(root,file))
  const rel=relative(root,path)
  assert(!isAbsolute(rel)&&!rel.startsWith('..'),'File outside kit')
  const data=fs.readFileSync(path)
  assert.equal(createHash('sha256').update(data).digest('hex'),digest,'Kontur integrity: '+file)
  return data
}
const release=JSON.parse(checked('releases/'+pin.version+'.json',pin.sha256))
assert.equal(release.version,pin.version)
for(const [file,digest] of Object.entries(release.files))checked(file,digest)
const env=join(root,'.venv')
const python=join(env,'Scripts','python.exe')
assert(fs.existsSync(python),'Run install.ps1 in the extracted kit')
const key=Symbol.for('kontur.installedRoot')
assert(!globalThis[key]||globalThis[key]===root,'Use a separate Node process for another kit')
globalThis[key]=root
process.env.KONTUR_VENV=env
process.env.KONTUR_PYTHON=python
const api=await import(pathToFileURL(join(root,'tools','kontur100.mjs')))
assert.equal(api.version,pin.version)
export const {version,tools,runTool,checkedStepdiff,checkedMotion,client,guard,leanResize,summary,searchSDK,checkPlate,newPart,ownedPart,drilledPlate,checkLayout,
  inspectPart,prepareCopy,planPlate,reconcile,checkedTransport,compareModel,verifyPackage,selectDepth,checkPlan,
  assembly,placementMatrix,selectInstance,selectMate,pairReport,measurePart,measureAssembly,exportChecked,verifyDelivery,
  inspectOnce,measureInvoke,totals,brief,codeInventory,replayMetrics,meterVersion,
  hostPaths,boundedInvoke,withOwnedSession,partSession}=api
