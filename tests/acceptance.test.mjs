import test from 'node:test'
import assert from 'node:assert/strict'
import {createHash} from 'node:crypto'
import {existsSync,mkdtempSync,readFileSync,rmSync,writeFileSync} from 'node:fs'
import {execFileSync} from 'node:child_process'
import {tmpdir} from 'node:os'
import {join} from 'node:path'
import {fileURLToPath,pathToFileURL} from 'node:url'

const file=s=>fileURLToPath(new URL(s,import.meta.url))
const py=file('../kit/.venv/Scripts/python.exe')
const settings={skip:!existsSync(py)}
test('coverage | strict and partial groups, collisions take priority',settings,()=>{
  execFileSync(py,['-I','-B','-X','utf8',file('./acceptance_test.py')],{windowsHide:true})
})
test('new consumer | compare with expected finding, reject stale output, errors and plan drift',settings,async t=>{
  const cwd=mkdtempSync(join(tmpdir(),'kontur-review-'))
  t.after(()=>rmSync(cwd,{recursive:true,force:true}))
  const run=(cmd,...args)=>execFileSync(cmd,args,{cwd,windowsHide:true})
  run(process.execPath,file('../kit/new-project.mjs'),'client')
  run(py,'-I','-B','-X','utf8',file('../kit/examples/plate.py'))
  const {checkedStepdiff,checkedMotion,runTool}=await import(pathToFileURL(join(cwd,'client/kontur.mjs')))
  const opts={cwd,expect:'different',out:'numbers',jsonOnly:true}
  const numbers=checkedStepdiff('A.step','B.step',opts)
  assert(!existsSync(join(cwd,'numbers/report.html')))
  assert.equal(numbers.json_only,true)
  const full=checkedStepdiff('A.step','B.step',{...opts,out:'full',sectionZ:5,jsonOnly:false})
  delete full.section_z_mm
  delete numbers.json_only
  assert.deepEqual(full,numbers)
  assert.throws(()=>checkedStepdiff('A.step','B.step',opts),/fresh/)
  assert.throws(()=>checkedStepdiff('A.step','B.step',{...opts,out:'conflict',sectionZ:5}))
  assert.throws(()=>checkedStepdiff('A.step','B.step',{cwd,out:'wrong'}),/expected same/)
  assert.equal(checkedStepdiff('A.step','A.step',{cwd,out:'equal'}).symmetric_mm3,0)
  writeFileSync(join(cwd,'bad.step'),'not STEP')
  assert.throws(()=>checkedStepdiff('A.step','bad.step',{...opts,out:'invalid'}),e=>e.result?.code===2)
  assert.equal(runTool('stepdiff',['A.step','B.step','--out','fail','--section-z','5','--json-only'],{cwd}).code,3)
  const plan=join(cwd,'travel.json')
  const pin=()=>createHash('sha256').update(readFileSync(plan)).digest('hex')
  const options={cwd,planSha256:pin(),out:'violation'}
  assert.throws(()=>checkedMotion('travel.json',options),e=>e.result?.code===1)
  const card=JSON.parse(readFileSync(plan))
  card.motion.end=2
  writeFileSync(plan,JSON.stringify(card))
  assert.throws(()=>checkedMotion('travel.json',{...options,out:'changed'}),/approved/)
  const clear=checkedMotion('travel.json',{...options,out:'clear',planSha256:pin()})
  assert.equal(clear.pairs[0].samples.at(-1).q,2)
  const {moving,...law}=card.motion
  const phases={name:card.name,parts:card.parts,pairs:card.pairs,frame:'world',
    units:{length:'mm',angle:'deg'},groups:{drawer:[moving]},
    phases:[{...law,id:'out',group:'drawer',budget:64},
            {...law,id:'back',group:'drawer',end:-2,budget:64,
             overrides:[{ids:['stop','slider'],min_mm:1,allow_touch:false}]}]}
  writeFileSync(plan,JSON.stringify(phases))
  assert.equal(checkedMotion('travel.json',{cwd,out:'phases',planSha256:pin()}).phases.length,2)
  phases.phases[1].overrides=[{ids:['stop','slider'],exclude:'open measurement'}]
  writeFileSync(plan,JSON.stringify(phases))
  assert.throws(()=>checkedMotion('travel.json',{cwd,out:'excluded',planSha256:pin()}),e=>e.result?.code===2)
  writeFileSync(plan,JSON.stringify(card))
  writeFileSync(join(cwd,'slider.step'),readFileSync(join(cwd,'stop.step')))
  assert.throws(()=>checkedMotion('travel.json',{...options,out:'replaced',planSha256:pin()}),e=>e.result?.code===3)
})
