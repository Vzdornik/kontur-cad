import assert from 'node:assert/strict'
import {randomUUID} from 'node:crypto'

export const uid=()=>({operation_id:randomUUID()})
export const sequence={nominal:20,fault:25,fix:24,back:20}
export const order=['AB','AB','BA','BA','AB']
export const near=(a,b,tol=1e-6)=>Number.isFinite(a)&&Math.abs(a-b)<=tol
export function spec(d){
  assert(d>=20&&d<=25)
  const h=d+16
  return {parameters:{StemD:d,StemZ:36,HeadD:h,HeadZ:6},expressions:{HeadD:'StemD+16'},
    types:['25','25'],depths:{StemZ:'25',HeadZ:'25'},sketchCount:2,defined:['Stem','Head'],
    dimensions:{StemD1:'StemD',HeadD1:'HeadD'},bounds:[-h/2,-h/2,-6,h/2,h/2,36],
    volume:Math.PI/4*(d*d*36+h*h*6)}
}

export function accept(m,e){
  assert(m.bodies===1&&m.solid&&m.sketchCount===2&&Number.isInteger(m.revision))
  assert.deepEqual(m.types,e.types)
  for(const name of e.defined)assert.equal(m.defined[name],true)
  for(const [k,v] of Object.entries(e.parameters))assert(near(m.parameters[k],v),k)
  for(const [k,v] of Object.entries(e.dimensions))assert.equal(m.dimensions[k],v)
  assert.equal(m.expressions.HeadD.replaceAll(/\s/g,''),e.expressions.HeadD)
  for(const [key,type] of Object.entries(e.depths)){
    const p=m.depths[key]
    assert(p.type===type&&p.expression===key&&near(p.value,e.parameters[key]))
  }
  assert(m.bounds.length===6&&e.bounds.every((v,i)=>near(m.bounds[i],v,.01)))
  assert(near(m.volume,e.volume,e.volume*.0001))
  const gap=Number(((24.4-m.parameters.StemD)/2).toFixed(6))
  return {gap,fit:gap>=.15}
}

// Direct MCP envelope for plain calls and the shared file workflow.
export function protocol(invoke){
  return async(name,args={})=>{
    const {guard}=await import('./kontur.mjs')
    const raw=await invoke('kompas_'+name,args)
    const f=name==='run'?args.args:args
    const r=guard(raw,name==='run'?args.id:'kompas_'+name,f)
    if(r.operation_id&&f.operation_id)assert.equal(r.operation_id,f.operation_id)
    if(r.document_id&&f.document_id)assert.equal(r.document_id,f.document_id)
    return r
  }
}
